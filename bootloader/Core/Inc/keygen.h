#ifndef KEYGEN_H
#define KEYGEN_H

#define OTP_BASE 0x1FFF7800

#include "boot.h"
#include "measure.h"
#include "monocypher-ed25519.h"
#include "stm32f4xx_ll_bus.h"
#include "transmit.h"
#include "utils.h"

// measurement_out receives the firmware measurement (MEASURE_DIGEST_SIZE bytes)
// so it can be signed in the attestation response. Caller must wipe it.
void derive_alias_key(uint8_t *secret_key, uint8_t *public_key,
                      uint8_t *measurement_out);

#endif