#!/usr/bin/env python3
"""Sign a firmware image for secure boot, or check a signed image.

  sign_firmware.py firmware.bin --key builder.key --hash sha256 -o firmware.signed.bin
  sign_firmware.py --check firmware.signed.bin --pub builder.pub --hash sha256

Layout of the 480 KB app slot at 0x08008000 (must match bootloader/Core/Inc/boot.h):
  [0, 491456)        firmware.bin, padded with 0xFF   <- measured: M = hash(this)
  [491456, 491520)   Ed25519 signature over b"SECBOOT1" || M   (at 0x0807FFC0)

The output is the full slot (491520 B). Flash it at 0x08008000; flashing the whole
slot also guarantees no stale bytes from older images sit inside the measured region.
"""
import argparse
import hashlib
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (Ed25519PrivateKey,
                                                               Ed25519PublicKey)

APP_SLOT_LEN = 491520
SIG_LEN = 64
APP_MEASURE_LEN = APP_SLOT_LEN - SIG_LEN  # 491456, = APP_MEASURE_LEN in boot.h
DOMAIN = b"SECBOOT1"


def measured_region(fw: bytes) -> bytes:
    if len(fw) > APP_MEASURE_LEN:
        raise ValueError(f"image is {len(fw)} B; the measured region holds {APP_MEASURE_LEN} B "
                         "(pass the unsigned firmware.bin, not a signed image)")
    return fw + b"\xff" * (APP_MEASURE_LEN - len(fw))


def measurement(region: bytes, algo: str) -> bytes:
    return hashlib.sha256(region).digest() if algo == "sha256" else hashlib.blake2s(region).digest()


def sign_image(fw: bytes, key: Ed25519PrivateKey, algo: str) -> bytes:
    region = measured_region(fw)
    sig = key.sign(DOMAIN + measurement(region, algo))
    return region + sig


def check_image(img: bytes, pub: bytes, algo: str) -> bool:
    if len(img) != APP_SLOT_LEN:
        return False
    region, sig = img[:APP_MEASURE_LEN], img[APP_MEASURE_LEN:]
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig, DOMAIN + measurement(region, algo))
        return True
    except InvalidSignature:
        return False


def load_hex(path: str) -> bytes:
    with open(path) as f:
        return bytes.fromhex(f.read().strip())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", nargs="?", help="unsigned firmware.bin to sign")
    ap.add_argument("--key", help="builder private key file (hex seed)")
    ap.add_argument("--hash", choices=["sha256", "blake2s"], default="sha256",
                    help="must match the bootloader build")
    ap.add_argument("-o", "--output", help="signed image (default: <image>.signed.bin)")
    ap.add_argument("--check", metavar="SIGNED", help="verify a signed image instead")
    ap.add_argument("--pub", help="builder public key file (hex), for --check")
    args = ap.parse_args()

    if args.check:
        if not args.pub:
            ap.error("--check needs --pub")
        with open(args.check, "rb") as f:
            img = f.read()
        ok = check_image(img, load_hex(args.pub), args.hash)
        m = measurement(img[:APP_MEASURE_LEN], args.hash).hex()
        print(f"measurement ({args.hash}): {m}")
        print("signature: VALID" if ok else "signature: INVALID")
        return 0 if ok else 1

    if not (args.image and args.key):
        ap.error("need an image and --key (or --check)")
    with open(args.image, "rb") as f:
        fw = f.read()
    key = Ed25519PrivateKey.from_private_bytes(load_hex(args.key))
    try:
        img = sign_image(fw, key, args.hash)
    except ValueError as e:
        sys.exit(str(e))
    out = args.output or args.image.rsplit(".bin", 1)[0] + ".signed.bin"
    with open(out, "wb") as f:
        f.write(img)
    print(f"measurement ({args.hash}): {measurement(img[:APP_MEASURE_LEN], args.hash).hex()}")
    print(f"wrote {out} ({len(img)} B). Flash with: st-flash write {out} 0x08008000")
    return 0


if __name__ == "__main__":
    sys.exit(main())
