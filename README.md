# Senior Design — Hardware-Rooted Supply Chain Attestation

A remote verifier can determine whether the firmware executing on a specific device is the artifact produced by a build of a source commit that satisfied repository policy.

> **Where to look.** This README is the overview. Day-to-day state, measurements and decisions live in [`status.md`](status.md). Hardware results are in [`docs/attestation-results.md`](docs/attestation-results.md); the live demo is in [`docs/walkthrough.md`](docs/walkthrough.md).

## Contents

1. [Problem](#1-problem)
2. [Threat model](#2-threat-model)
3. [Design](#3-design)
4. [Quickstart](#4-quickstart)
5. [Repository layout](#5-repository-layout)
6. [Progress](#6-progress)
7. [Attack table](#7-attack-table)
8. [Known limitations](#8-known-limitations)
9. [DP2 — attacking the design](#9-dp2--attacking-the-design-spring)
10. [Open decisions and risks](#10-open-decisions-and-risks)

---

## 1. Problem

Secure boot verifies that a firmware image carries a valid signature. It proves that someone holding the signing key approved the image. It proves nothing about the image's origin — not which source it was built from, not whether that source was reviewed, not whether the build machine was honest.

Build-side provenance (in-toto / SLSA) records exactly that information, but it terminates at the artifact in a release pipeline. It never reaches the device, and no deployed device can report which artifact it is actually executing in a form a verifier can match against provenance.

The two halves exist and do not connect.

**Scope.** Non-TrustZone MCUs: the deployed brownfield of pre-Armv8-M parts that have no attestation story, rather than parts where ARM already ships PSA Initial Attestation.

**Platform.** Nucleo-F411RE (STM32F411RETx — Cortex-M4, 512 KB flash, 128 KB SRAM, no TrustZone, no TRNG, no crypto accelerator, 16 lockable OTP blocks of 32 bytes).

**What it proves — and what it does not.** The system proves *provenance*, not *benignity*. Malicious code that passes review produces a valid attestation. That is out of scope by design.

---

## 2. Threat model

**In scope**

- Compromised or malicious source contribution (unreviewed commit, bypassed policy, history rewrite)
- Compromised build environment producing a signed image that does not correspond to reviewed source
- Firmware signing key compromise
- Software compromise of the device application at runtime, including privilege escalation and DMA-based memory access

**Out of scope**

- Physical attacks: die decapping, microprobing, voltage and clock glitching (deferred to DP2, see §9)
- Runtime compromise occurring after measurement (attestation reports boot state, not current state)
- Correctness of initial UDS provisioning (trusted, not proven)
- Compromise of the verifier host

---

## 3. Design

**Principle: the bootloader is a drop-in module.** The firmware is never modified, never linked against anything, and never asked to cooperate. Prepend the bootloader to any image and it becomes attestable. The device knows nothing about in-toto, gittuf, JSON or provenance; all chaining happens host-side.

### 3.1 Device side: DICE in the first-stage bootloader

No TrustZone means no secure world, so the attestation key cannot be isolated in space. DICE isolates it in time instead. **Attestation happens in the bootloader, before the jump** — no secret key survives into application execution.

```
bootloader (0x08000000, 32 KB, sectors 0-1)
  ├── measure   M = H(app slot, minus 64 B signature trailer)
  ├── [secure boot] verify Ed25519 trailer over "SECBOOT1" || M against the
  │     compiled-in builder pubkey  — fail: "SECURE BOOT FAIL", halt
  ├── read UDS from locked OTP block 0
  ├── CDI = HKDF(UDS, M);  keypair = Ed25519(CDI)
  ├── wipe UDS and CDI, verify the wipe (fails closed: "WIPE FAIL")      <- the guarantee
  ├── 300 ms listen window: answer an attestation challenge (below)
  ├── wipe key material
  └── jump to application at 0x08008000
```

**Why it holds.** A compromised application never sees the UDS, and a key derived from its own measurement is the only key that can exist. Wrong firmware produces a different key, and signature verification fails. It can lie about anything except what it is.

**Why no RNG is needed.** Every key is derived by hashing. Freshness comes from the verifier's nonce. Ed25519 signing is deterministic (RFC 8032), so no signature nonce is needed — which also avoids the ECDSA `k`-reuse failure class.

**Challenge protocol** (USART2 over the ST-LINK VCP, 115200 baud):

```
host   -> ATT?
device -> 'C' || nonce[32]            (host sends nonce)
device -> ATTR || measurement[32] || pubkey[32] || sig[64]
          sig = Ed25519(sk, measurement || nonce)
```

The nonce is inside the signed message, so a token cannot be replayed. An unattended boot costs the 300 ms window, then jumps.

**Measurement primitive.** Two builds, same code path; in-toto subjects carry both digests and a verifier may match either.

| Primitive       | Boot measurement (100 MHz) | Bootloader flash | Ecosystem                 |
| --------------- | -------------------------- | ---------------- | ------------------------- |
| SHA-256 + HKDF  | 561 ms                     | 15,792 B         | Native to in-toto/SLSA    |
| BLAKE2s (keyed) | 273 ms                     | 20,928 B         | Needs dual-digest subject |

All primitives are verified against published test vectors (SHA-256 vs host `shasum`, HMAC vs RFC 4231, HKDF vs RFC 5869, Ed25519 vs RFC 8032, BLAKE2s vs `hashlib`). Constructions (HMAC, HKDF) are written in-house; primitives (SHA-256, Monocypher Ed25519, BLAKE2s) are vendored.

### 3.2 Secure boot

Before any key is derived, the bootloader checks that the image was signed by the builder.

- The last 64 B of the 480 KB app slot (`0x0807FFC0`) hold an Ed25519 signature over `"SECBOOT1" || M`. The measured region is the slot minus that trailer (491,456 B).
- The builder public key is compiled into the bootloader. The signature check runs twice with a non-trivial success value.
- Only a valid signature leads on to reading the UDS. Unsigned, tampered, attacker-signed, copied-signature and missing-domain-prefix images are all rejected.
- Verified on hardware (SHA-256, real UDS): signed image boots; unsigned, one-byte-tampered and attacker-signed images print `SECURE BOOT FAIL` and halt.

Secure boot is the floor, not the contribution: it answers *did the key holder approve this?* The attestation chain answers *should this code exist, and where did it come from?*

### 3.3 Chain of attestations (host side)

Three signed statements, each an in-toto Statement, linked by digest:

1. **Source policy** — gittuf verifies the commit against signed repository policy. The result is wrapped as an in-toto predicate. Answers: _should this code exist?_
2. **Build provenance** — SLSA provenance (Witness, planned). Answers: _where did this binary come from?_
3. **Device measurement** — the device reports what it booted. Answers: _is that binary what is actually running?_

**The binding problem.** The bootloader measures a flash region; the build system digests an output file. Same firmware, different numbers — different byte range, padding, alignment. `python_scripts/measure_descriptor.py` recomputes the digest exactly the way the bootloader does (pad to the slot size with `0xFF`, hash the same region) and emits it as a second subject alongside the artifact digest:

```
subjects: [
  { name: "firmware.bin",     digest: { sha256 / blake2s: <build output> } },
  { name: "boot-measurement", digest: { sha256 / blake2s: <recomputed bootloader-style> } }
]
```

The verifier looks up by measurement and reads the commit off the predicate. There is no circular dependency (embedding provenance in the image would change the image and therefore the provenance). `--device` cross-checks the output against a live board.

**Current verifier.** `verify_chain.py` challenges the live device and fails closed unless every check passes: trusted builder signature (DSSE), predicate type, device signature over a fresh nonce, `boot-measurement` subject equals the device measurement, device key equals the key named in the Statement, and (optionally) a local recompute from `firmware.bin`. With `--policy-envelope` it also checks a trusted policy-verifier key, a passing gittuf `verify-ref` for the expected ref, and builder commit == verified commit. It prints what is *not* verified.

### 3.4 What the MPU is, and is not

The MPU is **not** used as a guarantee. The firmware is arbitrary and may need privileged mode, so privilege cannot be dropped, and an MPU is software-configurable by privileged code anyway. **DMA is a bus master and is not subject to the MPU at all.**

Key destruction is what survives all of these: an escalated attacker gains privileged access to a value that is no longer present. The bootloader also clears the DMA1/DMA2 clock gates before touching the UDS, and scrubs free SRAM on entry (warm-reset remnants) and before the jump.

---

## 4. Quickstart

Requires `arm-none-eabi-gcc`, CMake, Ninja, `st-flash`, and Python 3 with `cryptography`.

```bash
# bootloader variants -> bootloader/bin/<mode>/<hash>
make sha            # SHA-256 measurement, release (no key printing)
make blake2         # BLAKE2s measurement, release
make sha-debug      # debug build (DEBUG_PRINT_KEYS=ON)
make blake2-debug

# application -> firmware/build/firmware.bin
make firmware

# secure boot: bake the builder public key into the bootloader
make sha PUBKEY=~/intoto-demo/builder.pub     # output in bootloader/bin/build/sha-sb
```

Sign an image for a secure-boot bootloader (see `python_scripts/sign_firmware.py --help` for key and slot options), then flash.

Attest a live board:

```bash
# challenge the bootloader, verify signature + freshness, compare to a local image
python python_scripts/attest_verify.py --help

# full chain: builder signature, policy, measurement, device key
python python_scripts/verify_chain.py --help
```

Live demo (three roles, three keys; see [`docs/walkthrough.md`](docs/walkthrough.md)):

```bash
PORT=/dev/ttyACM0 BIN=firmware/build/firmware.bin HASH=sha256 \
GITTUF_REPO=~/gittuf-demo/repo demo/walkthrough.sh
```

Without `GITTUF_REPO` the gittuf steps are skipped and the verifier reports the source as `NOT_VERIFIED`.

Offline tests (no board needed): `python python_scripts/test_chain.py`, `test_gittuf_chain.py`, `test_secureboot.py`.

> **Never set RDP Level 2.** It is irreversible and permanently disables SWD. RDP Level 1 is the most that should be used in development.
>
> **OTP is one-way.** There are 16 blocks. The real UDS is burned into block 0 and locked; do not burn others until the code that reads them is correct.

---

## 5. Repository layout

| Path                | Contents                                                                                  |
| ------------------- | ----------------------------------------------------------------------------------------- |
| `bootloader/`       | First stage: measurement, secure boot, DICE derivation, attestation (CMake, LL drivers)   |
| `firmware/`         | Demo application and its linker script (slot `0x08008000`, 480 KB minus the trailer)      |
| `python_scripts/`   | Host tooling: measurement descriptor, signing, chain verifier, gittuf wrapper, tests      |
| `demo/`             | `gittuf_repo.sh` (scratch policy repo) and `walkthrough.sh` (live demo)                   |
| `docs/`             | [`walkthrough.md`](docs/walkthrough.md), [`attestation-results.md`](docs/attestation-results.md) |
| `fpga/`             | Notes on the FPGA fault-injection instrument planned for DP2                              |
| `status.md`         | Detailed status, decisions, measurements, open items                                      |
| `statement.dsse.json`, `trust-builder.pub` | Example signed Statement and trusted builder key                   |

Reference configuration (pinned — reproducibility depends on it): HSE 8 MHz bypass, PLL M=4 N=100 P=2, HCLK 100 MHz, 3 flash wait states, `-Os -ffunction-sections -fdata-sections`, `--gc-sections`. See [`status.md`](status.md) for the full table and known toolchain gotchas.

---

## 6. Progress

Status as of the secure-boot commit; per-item detail is in [`status.md`](status.md).

| Phase                                      | State       | Notes                                                                                         |
| ------------------------------------------ | ----------- | --------------------------------------------------------------------------------------------- |
| 1. Platform bring-up                       | **Done**    | Toolchain, console, measurement verified against host hash. MCUboot **dropped** for a hand-rolled bootloader. |
| 2. Device-side DICE                        | **Mostly done** | UDS burned and locked; derive, wipe and verify-after-erase work on hardware; nonce attestation works. **Open:** WRP on sectors 0–1, RDP Level 1 decision. |
| 2b. Secure boot                            | **Done** (WRP/RDP1 demo open) | Verified on hardware; see §3.2.                                                |
| 3. Build pipeline                          | **Partial** | Measurement descriptor, DSSE signing and gittuf wrapper done (offline-tested). **Open:** containerized build, gittuf on this repo, Witness/SLSA, device key in provenance. |
| 4. Verifier                                | **Python done, Rust open** | `verify_chain.py` runs the strict chain; Rust port not started.                |
| 5. Reproducible builds                     | Not started | Timebox; partial results are a finding.                                                        |
| 6. DP1 evaluation and writeup              | In progress | Boot cost and flash cost measured; RAM delta, token size, verification latency, reproducibility rate open. |

**Open next steps, cheapest first:** write-protect sectors 0–1 and show a write is rejected; decide and demo RDP Level 1; confirm the `st-flash` debug-port bypass (below); set up gittuf on this repo and run the linked demo on the board; then the Rust verifier and the reproducible-build effort.

---

## 7. Attack table

| Attack                                               | Plain secure boot | This system                                                             |
| ---------------------------------------------------- | ----------------- | ----------------------------------------------------------------------- |
| Unsigned image                                       | caught            | caught — **demonstrated on hardware** (`SECURE BOOT FAIL`)              |
| Signed image built from an unreviewed commit         | **missed**        | **caught** — policy link (gittuf) rejects the commit; demo is offline-tested, not yet on the real repo |
| Signed image, source matches, build machine tampered | missed            | caught *only once builds are reproducible* (Phase 5, not yet done)      |
| Signed image, signing key stolen                     | missed            | caught (no provenance chain to a policy-compliant commit)               |

Row 2 is the entire justification for the project and is the one to demonstrate live.

---

## 8. Known limitations

State these before anyone asks.

- **Boot-time only.** Attestation reports what was measured at boot, not what is running now.
- **Provenance, not benignity.** Reviewed malicious code attests validly.
- **No forward secrecy.** Deterministic derivation yields the same key on every boot for identical firmware. The verifier nonce is therefore mandatory.
- **Rollback is not addressed.** Old firmware attests correctly as old firmware; the verifier must reject by policy. A monotonic counter is out of scope for DP1.
- **A privileged application can read OTP directly.** No software mechanism on this chip prevents it. This is the fundamental limit of the non-TrustZone scope; key destruction removes the *derived* secrets, not the UDS from OTP.
- **UDS is readable over SWD at RDP Level 0** (the current setting). Closing it needs RDP Level 1, which breaks debugging; not yet decided.
- **Debug-port bypass.** `st-flash` can start the app through the debug port right after flashing, skipping the bootloader. Expected at RDP 0 (debug access is full control); RDP 1 closes it. To be confirmed with an unsigned image and a power cycle.
- **DMA is not subject to the MPU.** Key destruction, not the MPU, is the mitigation.
- **Glitching the erase step is the primary unaddressed attack.** A fault at the key-destruction instruction leaves secrets live. Single point of failure; no complete mitigation exists on a part without glitch detection.
- **The bootloader is not yet write-protected** (WRP on sectors 0–1 is open), so an attacker with a flash-write path could replace it.
- **Source commit is builder-asserted** until builds are reproducible (Phase 5); the gittuf result is attested by the policy-verifier key.
- **Boot delay of 273–561 ms** (plus the 300 ms listen window) may exceed real-time startup requirements. Fallback: measure only the used region via a length header, which reopens the leftover-code gap.
- UDS provisioning is trusted, not proven. Reproducibility is only as strong as toolchain pinning. Key revocation is prospective.

**Properties worth claiming:**

- UDS lives in **locked OTP**, not write-protected flash — it cannot be rewritten after the lock
- **Internal flash means no probeable memory bus** — no external address or data lines to tap
- **No secret survives into application execution**, and the firmware is never modified
- Porting to a part with a factory-fused UDS is a **substitution, not a redesign**

---

## 9. DP2 — Attacking the design (Spring)

Attacks must target the **architecture**, not the prototype's known shortcuts — dumping a key that was never protected proves nothing.

- [ ] Privilege escalation from the application; confirm the UDS is unrecoverable regardless of outcome
- [ ] DMA-based read of the UDS region during the window before erase
- [ ] **Voltage/clock glitch the key-destruction step** — the FPGA instrument (iCESugar, needs PLL-clocked timing for sub-83 ns placement) is the intended tool; publishable either way
- [ ] Get an alias key certified for firmware that is not what executed
- [ ] Replay a token across a reflash
- [ ] Find a gap between the measured region and the executed region
- [ ] Find a build input that changes behaviour without changing the measurement
- [ ] Bypass the gittuf gate — commit signed by a since-revoked key, RSL manipulation
- [ ] Attempt UDS extraction from locked OTP (documents the anchor's real strength)
- [ ] Write up what held, what did not, and what a stronger anchor would have prevented

---

## 10. Open decisions and risks

**Decided**

- Hand-rolled bootloader, not MCUboot (accountability of every instruction in the measured path)
- Attestation in the bootloader, not the app (firmware untouched; no key survives into the app)
- Ed25519, not a MAC (a MAC would force the verifier to hold the device secret and prevent third-party verification)
- Support both SHA-256 and BLAKE2s (decided 2026-11-30)
- FPGA as an external boot observer — dropped; internal flash leaves no bus to tap

**Open**

- [ ] Does the verifier fetch the gittuf attestation live, or is it bundled with the provenance?
- [ ] Is a Nucleo-L552 comparison run worth it in spring to quantify what a hardware anchor buys?
- [ ] Does a DeviceID key (UDS-only, firmware-independent) get added, or stay out?
- [ ] RDP Level 1 — accept losing debugging in the final configuration?
- [ ] Project name (`senior-dp` is a placeholder)

| Risk                                          | Mitigation                                                      |
| --------------------------------------------- | --------------------------------------------------------------- |
| Reproducibility becomes an endless hunt       | Timebox; partial results are a publishable finding              |
| gittuf metadata ingestion not ready           | Scope DP1 to what exists today; treat the rest as stretch       |
| OTP burned before derivation code is correct  | Develop with the placeholder (`USE_OTP_UDS=OFF`), burn last     |
| RDP Level 2 set accidentally                  | Never set it; RDP Level 1 only                                  |
| Toolchain drift between dev machines          | Pin and record both; containerize                               |
| Boot delay unacceptable for the target domain | Length-header fallback, or scope the claim to non-real-time devices |
