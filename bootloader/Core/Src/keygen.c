#include "keygen.h"

void derive_alias_key(uint8_t *secret_key, uint8_t *public_key,
                      const uint8_t measurement[MEASURE_DIGEST_SIZE]) {
  // disable dma
  LL_AHB1_GRP1_DisableClock(LL_AHB1_GRP1_PERIPH_DMA1);
  LL_AHB1_GRP1_DisableClock(LL_AHB1_GRP1_PERIPH_DMA2);

  // read uds from otp
  uint8_t uds[32] = {0};
#if defined(USE_OTP_UDS) && USE_OTP_UDS
  const uint8_t *otp = (const uint8_t *)OTP_BASE;
  for (int i = 0; i < 32; ++i) {
    uds[i] = otp[i];
  }
#else
  // placeholder: identical to unburned OTP, so dev keys stay reproducible
  for (int i = 0; i < 32; ++i) {
    uds[i] = 0xFF;
  }
#endif

  // derive cdi
  uint8_t cdi[MEASURE_DIGEST_SIZE];
  derive(cdi, uds, sizeof(uds), measurement, MEASURE_DIGEST_SIZE);

  clear_key(uds, sizeof(uds));

  // ed25519 keypair gen — wipes cdi as a side effect
  crypto_ed25519_key_pair(secret_key, public_key, cdi);
}