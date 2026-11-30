#!/usr/bin/env python3
"""Sign an in-toto Statement into a DSSE envelope with a builder Ed25519 key.

  sign_statement.py --gen-key builder.key builder.pub
  sign_statement.py statement.json --key builder.key -o statement.dsse.json

builder.key (secret seed, hex, mode 0600) must live OUTSIDE the repo.
builder.pub (hex) is public; verifiers pin it as the trusted builder identity.
"""
import argparse
import base64
import hashlib
import json
import os
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

PAYLOAD_TYPE = "application/vnd.in-toto+json"


def pae(payload_type: str, body: bytes) -> bytes:
    """DSSE v1 pre-authentication encoding."""
    t = payload_type.encode()
    return b"DSSEv1 %d %s %d %s" % (len(t), t, len(body), body)


def pub_raw(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def keyid(pub: bytes) -> str:
    return hashlib.sha256(pub).hexdigest()


def sign_envelope(body: bytes, key: Ed25519PrivateKey) -> dict:
    sig = key.sign(pae(PAYLOAD_TYPE, body))
    return {
        "payloadType": PAYLOAD_TYPE,
        "payload": base64.b64encode(body).decode(),
        "signatures": [{"keyid": keyid(pub_raw(key)),
                        "sig": base64.b64encode(sig).decode()}],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("statement", nargs="?")
    ap.add_argument("--key", help="builder private key file (hex seed)")
    ap.add_argument("-o", "--output")
    ap.add_argument("--gen-key", nargs=2, metavar=("KEYFILE", "PUBFILE"))
    args = ap.parse_args()

    if args.gen_key:
        keyfile, pubfile = args.gen_key
        key = Ed25519PrivateKey.generate()
        seed = key.private_bytes_raw().hex()
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(seed + "\n")
        open(pubfile, "w").write(pub_raw(key).hex() + "\n")
        print(f"wrote {keyfile} (secret, keep out of the repo) and {pubfile}")
        return 0

    if not (args.statement and args.key):
        ap.error("need a statement and --key (or --gen-key)")
    key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(open(args.key).read().strip()))
    body = open(args.statement, "rb").read()
    json.loads(body)  # refuse to sign something that is not JSON
    out = json.dumps(sign_envelope(body, key), indent=2) + "\n"
    if args.output:
        open(args.output, "w").write(out)
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
