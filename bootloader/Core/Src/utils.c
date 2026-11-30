#include "utils.h"
#include "stm32f4xx.h" // __get_MSP

void clear_key(uint8_t *key, size_t key_len) {
  volatile uint8_t *p = key;
  for (size_t i = 0; i < key_len; ++i) {
    p[i] = 0;
  }
}


int buf_is_zero(const uint8_t *buf, size_t len) {
  const volatile uint8_t *p = buf;
  uint8_t acc = 0;
  for (size_t i = 0; i < len; ++i) {
    acc |= p[i];
  }
  return acc == 0;
}

// Covers this function's own frame, saved registers and an exception frame.
#define SCRUB_STACK_MARGIN 256U

__attribute__((noinline)) int scrub_free_sram(int verify) {
  extern uint8_t _end; // end of .data/.bss, set by the linker script
  volatile uint32_t *lo = (volatile uint32_t *)(((uint32_t)&_end + 3U) & ~3U);
  volatile uint32_t *hi =
      (volatile uint32_t *)((__get_MSP() - SCRUB_STACK_MARGIN) & ~3U);

  for (volatile uint32_t *q = lo; q < hi; ++q) {
    *q = 0;
  }
  if (verify) {
#if WIPE_SELFTEST == 2
    *lo = 1; // self-test: the read-back below must trip
#endif
    for (volatile uint32_t *q = lo; q < hi; ++q) {
      if (*q != 0) {
        return 0;
      }
    }
  }
  return 1;
}
