# Boot-Time Attestation Results — Nucleo-F411RE (SHA-256 and BLAKE2s)

**Date:** 2026-11-30
**Platform:** Nucleo-F411RE (STM32F411RETx), Cortex-M4 at 100 MHz, no TrustZone

## Summary

A host verified a live attestation from the bootloader in both the SHA-256 and
BLAKE2s builds. Each run returned a valid Ed25519 signature over the host's
fresh nonce, and the device's reported measurement equalled the host's own hash
of `firmware.bin` padded to the 480 KB app slot.

The bootloader attests the firmware before it runs. The firmware is not modified,
linked against anything, or asked to cooperate.

## Setup

| Item | Value |
| --- | --- |
| Bootloader slot | `0x08000000`, 32 KB |
| App slot | `0x08008000`, 480 KB |
| Measured range | full app slot, 491,520 bytes (`firmware.bin` padded with `0xFF`) |
| Clock | HSE 8 MHz bypass, PLL M=4 N=100 P=2, HCLK 100 MHz |
| Bootloader builds | release builds `bootloader/bin/build/sha` and `.../blake2` (keys never printed) |
| Link | ST-LINK virtual COM port, USART2, 115200 baud, polling |
| Host | `python_scripts/attest_verify.py` (pyserial + `cryptography`) |

## Protocol

The bootloader measures the app slot, derives an Ed25519 key pair from the
device secret (UDS) and the measurement, then offers a short listen window.

```
boot -> host : "ATT?"
host -> boot : 'C' || nonce[32]
boot -> host : "ATTR" || measurement[32] || public_key[32] || signature[64]
signature    = Ed25519(secret_key, measurement || nonce)
```

The nonce is inside the signed bytes, so a recorded response cannot be replayed
against a new challenge. After responding, the bootloader wipes the secret key,
public key and measurement, then jumps to the app. If no challenge arrives
within `ATTEST_WINDOW_MS` (300 ms), it jumps anyway.

## Results

Both runs used the same `firmware.bin` and a fresh random nonce from the host.

| | SHA-256 build | BLAKE2s build |
| --- | --- | --- |
| Signature | OK (nonce fresh, bound to measurement) | OK (nonce fresh, bound to measurement) |
| Measurement | `aba5da1eed392035f8d1300b4bbf27043ceb211ab7cc3fcaf305ff7cd1ba53af` | `9fca4f8432b75e9efc51a696b957dc09d627caee78f214f79faa1dfc7b83fad2` |
| Device public key | `3238e88f0c374df74f993bed45426f0da487531feced92143096297828476f8a` | `b5ce9f4749da8e954f66be8284666208e91b06231505070f078e35a8a83d53de` |
| Host hash of `firmware.bin` (padded) | matches | matches |
| Verifier flag | `--hash sha256` | `--hash blake2s` |

Unattended boot, with no host connected, looks like this on a serial terminal:

```
Successfully Booted
ATT?firmware booted
```

The bootloader announces itself, waits out the listen window, then hands off to
the app.

Costs, from the earlier measurements in `status.md`:

| | SHA-256 | BLAKE2s |
| --- | --- | --- |
| Measurement time | 561 ms (56,056,861 cycles) | 273 ms (27,258,675 cycles) |
| Bootloader flash | 15,792 B | 20,928 B |

Signing takes about 33 ms, and the listen window adds up to 300 ms to every
boot. These figures were measured earlier, not in the 2026-11-30 runs.

Negative tests recorded in `status.md` on 2026-11-23, not repeated in the logs
above:

- A response replayed against a different nonce was rejected.
- A truncated or garbage challenge produced no response, the app booted
  normally, and the next valid challenge worked.

### Different firmware, different key

The same SHA-256 bootloader was then run against a modified build of the app
(3,248 bytes, flashed to `0x08008000`). The device reported a new measurement
and a new key, and the host's hash of the new `firmware.bin` matched it.

| App | Measurement | Device public key |
| --- | --- | --- |
| Original | `aba5da1eed392035f8d1300b4bbf27043ceb211ab7cc3fcaf305ff7cd1ba53af` | `3238e88f0c374df74f993bed45426f0da487531feced92143096297828476f8a` |
| Modified | `bb5a5b0562e4d2a16aa921b7017fdc41dc6d3ff9d893b142fb2ccedb95f40449` | `a39b7652da75f14aac85231a7adf8ad77836265865822cac99a5b21ac9452791` |

Before the modified app was flashed, the verifier was run against the new
`firmware.bin` while the board still held the original app. It reported
`MISMATCH`, which is the intended result: the device reports what it runs, not
what is on the host's disk.

### Real UDS provisioned

A random 32-byte UDS was written to OTP block 0 (`0x1FFF7800`), read back and
compared, and the block was then locked. The same bootloader and the same app
produce a different device key.

| UDS | Measurement | Device public key |
| --- | --- | --- |
| Placeholder (`0xFF`, unburned) | `bb5a5b0562e4d2a16aa921b7017fdc41dc6d3ff9d893b142fb2ccedb95f40449` | `a39b7652da75f14aac85231a7adf8ad77836265865822cac99a5b21ac9452791` |
| Real, block 0 locked | `bb5a5b0562e4d2a16aa921b7017fdc41dc6d3ff9d893b142fb2ccedb95f40449` | `65d2c86a542be5ea9414e85e1850cd4ebcac28ec53ad7314918c51be88ecc3c2` |

The measurement is unchanged, so the key now depends on the device secret as
well as the firmware. Attestation was rechecked after the lock with the same key.

## What this shows

- The device reports, in a form a third party can verify, which bytes it is about
  to execute. The signature binds that measurement to a verifier-chosen nonce.
- The measurement matches an independent host-side hash of the build artifact.
  This is the link a provenance statement needs: the build output and the device
  report can be tied together by digest.
- Both measurement primitives work end to end behind the same interface.
- Changing the app changes the measurement and the derived key. The same
  bootloader and the same UDS produce a different key for different firmware.

## What this does not show

- **Keys in the first two tables used the placeholder UDS** (all `0xFF`,
  unburned OTP), so anyone could compute them. The real-UDS result is in its
  own section above; reproduce the placeholder numbers with
  `-DUSE_OTP_UDS=OFF`.
- **The UDS is readable over SWD** while read-out protection is Level 0. The
  lock stops rewriting, not reading. Physical attacks are out of scope.
- The SHA-256 and BLAKE2s keys differ because the measurement and the
  key-derivation function both differ between builds, so they are not
  comparable. The key-change result above holds the bootloader fixed.
- Attestation reports the state measured at boot, not what is running now.
- The chain stops at the measurement. Linking it to a source commit through
  in-toto, SLSA and gittuf is not built yet.
- No forward secrecy and no rollback protection (out of scope for DP1).

## Reproduce

```
# flash the bootloader variant (from the repo root)
st-flash write bootloader/bin/build/sha/bootloader.bin 0x08000000      # or .../blake2/...

# challenge the device, then press RESET on the board
python3 python_scripts/attest_verify.py /dev/ttyACM0 --bin firmware/build/firmware.bin --hash sha256
python3 python_scripts/attest_verify.py /dev/ttyACM0 --bin firmware/build/firmware.bin --hash blake2s
```

Close any serial terminal first; only one program can hold the port.

## Next steps

1. Phase 2 remainder: write protection on sectors 0–1 and a decision on
   read-out protection.
2. Phase 3 pipeline: containerized build, gittuf gate, SLSA provenance, device
   public key in the provenance.
3. Phase 4: Rust verifier that replaces the Python script.
