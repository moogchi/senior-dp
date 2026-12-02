#ifndef SECUREBOOT_H
#define SECUREBOOT_H

#include <stdint.h>

// Domain-separation prefix: the builder signs SECBOOT_DOMAIN || measurement,
// so a secure-boot signature can never be confused with any other signature.
#define SECBOOT_DOMAIN "SECBOOT1"
#define SECBOOT_DOMAIN_LEN 8
#define SECBOOT_SIG_LEN 64

// Non-trivial success value: a glitch that corrupts the return value is
// unlikely to produce exactly this pattern (0 or all-ones are the easy faults).
#define SECBOOT_OK 0x3CA5965AU
#define SECBOOT_FAIL 0U

// Pure function (no hardware access) so it can be unit-tested on the host.
// Returns SECBOOT_OK iff sig is a valid Ed25519 signature by pubkey over
// SECBOOT_DOMAIN || measurement.
uint32_t secure_boot_verify(const uint8_t sig[SECBOOT_SIG_LEN],
                            const uint8_t pubkey[32],
                            const uint8_t measurement[32]);

#endif
