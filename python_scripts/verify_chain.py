#!/usr/bin/env python3
"""Strict end-to-end check: live device -> measurement -> signed in-toto Statement.

  verify_chain.py /dev/ttyACM0 statement.dsse.json --builder-pub builder.pub \\
      --bin firmware/build/firmware.bin [--hash sha256|blake2s]      # press RESET

Fails closed: the first failing check aborts with exit code 1 (device or
transport problems exit 2). Exit 0 only if EVERY implemented check passes.

Checks, in order:
  1  envelope is DSSE with the in-toto payload type
  2  a signature verifies under a PINNED trusted builder key (unknown keys ignored)
  3  payload is an in-toto Statement v1 with the expected predicateType
  4  device attestation: Ed25519 signature over measurement || fresh nonce
  5  the Statement has exactly one 'boot-measurement' subject whose digest
     (for the device's hash algorithm) equals the device's measurement
  6  device binding: predicate.devicePublicKey equals the key that just signed
  7  (with --bin) every subject digest is recomputed from the local firmware.bin

  With --policy-envelope/--policy-pub/--expect-ref (a gittuf verification Statement):
  8  signed by a trusted policy-verifier key (must differ from the builder key)
  9  records a passing `gittuf verify-ref` for the expected ref, subject = a commit
  10 the builder Statement's predicate.source commit == that gittuf-verified commit

NOT verified: SLSA build provenance and reproducible-build equivalence (the source
commit is builder-asserted); without the policy options, gittuf source policy too.
gittuf has no machine-readable output, so the policy Statement is attested by the
verifier key. The verdict prints these caveats; it never overclaims.
"""
import argparse
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey  # noqa: E402

import gittuf_attest  # noqa: E402
import measure_descriptor  # noqa: E402
from sign_statement import PAYLOAD_TYPE, keyid, pae  # noqa: E402

NOT_VERIFIED = ["source policy (gittuf)", "build provenance (SLSA)",
                "reproducible-build equivalence"]
# with a policy Statement, gittuf is covered but still only as attested by the
# policy-verifier key (gittuf has no machine-readable output), and the commit
# the image was built from is builder-asserted until builds are reproducible.
NOT_VERIFIED_WITH_POLICY = ["build provenance (SLSA)",
                            "reproducible-build equivalence (source commit is builder-asserted)",
                            "gittuf result is attested by the verifier key, not emitted by gittuf"]


class Fail(Exception):
    pass


def _need(ok: bool, msg: str):
    if not ok:
        raise Fail(msg)


def verify_envelope(env: dict, trusted: list[bytes]) -> tuple[bytes, str]:
    """Return (payload bytes, keyid of the trusted signer) or raise Fail."""
    _need(isinstance(env, dict), "envelope is not a JSON object")
    _need(env.get("payloadType") == PAYLOAD_TYPE, f"payloadType is not {PAYLOAD_TYPE}")
    try:
        body = base64.b64decode(env["payload"], validate=True)
    except Exception:
        raise Fail("payload is not valid base64")
    sigs = env.get("signatures")
    _need(isinstance(sigs, list) and sigs, "envelope has no signatures")
    by_id = {keyid(p): p for p in trusted}
    msg = pae(PAYLOAD_TYPE, body)
    for s in sigs:
        pub = by_id.get(s.get("keyid"))
        if pub is None:
            continue  # signed by someone we do not trust: ignore, never accept
        try:
            Ed25519PublicKey.from_public_bytes(pub).verify(base64.b64decode(s["sig"]), msg)
            return body, s["keyid"]
        except (InvalidSignature, Exception):
            continue
    raise Fail("no signature from a trusted builder key verifies")


def verify_policy_link(stmt: dict, policy_env: dict, policy_trusted: list[bytes],
                       builder_trusted: list[bytes], expect_ref: str | None, log=print) -> None:
    """Join the builder Statement to a gittuf verification Statement (strict)."""
    _need(not set(policy_trusted) & set(builder_trusted),
          "policy-verifier and builder trust roots must be different keys")
    body, kid = verify_envelope(policy_env, policy_trusted)
    log(f"[PASS] 8   source-policy Statement signed by trusted verifier key {kid[:16]}…")
    try:
        pstmt = json.loads(body)
    except ValueError:
        raise Fail("source-policy payload is not JSON")
    _need(pstmt.get("_type") == gittuf_attest.STATEMENT_TYPE, "policy Statement: wrong _type")
    _need(pstmt.get("predicateType") == gittuf_attest.GITTUF_PREDICATE_TYPE,
          "policy Statement: unexpected predicateType")
    pred = pstmt.get("predicate", {})
    _need(pred.get("result") == "pass" and pred.get("tool") == "gittuf verify-ref",
          "policy Statement does not record a passing gittuf verify-ref")
    if expect_ref is not None:
        _need(pred.get("ref") == expect_ref,
              f"gittuf verified ref {pred.get('ref')!r}, expected {expect_ref!r}")
    subs = pstmt.get("subject", [])
    _need(len(subs) == 1, "policy Statement must have exactly one subject")
    verified = subs[0].get("digest", {}).get("gitCommit")
    _need(verified is not None, "policy Statement subject has no gitCommit")
    log(f"[PASS] 9   gittuf verify-ref passed for ref {pred.get('ref')} at {verified[:12]}…")

    src = stmt.get("predicate", {}).get("source", {})
    built_from = src.get("digest", {}).get("gitCommit")
    _need(built_from is not None,
          "builder Statement does not say which commit the image was built from")
    _need(built_from == verified,
          f"image was built from {built_from} but gittuf verified {verified}")
    log(f"[PASS] 10  builder's source commit {built_from[:12]}… = the gittuf-verified commit")


def verify_chain(env: dict, trusted: list[bytes], measurement: bytes, dev_pub: bytes,
                 algo: str, bin_path: str | None = None, log=print,
                 policy_env: dict | None = None, policy_trusted: list[bytes] | None = None,
                 expect_ref: str | None = None) -> dict:
    """The device has already been challenged (its signature verified) by the caller.
    Returns {'source_policy': bool}. Raises Fail on the first failing check."""
    body, kid = verify_envelope(env, trusted)
    log(f"[PASS] 1-2 envelope signed by trusted builder key {kid[:16]}…")

    try:
        stmt = json.loads(body)
    except ValueError:
        raise Fail("payload is not JSON")
    _need(stmt.get("_type") == measure_descriptor.STATEMENT_TYPE, "wrong Statement _type")
    _need(stmt.get("predicateType") == measure_descriptor.PREDICATE_TYPE,
          "unexpected predicateType")
    log("[PASS] 3   Statement v1, expected predicateType")

    log("[PASS] 4   device signature verified over measurement || fresh nonce")

    subjects = [s for s in stmt.get("subject", []) if s.get("name") == "boot-measurement"]
    _need(len(subjects) == 1, "Statement must have exactly one 'boot-measurement' subject")
    claimed = subjects[0].get("digest", {}).get(algo)
    _need(claimed is not None, f"boot-measurement has no {algo} digest")
    _need(claimed == measurement.hex(),
          f"device measured {measurement.hex()} but the Statement says {claimed}")
    log(f"[PASS] 5   device measurement ({algo}) = Statement subject {claimed[:16]}…")

    bound = stmt.get("predicate", {}).get("devicePublicKey", {}).get("ed25519")
    _need(bound is not None, "Statement does not name a device public key (not device-bound)")
    _need(bound == dev_pub.hex(),
          f"signing device key {dev_pub.hex()} is not the key in the Statement ({bound})")
    log(f"[PASS] 6   device key {dev_pub.hex()[:16]}… = key named in the Statement")

    if bin_path:
        rebuilt = measure_descriptor.build_statement(bin_path)["subject"]
        have = {s["name"]: s.get("digest") for s in stmt["subject"]}
        for s in rebuilt:
            _need(have.get(s["name"]) == s["digest"],
                  f"subject '{s['name']}' does not match a local recompute from {bin_path}")
        log(f"[PASS] 7   all subject digests recomputed from {bin_path}")

    if policy_env is not None or policy_trusted:
        _need(policy_env is not None and policy_trusted,
              "source-policy check needs both a policy envelope and a trusted verifier key")
        verify_policy_link(stmt, policy_env, policy_trusted, trusted, expect_ref, log)
        return {"source_policy": True}
    return {"source_policy": False}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("port")
    ap.add_argument("envelope")
    ap.add_argument("--builder-pub", required=True, action="append",
                    help="file with a trusted builder public key (hex); repeatable")
    ap.add_argument("--policy-envelope", help="signed gittuf verification Statement (DSSE)")
    ap.add_argument("--policy-pub", action="append", default=[],
                    help="trusted policy-verifier public key file (hex); must differ from the builder key")
    ap.add_argument("--expect-ref", help="ref gittuf must have verified (e.g. main)")
    ap.add_argument("--bin", help="local firmware.bin to recompute the subjects from")
    ap.add_argument("--hash", choices=["sha256", "blake2s"], default="sha256")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    import attest_verify
    trusted = [bytes.fromhex(open(p).read().strip()) for p in args.builder_pub]
    env = json.load(open(args.envelope))
    try:
        measurement, dev_pub, _ = attest_verify.challenge(args.port, args.baud)
    except InvalidSignature:
        print("[FAIL] device signature invalid for this nonce")
        return 1
    except RuntimeError as e:
        print("[FAIL] device:", e)
        return 2
    policy_env = json.load(open(args.policy_envelope)) if args.policy_envelope else None
    policy_trusted = [bytes.fromhex(open(p).read().strip()) for p in args.policy_pub]
    try:
        result = verify_chain(env, trusted, measurement, dev_pub, args.hash, args.bin,
                              policy_env=policy_env, policy_trusted=policy_trusted,
                              expect_ref=args.expect_ref)
    except Fail as e:
        print(f"[FAIL] {e}")
        print("VERDICT: REJECTED")
        return 1
    if result["source_policy"]:
        print("VERDICT: VERIFIED — this device runs an image built from a commit that "
              "passed gittuf policy verification (see caveats), bound to this device key.")
        print("CAVEATS:", "; ".join(NOT_VERIFIED_WITH_POLICY))
    else:
        print("VERDICT: VERIFIED — this device is running the artifact described by a "
              "Statement signed by a trusted builder, bound to this device key.")
        print("NOT VERIFIED:", "; ".join(NOT_VERIFIED))
    return 0


if __name__ == "__main__":
    sys.exit(main())
