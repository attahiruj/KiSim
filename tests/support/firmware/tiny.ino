// An ATtiny85 at 8 MHz with no Arduino core: reads a TMP102 with the USI in its two-wire mode, as
// Microchip's note AVR310 does, and sends the two bytes on PB1 at 9600 baud. PB4 is PWM.
#include <avr/io.h>
#include <util/delay.h>
#define SDA PB0
#define SCL PB2
static uint8_t transfer(uint8_t status) {
  USISR = status;
  do {
    _delay_us(5); USICR = _BV(USIWM1) | _BV(USICS1) | _BV(USICLK) | _BV(USITC);
    while (!(PINB & _BV(SCL))) ;
    _delay_us(4); USICR = _BV(USIWM1) | _BV(USICS1) | _BV(USICLK) | _BV(USITC);
  } while (!(USISR & _BV(USIOIF)));
  _delay_us(5);
  uint8_t data = USIDR;
  USIDR = 0xFF;
  DDRB |= _BV(SDA);
  return data;
}
static void start() {
  PORTB |= _BV(SDA) | _BV(SCL);
  while (!(PINB & _BV(SCL))) ;
  _delay_us(5); PORTB &= ~_BV(SDA);
  _delay_us(5); PORTB &= ~_BV(SCL);
  PORTB |= _BV(SDA);
}
static uint8_t put(uint8_t byte) {
  PORTB &= ~_BV(SCL);
  USIDR = byte; transfer(0xF0);
  DDRB &= ~_BV(SDA);
  return !(transfer(0xFE) & 1);
}
static uint8_t get(uint8_t more) {
  DDRB &= ~_BV(SDA);
  uint8_t byte = transfer(0xF0);
  USIDR = more ? 0x00 : 0xFF; transfer(0xFE);
  return byte;
}
static void stop() {
  PORTB &= ~_BV(SDA); PORTB |= _BV(SCL);
  while (!(PINB & _BV(SCL))) ;
  _delay_us(5); PORTB |= _BV(SDA); _delay_us(5);
}
static void say(uint8_t byte) {
  PORTB &= ~_BV(PB1); _delay_us(104);
  for (uint8_t i = 0; i < 8; i++, byte >>= 1) {
    if (byte & 1) PORTB |= _BV(PB1); else PORTB &= ~_BV(PB1);
    _delay_us(103);
  }
  PORTB |= _BV(PB1); _delay_us(208);
}
int main() {
  PORTB |= _BV(SDA) | _BV(SCL) | _BV(PB1); DDRB |= _BV(SDA) | _BV(SCL) | _BV(PB1) | _BV(PB4);
  USIDR = 0xFF; USICR = _BV(USIWM1) | _BV(USICS1) | _BV(USICLK); USISR = 0xF0;
  OCR1C = 249; OCR1B = 62; GTCCR = _BV(PWM1B) | _BV(COM1B1); TCCR1 = _BV(CS12);  // 4 kHz, a quarter
  for (;;) {
    start(); uint8_t there = put(0x90) && put(0);
    start(); there = there && put(0x91);
    uint8_t high = get(1), low = get(0);
    stop();
    say(there); say(high); say(low);
    _delay_ms(5);
  }
}
