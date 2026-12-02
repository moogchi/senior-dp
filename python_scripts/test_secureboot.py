"""Smoke test: Python signer vs the bootloader's own C verify code (built for the host)."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import sign_firmware as sf
from sign_statement import pub_raw

HERE = os.path.dirname(os.path.abspath(__file__))
BL = os.path.join(HERE, "..", "bootloader", "Core")
SRC = {
    "sha256": ["measure_sha256.c", "sha256.c", "hkdf.c", "hmac.c"],
    "blake2s": ["measure_blake2s.c", "blake2s-ref.c"],
}
COMMON = ["secureboot.c", "monocypher.c", "monocypher-ed25519.c"]


@unittest.skipUnless(shutil.which("gcc"), "gcc not available")
class SecureBootHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exe = {}
        for algo, files in SRC.items():
            exe = os.path.join(cls.tmp, f"check_{algo}")
            srcs = [os.path.join(BL, "Src", f) for f in files + COMMON]
            subprocess.run(["gcc", "-O1", "-w", "-I", os.path.join(BL, "Inc"),
                            os.path.join(HERE, "secureboot_host_check.c"), *srcs, "-o", exe],
                           check=True)
            cls.exe[algo] = exe
        cls.key = Ed25519PrivateKey.generate()
        cls.pub = pub_raw(cls.key)
        cls.fw = os.urandom(23456)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def boots(self, img: bytes, algo: str, pub: bytes | None = None):
        path = os.path.join(self.tmp, "img.bin")
        with open(path, "wb") as f:
            f.write(img)
        r = subprocess.run([self.exe[algo], path, (pub or self.pub).hex()],
                           capture_output=True, text=True)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        return r.returncode == 0, r.stdout.strip()

    def test_layout_matches_boot_h(self):
        with open(os.path.join(BL, "Inc", "boot.h")) as f:
            h = f.read()
        self.assertEqual(int(re.search(r"APP_SLOT_LEN (\d+)U", h)[1]), sf.APP_SLOT_LEN)
        self.assertEqual(int(re.search(r"APP_SIG_LEN (\d+)U", h)[1]), sf.SIG_LEN)

    def test_signed_image_boots_and_measurement_matches(self):
        for algo in SRC:
            img = sf.sign_image(self.fw, self.key, algo)
            ok, m = self.boots(img, algo)
            self.assertTrue(ok, algo)
            self.assertEqual(m, sf.measurement(img[:sf.APP_MEASURE_LEN], algo).hex(), algo)
            self.assertTrue(sf.check_image(img, self.pub, algo))

    def test_unsigned_image_halts(self):
        img = sf.measured_region(self.fw) + b"\xff" * sf.SIG_LEN  # erased trailer
        for algo in SRC:
            self.assertFalse(self.boots(img, algo)[0], algo)

    def test_one_flipped_byte_halts(self):
        for algo in SRC:
            img = bytearray(sf.sign_image(self.fw, self.key, algo))
            img[1000] ^= 1
            self.assertFalse(self.boots(bytes(img), algo)[0], algo)

    def test_byte_flipped_in_padding_halts(self):
        img = bytearray(sf.sign_image(self.fw, self.key, "sha256"))
        img[sf.APP_MEASURE_LEN - 1] ^= 1  # last measured byte, inside the 0xFF padding
        self.assertFalse(self.boots(bytes(img), "sha256")[0])

    def test_attacker_key_halts(self):
        evil = Ed25519PrivateKey.generate()
        img = sf.sign_image(self.fw, evil, "sha256")
        self.assertFalse(self.boots(img, "sha256")[0])          # bootloader trusts self.pub
        self.assertTrue(self.boots(img, "sha256", pub_raw(evil))[0])  # sanity: valid under evil key

    def test_signature_copied_from_other_firmware_halts(self):
        good = sf.sign_image(self.fw, self.key, "sha256")
        other = sf.measured_region(os.urandom(1000)) + good[sf.APP_MEASURE_LEN:]
        self.assertFalse(self.boots(other, "sha256")[0])

    def test_wrong_hash_variant_halts(self):
        img = sf.sign_image(self.fw, self.key, "sha256")
        self.assertFalse(self.boots(img, "blake2s")[0])

    def test_domain_separation(self):
        # a raw signature over M (no SECBOOT1 prefix) must not be accepted
        region = sf.measured_region(self.fw)
        img = region + self.key.sign(sf.measurement(region, "sha256"))
        self.assertFalse(self.boots(img, "sha256")[0])

    def test_oversized_image_refused(self):
        with self.assertRaises(ValueError):
            sf.sign_image(b"\0" * (sf.APP_MEASURE_LEN + 1), self.key, "sha256")


if __name__ == "__main__":
    unittest.main()
