#include "secureboot.h"
#include "monocypher-ed25519.h"
#include <string.h>

uint32_t secure_boot_verify(const uint8_t sig[SECBOOT_SIG_LEN],
                            const uint8_t pubkey[32],
                            const uint8_t measurement[32]) {
  uint8_t msg[SECBOOT_DOMAIN_LEN + 32];
  uint8_t s[SECBOOT_SIG_LEN];
  memcpy(msg, SECBOOT_DOMAIN, SECBOOT_DOMAIN_LEN);
  memcpy(msg + SECBOOT_DOMAIN_LEN, measurement, 32);
  memcpy(s, sig, sizeof(s)); // sig may live in flash; work on a RAM copy

  int rc = crypto_ed25519_check(s, pubkey, msg, sizeof(msg));
  return (rc == 0) ? SECBOOT_OK : SECBOOT_FAIL;
}
