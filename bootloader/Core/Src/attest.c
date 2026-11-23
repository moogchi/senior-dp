#include "attest.h"
#include "monocypher-ed25519.h"
#include "stm32f4xx.h"
#include "transmit.h"
#include "utils.h"

#define CYCLES_PER_MS (100000000U / 1000U) // HCLK = 100 MHz (see status.md)

int attest_respond(const uint8_t secret_key[64], const uint8_t public_key[32],
                   const uint8_t measurement[MEASURE_DIGEST_SIZE]) {
  // flush stale RX bytes (boot noise, line glitches) before announcing
  while (LL_USART_IsActiveFlag_RXNE(USART2)) {
    (void)LL_USART_ReceiveData8(USART2);
  }

  UART_Send_Bytes(USART2, (const uint8_t *)ATTEST_PROMPT, 4);

  // wait for the challenge magic; ignore anything else inside the window
  uint32_t start = DWT->CYCCNT;
  const uint32_t window = ATTEST_WINDOW_MS * CYCLES_PER_MS;
  uint8_t b = 0;
  int got = 0;
  for (;;) {
    uint32_t elapsed = DWT->CYCCNT - start;
    if (elapsed >= window) {
      return 0;
    }
    if (UART_Recv_Byte_Timeout(USART2, &b, window - elapsed) &&
        b == ATTEST_CHALLENGE_MAGIC) {
      got = 1;
      break;
    }
  }
  if (!got) {
    return 0;
  }

  // message = measurement || nonce — nonce MUST be inside the signed bytes
  uint8_t msg[MEASURE_DIGEST_SIZE + ATTEST_NONCE_LEN];
  for (int i = 0; i < MEASURE_DIGEST_SIZE; ++i) {
    msg[i] = measurement[i];
  }
  for (int i = 0; i < ATTEST_NONCE_LEN; ++i) {
    if (!UART_Recv_Byte_Timeout(USART2, &msg[MEASURE_DIGEST_SIZE + i],
                                ATTEST_BYTE_TIMEOUT_MS * CYCLES_PER_MS)) {
      clear_key(msg, sizeof(msg));
      return 0; // truncated challenge: send nothing, boot on
    }
  }

  uint8_t sig[64];
  crypto_ed25519_sign(sig, secret_key, msg, sizeof(msg));

  UART_Send_Bytes(USART2, (const uint8_t *)ATTEST_RESP_MAGIC, 4);
  UART_Send_Bytes(USART2, measurement, MEASURE_DIGEST_SIZE);
  UART_Send_Bytes(USART2, public_key, 32);
  UART_Send_Bytes(USART2, sig, sizeof(sig));

  clear_key(msg, sizeof(msg));
  clear_key(sig, sizeof(sig));
  return 1;
}
