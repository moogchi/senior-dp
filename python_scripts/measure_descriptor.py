#!/usr/bin/env python3
"""Emit an in-toto Statement describing a firmware image the way the bootloader sees it.

Subjects:
  firmware.bin      sha256 of the raw build output (what a build system/Witness sees)
  boot-measurement  digests of the image padded with 0xFF to the 480 KB app slot,
                    exactly what the bootloader hashes (sha256 and blake2s)

Usage:
  measure_descriptor.py firmware/build/firmware.bin -o statement.json
  measure_descriptor.py firmware.bin --device /dev/ttyACM0 --hash sha256   # press RESET;
      checks the live device's attested measurement against the descriptor and
      records the device public key in the predicate
"""
import argparse
import hashlib
import json
import os
import sys

APP_SLOT_LEN = 491520  # 480 KB; must match APP_MEASURE_LEN in the bootloader
APP_SLOT_BASE = 0x08008000
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://example.com/boot-measurement/v0"  # placeholder until named


def padded(path: str) -> bytes:
    data = open(path, "rb").read()
    if len(data) > APP_SLOT_LEN:
        sys.exit(f"{path} is {len(data)} B, larger than the {APP_SLOT_LEN} B app slot")
    return data + b"\xff" * (APP_SLOT_LEN - len(data))


def build_statement(path: str, device_pub: bytes | None = None) -> dict:
    raw = open(path, "rb").read()
    slot = padded(path)
    predicate = {
        "slotBase": f"0x{APP_SLOT_BASE:08X}",
        "slotLength": APP_SLOT_LEN,
        "padding": "0xFF",
        "imageLength": len(raw),
    }
    if device_pub is not None:
        predicate["devicePublicKey"] = {"ed25519": device_pub.hex()}
    return {
        "_type": STATEMENT_TYPE,
        "subject": [
            {"name": os.path.basename(path),
             "digest": {"sha256": hashlib.sha256(raw).hexdigest()}},
            {"name": "boot-measurement",
             "digest": {"sha256": hashlib.sha256(slot).hexdigest(),
                        "blake2s": hashlib.blake2s(slot).hexdigest()}},
        ],
        "predicateType": PREDICATE_TYPE,
        "predicate": predicate,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bin")
    ap.add_argument("-o", "--output", help="write JSON here (default: stdout)")
    ap.add_argument("--device", help="serial port of a live device to cross-check")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--hash", choices=["sha256", "blake2s"], default="sha256",
                    help="measurement primitive the bootloader was built with")
    args = ap.parse_args()

    pub = None
    if args.device:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import attest_verify
        from cryptography.exceptions import InvalidSignature
        try:
            measurement, pub, _ = attest_verify.challenge(args.device, args.baud)
        except (RuntimeError, InvalidSignature) as e:
            print("FAIL: attestation:", e or "invalid signature", file=sys.stderr)
            return 2
        stmt = build_statement(args.bin, pub)
        expected = next(s for s in stmt["subject"] if s["name"] == "boot-measurement")["digest"][args.hash]
        if measurement.hex() != expected:
            print(f"FAIL: device measured {measurement.hex()}\n      descriptor says {expected}",
                  file=sys.stderr)
            return 1
        print(f"device measurement matches descriptor ({args.hash}); key {pub.hex()}",
              file=sys.stderr)
    else:
        stmt = build_statement(args.bin)

    out = json.dumps(stmt, indent=2) + "\n"
    if args.output:
        open(args.output, "w").write(out)
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
