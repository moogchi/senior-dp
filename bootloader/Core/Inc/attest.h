#ifndef ATTEST_H
#define ATTEST_H

#include "measure.h"
#include <stddef.h>
#include <stdint.h>

// Time the bootloader waits for a challenge after announcing itself.
// Adds to boot time on every boot, so keep it short.
#ifndef ATTEST_WINDOW_MS
#define ATTEST_WINDOW_MS 300U
#endif

// Per-byte timeout once a challenge has started arriving.
#define ATTEST_BYTE_TIMEOUT_MS 50U

#define ATTEST_NONCE_LEN 32
#define ATTEST_CHALLENGE_MAGIC 0x43 // 'C'
#define ATTEST_PROMPT "ATT?"        // bootloader -> host: ready for challenge
#define ATTEST_RESP_MAGIC "ATTR"    // bootloader -> host: response frame

// Wire format
//   boot -> host : "ATT?"
//   host -> boot : 'C' || nonce[32]
//   boot -> host : "ATTR" || measurement[32] || public_key[32] || signature[64]
// signature = Ed25519(secret_key, measurement || nonce)
//
// Returns 1 if a response was sent, 0 if no (complete) challenge arrived.
// Does NOT wipe the keys; the caller must.
int attest_respond(const uint8_t secret_key[64], const uint8_t public_key[32],
                   const uint8_t measurement[MEASURE_DIGEST_SIZE]);

#endif
