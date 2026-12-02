/* Host build of the bootloader's secure-boot path, for test_secureboot.py.
 * Uses the bootloader's own measure() and secure_boot_verify() sources.
 *   secureboot_host_check <signed-image> <pubkey-hex>   -> exit 0 iff it would boot
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "measure.h"
#include "secureboot.h"

#define APP_SLOT_LEN 491520u
#define APP_SIG_LEN 64u
#define APP_MEASURE_LEN (APP_SLOT_LEN - APP_SIG_LEN)

void clear_key(void *p, size_t n) { volatile unsigned char *v = p; while (n--) *v++ = 0; }

int main(int argc, char **argv) {
  if (argc != 3) return 2;
  static uint8_t img[APP_SLOT_LEN];
  FILE *f = fopen(argv[1], "rb");
  if (!f || fread(img, 1, sizeof img, f) != sizeof img) return 2;
  fclose(f);
  uint8_t pub[32];
  for (int i = 0; i < 32; i++) if (sscanf(argv[2] + 2 * i, "%2hhx", &pub[i]) != 1) return 2;

  uint8_t m[MEASURE_DIGEST_SIZE];
  measure(m, img, APP_MEASURE_LEN);
  for (int i = 0; i < 32; i++) printf("%02x", m[i]);
  printf("\n");
  /* same double check as main.c */
  if (secure_boot_verify(img + APP_MEASURE_LEN, pub, m) != SECBOOT_OK) return 1;
  if (secure_boot_verify(img + APP_MEASURE_LEN, pub, m) != SECBOOT_OK) return 1;
  return 0;
}
