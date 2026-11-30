#ifndef __UTILS_H
#define __UTILS_H

#include <stddef.h>
#include <stdint.h>

void clear_key(uint8_t *key, size_t key_len);

// Returns 1 if all len bytes are zero (volatile reads, not optimised away).
int buf_is_zero(const uint8_t *buf, size_t len);

// Zero all SRAM between the end of .bss/heap (_end) and the current stack
// pointer minus a safety margin: stack frames of earlier calls (derive, sign)
// and warm-reset remnants. Never touches .data/.bss or live stack frames.
// If verify is non-zero, reads the region back. Returns 1 if verified zero
// (always 1 when verify == 0).
int scrub_free_sram(int verify);

#endif
