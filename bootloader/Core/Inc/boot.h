#ifndef __BOOT_H
#define __BOOT_H

#include <stdint.h>
#include <stm32f4xx.h>

#define APP_BASE 0x08008000U // where firmware starts
#define APP_SLOT_LEN 491520U // 480 KB app slot
#define APP_SIG_LEN 64U      // Ed25519 secure-boot signature at the end of the slot
// measured/signed region: the whole slot except the signature trailer
#define APP_MEASURE_LEN (APP_SLOT_LEN - APP_SIG_LEN)
#define APP_SIG_ADDR (APP_BASE + APP_MEASURE_LEN) // 0x0807FFC0

void jump_to_app(uint32_t app_base);
#endif