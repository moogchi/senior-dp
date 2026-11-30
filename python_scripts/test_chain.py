"""Offline tests for verify_chain.py with a simulated device (no hardware).

  cd python_scripts && python3 -m unittest -v test_chain
"""
import base64
import copy
import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

import measure_descriptor  # noqa: E402
import verify_chain  # noqa: E402
from sign_statement import PAYLOAD_TYPE, pub_raw, sign_envelope  # noqa: E402


def quiet(_msg):
    pass


class Chain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.bin = os.path.join(self.tmp.name, "firmware.bin")
        with open(self.bin, "wb") as f:
            f.write(os.urandom(3248))
        self.builder = Ed25519PrivateKey.generate()
        self.trusted = [pub_raw(self.builder)]
        self.dev = Ed25519PrivateKey.generate()
        self.dev_pub = pub_raw(self.dev)
        slot = measure_descriptor.padded(self.bin)
        self.m_sha = hashlib.sha256(slot).digest()
        self.m_b2 = hashlib.blake2s(slot).digest()
        self.stmt = measure_descriptor.build_statement(self.bin, self.dev_pub)

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, stmt=None, key=None):
        body = json.dumps(stmt or self.stmt).encode()
        return sign_envelope(body, key or self.builder)

    def run_chain(self, env, m=None, dev_pub=None, algo="sha256", bin_path="default"):
        verify_chain.verify_chain(
            env, self.trusted, m or (self.m_sha if algo == "sha256" else self.m_b2),
            dev_pub or self.dev_pub, algo, self.bin if bin_path == "default" else bin_path,
            log=quiet)

    def rejects(self, *a, **k):
        with self.assertRaises(verify_chain.Fail):
            self.run_chain(*a, **k)

    # --- accepted ---
    def test_good_sha256(self):
        self.run_chain(self.env())

    def test_good_blake2s(self):
        self.run_chain(self.env(), algo="blake2s")

    def test_good_without_local_bin(self):
        self.run_chain(self.env(), bin_path=None)

    # --- envelope / signature ---
    def test_tampered_payload(self):
        e = self.env()
        s = copy.deepcopy(self.stmt)
        s["subject"][1]["digest"]["sha256"] = "00" * 32
        e["payload"] = base64.b64encode(json.dumps(s).encode()).decode()
        self.rejects(e)

    def test_untrusted_builder(self):
        self.rejects(self.env(key=Ed25519PrivateKey.generate()))

    def test_keyid_spoof(self):
        e = self.env(key=Ed25519PrivateKey.generate())
        e["signatures"][0]["keyid"] = self.env()["signatures"][0]["keyid"]
        self.rejects(e)

    def test_no_signatures(self):
        e = self.env()
        e["signatures"] = []
        self.rejects(e)

    def test_wrong_payload_type(self):
        e = self.env()
        e["payloadType"] = "text/plain"
        self.rejects(e)

    def test_bad_base64(self):
        e = self.env()
        e["payload"] = "not base64 !!"
        self.rejects(e)

    # --- statement content ---
    def test_wrong_predicate_type(self):
        s = copy.deepcopy(self.stmt)
        s["predicateType"] = "https://example.com/other/v1"
        self.rejects(self.env(s))

    def test_wrong_statement_type(self):
        s = copy.deepcopy(self.stmt)
        s["_type"] = "https://in-toto.io/Statement/v0.1"
        self.rejects(self.env(s))

    def test_two_boot_measurement_subjects(self):
        s = copy.deepcopy(self.stmt)
        s["subject"].append(copy.deepcopy(s["subject"][1]))
        self.rejects(self.env(s))

    def test_missing_boot_measurement(self):
        s = copy.deepcopy(self.stmt)
        s["subject"] = s["subject"][:1]
        self.rejects(self.env(s))

    # --- the device ---
    def test_device_runs_different_firmware(self):
        self.rejects(self.env(), m=hashlib.sha256(b"other").digest())

    def test_wrong_algorithm_digest(self):
        # blake2s measurement offered while verifying as sha256
        self.rejects(self.env(), m=self.m_b2, algo="sha256")

    def test_device_key_not_the_one_in_statement(self):
        self.rejects(self.env(), dev_pub=pub_raw(Ed25519PrivateKey.generate()))

    def test_statement_not_device_bound(self):
        s = measure_descriptor.build_statement(self.bin)  # no devicePublicKey
        self.rejects(self.env(s))

    # --- the local artifact ---
    def test_local_bin_differs_from_statement(self):
        other = os.path.join(self.tmp.name, "firmware.bin.other")
        with open(other, "wb") as f:
            f.write(os.urandom(3248))
        os.replace(other, self.bin)
        self.rejects(self.env())


if __name__ == "__main__":
    unittest.main()
