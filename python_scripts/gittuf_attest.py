#!/usr/bin/env python3
"""Run `gittuf verify-ref` and sign the result as an in-toto Statement (DSSE).

gittuf has no machine-readable output for verify-ref (success/failure + logs
only), so THIS SCRIPT is the bridge. Trust assumption, stated plainly: whoever
holds the policy-verifier key asserts they ran gittuf and it passed. The
Statement records the gittuf version, the policy and RSL tips, and a digest of
gittuf's output so the claim can be audited.

  gittuf_attest.py --repo . --ref main --key ~/.config/senior-dp/verifier.key \\
      -o policy.dsse.json

Refuses to emit anything unless: gittuf exits 0, the ref still points at the
same commit after verification, and (always) the ref resolves to a commit.
Use sign_statement.py --gen-key to make the verifier key; keep it outside the repo.
"""
import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

from sign_statement import sign_envelope  # noqa: E402

STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
GITTUF_PREDICATE_TYPE = "https://example.com/gittuf-verification/v0"  # unregistered


class AttestError(Exception):
    pass


def _run(cmd, cwd, runner):
    return runner(cmd, cwd=cwd, capture_output=True, text=True)


def _git(repo, *args, runner=subprocess.run) -> str:
    r = _run(["git", *args], repo, runner)
    if r.returncode != 0:
        raise AttestError(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout.strip()


def resolve_commit(repo, ref, runner=subprocess.run) -> str:
    c = _git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}", runner=runner)
    if len(c) not in (40, 64):
        raise AttestError(f"unexpected commit id {c!r}")
    return c


def source_info(repo, ref="HEAD", clean_paths=(), runner=subprocess.run) -> dict:
    """The source a build claims: repo URI + commit. Refuses if clean_paths are
    dirty, since a modified tree is not 'built from that commit'."""
    commit = resolve_commit(repo, ref, runner)
    if clean_paths:
        dirty = _git(repo, "status", "--porcelain", "--", *clean_paths, runner=runner)
        if dirty:
            raise AttestError("tree is dirty under " + ", ".join(clean_paths)
                              + "; commit first:\n" + dirty)
    r = _run(["git", "config", "--get", "remote.origin.url"], repo, runner)
    uri = r.stdout.strip() if r.returncode == 0 and r.stdout.strip() \
        else "local:" + os.path.basename(os.path.abspath(repo))
    return {"uri": uri, "digest": {"gitCommit": commit}}


def build_policy_statement(repo, ref, runner=subprocess.run, now=None) -> dict:
    before = resolve_commit(repo, ref, runner)
    r = _run(["gittuf", "verify-ref", "--verbose", ref], repo, runner)
    if r.returncode != 0:
        raise AttestError(f"gittuf verify-ref {ref} FAILED (exit {r.returncode}):\n"
                          f"{r.stdout}{r.stderr}")
    after = resolve_commit(repo, ref, runner)
    if after != before:
        raise AttestError(f"{ref} moved during verification ({before} -> {after})")

    ver = _run(["gittuf", "version"], repo, runner)
    tips = {}
    for key, gref in (("policyRef", "refs/gittuf/policy"),
                      ("rslTip", "refs/gittuf/reference-state-log")):
        t = _run(["git", "rev-parse", "--verify", gref], repo, runner)
        if t.returncode == 0:
            tips[key] = t.stdout.strip()
    src = source_info(repo, ref, runner=runner)
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": f"{src['uri']}@{ref}", "digest": {"gitCommit": after}}],
        "predicateType": GITTUF_PREDICATE_TYPE,
        "predicate": {
            "ref": ref,
            "tool": "gittuf verify-ref",
            "toolVersion": ver.stdout.strip() if ver.returncode == 0 else "unknown",
            "result": "pass",
            "verifiedAt": stamp,
            "gittufOutputSha256": hashlib.sha256((r.stdout + r.stderr).encode()).hexdigest(),
            **tips,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--ref", required=True, help="e.g. main (the ref the firmware commit is on)")
    ap.add_argument("--key", required=True, help="policy-verifier private key file (hex seed)")
    ap.add_argument("-o", "--output")
    args = ap.parse_args()
    try:
        stmt = build_policy_statement(args.repo, args.ref)
    except AttestError as e:
        print("REFUSED:", e, file=sys.stderr)
        return 1
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(open(args.key).read().strip()))
    out = json.dumps(sign_envelope(json.dumps(stmt).encode(), key), indent=2) + "\n"
    if args.output:
        open(args.output, "w").write(out)
    else:
        sys.stdout.write(out)
    print(f"gittuf verify-ref passed for {args.ref} at "
          f"{stmt['subject'][0]['digest']['gitCommit']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
