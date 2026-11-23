#include "transmit.h"
#include "stm32f4xx.h" // DWT / CoreDebug

void UART_Send_Char(USART_TypeDef *USARTx, uint8_t data) {
  while (!LL_USART_IsActiveFlag_TXE(USARTx)) {
    // do nothing till txe buf is empty
  }

  LL_USART_TransmitData8(USARTx, data);
}

void UART_Send_String(USART_TypeDef *USARTx, const char *str) {
  while (*str) { // while string is still not complete
    UART_Send_Char(USARTx, *str++);
  }

  // wait till tx line is empty
  while (!LL_USART_IsActiveFlag_TC(USARTx)) {
  }
}

void UART_Send_Hex(USART_TypeDef *USARTx, const uint8_t *buf, size_t len) {
  const char hex[] = "0123456789abcdef";
  for (size_t i = 0; i < len; ++i) {
    UART_Send_Char(USARTx, hex[buf[i] >> 4]);   // most significant 4 bits
    UART_Send_Char(USARTx, hex[buf[i] & 0x0F]); // least significant 4 bits
  }
  UART_Send_String(USARTx, "\r\n");
}

void UART_Send_Dec(USART_TypeDef *USARTx, uint32_t value) {
  char buf[11]; // max 10 digits for uint32_t, plus null
  int i = 10;
  buf[i] = '\0';

  if (value == 0) {
    UART_Send_Char(USARTx, '0');
    return;
  }

  while (value > 0) {
    buf[--i] = '0' + (value % 10);
    value /= 10;
  }

  UART_Send_String(USARTx, &buf[i]);
  UART_Send_String(USARTx, "\r\n");
}

void UART_Send_Bytes(USART_TypeDef *USARTx, const uint8_t *buf, size_t len) {
  for (size_t i = 0; i < len; ++i) {
    UART_Send_Char(USARTx, buf[i]);
  }
  while (!LL_USART_IsActiveFlag_TC(USARTx)) {
  }
}

int UART_Recv_Byte_Timeout(USART_TypeDef *USARTx, uint8_t *out,
                           uint32_t timeout_cycles) {
  uint32_t start = DWT->CYCCNT;
  while ((uint32_t)(DWT->CYCCNT - start) < timeout_cycles) {
    if (LL_USART_IsActiveFlag_ORE(USARTx) || LL_USART_IsActiveFlag_FE(USARTx) ||
        LL_USART_IsActiveFlag_NE(USARTx)) {
      // F4: error flags clear by reading SR (done above) then DR
      (void)LL_USART_ReceiveData8(USARTx);
      continue;
    }
    if (LL_USART_IsActiveFlag_RXNE(USARTx)) {
      *out = LL_USART_ReceiveData8(USARTx);
      return 1;
    }
  }
  return 0;
}
