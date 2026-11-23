#ifndef __TRANSMIT_H
#define __TRANSMIT_H

// include uart header
#include "stm32f4xx_ll_usart.h"

// standard libraries
#include <stddef.h>
#include <stdint.h>

void UART_Send_Char(USART_TypeDef *USARTx, uint8_t data);
void UART_Send_String(USART_TypeDef *USARTx, const char *str);
void UART_Send_Hex(USART_TypeDef *USARTx, const uint8_t *buf, size_t len);
void UART_Send_Dec(USART_TypeDef *USARTx, uint32_t value);
void UART_Send_Bytes(USART_TypeDef *USARTx, const uint8_t *buf, size_t len);

// Receive one byte, giving up after timeout_cycles DWT cycles.
// Returns 1 on success, 0 on timeout. Clears overrun/framing errors.
int UART_Recv_Byte_Timeout(USART_TypeDef *USARTx, uint8_t *out,
                           uint32_t timeout_cycles);
#endif