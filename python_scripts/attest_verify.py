#!/usr/bin/env python3
"""Challenge the bootloader and verify its Ed25519 attestation.

Usage:
  attest_verify.py /dev/ttyACM0                 # then press the board's RESET
  attest_verify.py /dev/ttyACM0 --bin app.bin   # also check the measurement
  attest_verify.py /dev/ttyACM0 --bin app.bin --hash blake2s

Wire format (see bootloader/Core/Inc/attest.h):
  boot -> host : "ATT?"
  host -> boot : 'C' || nonce[32]
  boot -> host : "ATTR" || measurement[32] || public_key[32] || signature[64]
  signature = Ed25519(secret_key, measurement || nonce)
"""
import argparse
import hashlib
import os
import sys
import time

import serial
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

PROMPT = b"ATT?"
RESP_MAGIC = b"ATTR"
APP_MEASURE_LEN = 491520 - 64  # slot minus secure-boot trailer, 0xFF padded — matches boot.h


def expected_measurement(path: str, algo: str) -> bytes:
    data = open(path, "rb").read()
    if len(data) > APP_MEASURE_LEN:
        sys.exit(f"{path} is {len(data)} B, larger than the {APP_MEASURE_LEN} B measured region "
                 "(pass the unsigned firmware.bin)")
    data += b"\xff" * (APP_MEASURE_LEN - len(data))
    if algo == "sha256":
        return hashlib.sha256(data).digest()
    return hashlib.blake2s(data).digest()  # unkeyed, 32 B — matches measure_blake2s.c


def wait_for(ser: serial.Serial, token: bytes, timeout: float):
    """Return the bytes received after `token`, or None on timeout."""
    buf = b""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        buf += ser.read(ser.in_waiting or 1)
        i = buf.find(token)
        if i >= 0:
            return buf[i + len(token):]
    return None


def challenge(port: str, baud: int = 115200, timeout: float = 15.0):
    """Run one challenge/response. Returns (measurement, pubkey, nonce) after the
    signature has been verified; raises RuntimeError / InvalidSignature otherwise."""
    nonce = os.urandom(32)
    with serial.Serial(port, baud, timeout=0.05) as ser:
        ser.reset_input_buffer()
        print("waiting for bootloader prompt — press RESET on the board...")
        if wait_for(ser, PROMPT, timeout) is None:
            raise RuntimeError("no 'ATT?' prompt (bootloader not reached, or window missed)")
        ser.write(b"C" + nonce)
        ser.flush()
        ser.timeout = 1.0
        body = wait_for(ser, RESP_MAGIC, 2.0)
        if body is None:
            raise RuntimeError("no response frame after challenge")
        while len(body) < 128:
            more = ser.read(128 - len(body))
            if not more:
                break
            body += more
        body = body[:128]
    if len(body) != 128:
        raise RuntimeError(f"short response ({len(body)}/128 bytes)")
    measurement, pub, sig = body[:32], body[32:64], body[64:]
    Ed25519PublicKey.from_public_bytes(pub).verify(sig, measurement + nonce)
    return measurement, pub, nonce


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--timeout", type=float, default=15.0,
                    help="seconds to wait for the bootloader prompt (press RESET)")
    ap.add_argument("--bin", help="firmware.bin to compare against the reported measurement")
    ap.add_argument("--hash", choices=["sha256", "blake2s"], default="sha256")
    args = ap.parse_args()

    try:
        measurement, pub, nonce = challenge(args.port, args.baud, args.timeout)
    except InvalidSignature:
        print("FAIL: signature invalid for this nonce")
        return 1
    except RuntimeError as e:
        print("FAIL:", e)
        return 2

    print("signature OK (nonce fresh, bound to measurement)")
    print("measurement :", measurement.hex())
    print("device key  :", pub.hex())

    if args.bin:
        exp = expected_measurement(args.bin, args.hash)
        if exp == measurement:
            print(f"measurement MATCHES {args.bin} ({args.hash})")
        else:
            print(f"measurement MISMATCH vs {args.bin}\n expected    : {exp.hex()}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
