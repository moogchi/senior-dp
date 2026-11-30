"""Offline tests for the gittuf -> builder Statement link (no hardware, no gittuf binary).

  cd python_scripts && python3 -m unittest -v test_gittuf_chain
"""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

import gittuf_attest  # noqa: E402
import measure_descriptor  # noqa: E402
import verify_chain  # noqa: E402
from sign_statement import pub_raw, sign_envelope  # noqa: E402

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]


def sh(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True)


class FakeGittuf:
    """Runner: real git, fake gittuf."""

    def __init__(self, rc=0, on_verify=None):
        self.rc, self.on_verify = rc, on_verify

    def __call__(self, cmd, **kw):
        if cmd[0] == "gittuf":
            if cmd[1] == "verify-ref":
                if self.on_verify:
                    self.on_verify()
                return subprocess.CompletedProcess(cmd, self.rc, "verified ok\n", "")
            return subprocess.CompletedProcess(cmd, 0, "gittuf version 0.12.0\n", "")
        return subprocess.run(cmd, **kw)


class Link(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(self.repo, "firmware"))
        sh(["git", "init", "-q", "-b", "main"], self.repo)
        with open(os.path.join(self.repo, "firmware", "a.c"), "w") as f:
            f.write("int main(){}\n")
        sh(["git", "add", "."], self.repo)
        sh(GIT + ["commit", "-q", "-m", "init"], self.repo)
        self.head = sh(["git", "rev-parse", "HEAD"], self.repo).stdout.strip()

        self.bin = os.path.join(self.tmp.name, "firmware.bin")
        with open(self.bin, "wb") as f:
            f.write(os.urandom(3248))
        self.builder, self.verifier = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        self.b_pub, self.v_pub = [pub_raw(self.builder)], [pub_raw(self.verifier)]
        self.dev_pub = pub_raw(Ed25519PrivateKey.generate())
        self.m = hashlib.sha256(measure_descriptor.padded(self.bin)).digest()

    def tearDown(self):
        self.tmp.cleanup()

    def stmt(self, commit=None, with_source=True):
        src = {"uri": "local:repo", "digest": {"gitCommit": commit or self.head}} if with_source else None
        return measure_descriptor.build_statement(self.bin, self.dev_pub, src)

    def b_env(self, s=None):
        return sign_envelope(json.dumps(s or self.stmt()).encode(), self.builder)

    def p_stmt(self, **kw):
        s = gittuf_attest.build_policy_statement(self.repo, "main", FakeGittuf())
        for k, v in kw.items():
            s["predicate"][k] = v
        return s

    def p_env(self, s=None, key=None):
        return sign_envelope(json.dumps(s or self.p_stmt()).encode(), key or self.verifier)

    def run_chain(self, b_env=None, p_env="default", p_pub="default", ref="main"):
        verify_chain.verify_chain(
            b_env or self.b_env(), self.b_pub, self.m, self.dev_pub, "sha256", self.bin,
            log=lambda _m: None,
            policy_env=self.p_env() if p_env == "default" else p_env,
            policy_trusted=self.v_pub if p_pub == "default" else p_pub, expect_ref=ref)

    def rejects(self, **k):
        with self.assertRaises(verify_chain.Fail):
            self.run_chain(**k)

    # --- gittuf_attest ---
    def test_attest_records_commit_and_tool(self):
        s = self.p_stmt()
        self.assertEqual(s["subject"][0]["digest"]["gitCommit"], self.head)
        self.assertEqual(s["predicate"]["result"], "pass")
        self.assertIn("0.12.0", s["predicate"]["toolVersion"])

    def test_attest_refuses_when_gittuf_fails(self):
        with self.assertRaises(gittuf_attest.AttestError):
            gittuf_attest.build_policy_statement(self.repo, "main", FakeGittuf(rc=1))

    def test_attest_refuses_if_ref_moves_during_verification(self):
        def move():
            with open(os.path.join(self.repo, "firmware", "b.c"), "w") as f:
                f.write("x\n")
            sh(["git", "add", "."], self.repo)
            sh(GIT + ["commit", "-q", "-m", "more"], self.repo)
        with self.assertRaises(gittuf_attest.AttestError):
            gittuf_attest.build_policy_statement(self.repo, "main", FakeGittuf(on_verify=move))

    def test_source_info_clean_and_dirty(self):
        info = gittuf_attest.source_info(self.repo, "HEAD", ("firmware",))
        self.assertEqual(info["digest"]["gitCommit"], self.head)
        with open(os.path.join(self.repo, "firmware", "a.c"), "a") as f:
            f.write("// edit\n")
        with self.assertRaises(gittuf_attest.AttestError):
            gittuf_attest.source_info(self.repo, "HEAD", ("firmware",))

    # --- the chain ---
    def test_full_chain_accepts(self):
        self.assertEqual(self.run_chain() or True, True)

    def test_built_from_a_different_commit(self):
        self.rejects(b_env=self.b_env(self.stmt(commit="0" * 40)))

    def test_builder_does_not_name_source(self):
        self.rejects(b_env=self.b_env(self.stmt(with_source=False)))

    def test_policy_signed_by_builder_key_is_not_trusted(self):
        self.rejects(p_env=self.p_env(key=self.builder))

    def test_same_key_for_builder_and_verifier_rejected(self):
        self.rejects(p_pub=self.b_pub)

    def test_policy_result_not_pass(self):
        self.rejects(p_env=self.p_env(self.p_stmt(result="fail")))

    def test_wrong_ref(self):
        self.rejects(p_env=self.p_env(self.p_stmt(ref="feature")))

    def test_expected_ref_mismatch(self):
        self.rejects(ref="release")

    def test_policy_subject_missing_commit(self):
        s = self.p_stmt()
        s["subject"][0]["digest"] = {"sha1": "abc"}
        self.rejects(p_env=self.p_env(s))

    def test_policy_wrong_predicate_type(self):
        s = copy.deepcopy(self.p_stmt())
        s["predicateType"] = "https://example.com/other/v1"
        self.rejects(p_env=self.p_env(s))

    def test_policy_key_given_but_no_envelope(self):
        self.rejects(p_env=None)


if __name__ == "__main__":
    unittest.main()
