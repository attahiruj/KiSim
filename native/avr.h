/* What avr.c and buses.c share. */
#ifndef KISIM_AVR_H
#define KISIM_AVR_H

#include "avr_spi.h"
#include "avr_twi.h"
#include "avr_uart.h"
#include "sim_avr.h"

#define PORTS 12 /* A to L */
#define ANALOG 16
#define UARTS 4
#define OUT_SIZE 65536
#define IN_SIZE 4096
#define EDGES 256  /* on a serial pin, not looked at yet: many times what comes in LATE */
#define LATE 100000 /* a second divided by this: how late an edge may be told of. See APART in
                       kisim/logic/scheduler.py */
#define BREAKS 64
#define WAITING 16 /* bytes on their way to a serial pin; a real one holds 2 */

/* The jobs a pin may have, as kisim/mcu/avr.py numbers them */
enum { SDA, SCL, SCK, MOSI, MISO, RXD0, TXD0, JOBS = RXD0 + 2 * UARTS };

/* Buses whose bytes go over whole, as kisim/mcu/avr.py numbers them: see kisim_avr_whole() */
enum { WHOLE_I2C = 1, WHOLE_SPI = 2 };

typedef struct kisim_avr kisim_avr;

typedef struct twi_bus {
    avr_twi_t *p;                 /* NULL if the chip has none */
    int step, owned, reading, addressing;
    int bit;                      /* 0 to 7, then 8 for the acknowledge */
    int sda, scl;                 /* 0 holds it low, 1 lets go */
    int busy;                     /* between anyone's start and stop */
    uint8_t out, in, acknowledge;
} twi_bus;

typedef struct spi_bus {
    avr_spi_t *p;
    int step, bit, clock, data, whole;
    uint8_t out, in;
} spi_bus;

typedef struct uart_line {
    kisim_avr *k;
    avr_uart_t *p;
    int number;
    avr_io_write_t control;       /* simavr's own handler of UCSRnB, and its parameter */
    void *control_param;
    int sending, level;
    uint32_t frame, frame_bits, bit_cycles;
    uint8_t waiting[WAITING];
    unsigned first, count;
    struct { uint64_t cycle; int high; } edges[EDGES]; /* what the pin did, and when */
    unsigned first_edge, edge_count;
    int line;                     /* the pin's level up to the first of them */
    int receiving, received_bits;
    uint32_t received, receive_cycles;
    uint64_t receive_start;       /* the start bit's edge */
} uart_line;

struct kisim_avr {
    avr_t *avr;
    uint64_t base;                /* cycles before the latest reset */
    avr_cycle_count_t last;       /* to notice a reset, which sets the cycle count back to 0 */
    int pins_changed;
    int whole;                    /* the buses that may send whole bytes */
    int byte_ready;               /* which has sent one, or 0 */
    uint8_t byte;
    uint8_t has_port[PORTS];
    uint8_t pins[PORTS * 2];      /* for each port: which pins are outputs, and high or pulled up */
    uint8_t alone[PORTS];         /* pins with nothing on them, whose changes nobody needs */
    uint8_t levels[PORTS];
    uint16_t millivolts[ANALOG];
    avr_irq_t *port_irq[PORTS], *adc_irq[ANALOG], *uart_in;
    int stopped, stepping, passing; /* for a debugger. passing: go past a breakpoint it is at */
    uint32_t breaks[BREAKS];      /* addresses in bytes */
    unsigned break_count;
    int uart_ready, typing;
    uint8_t out[OUT_SIZE], in[IN_SIZE];
    unsigned out_length, in_start, in_length;
    struct { uint8_t port, mask; } jobs[JOBS]; /* mask 0: no such pin */
    twi_bus twi;
    spi_bus spi;
    uart_line uart[UARTS];
};

void buses_init(kisim_avr *k);
void buses_reset(kisim_avr *k);

/* Put what the buses do over what the port registers say, in `pins` as in kisim_avr */
void buses_pins(kisim_avr *k, uint8_t *pins);

/* A port's levels are about to change: notice when a transfer begins and ends on the I2C bus */
void buses_levels(kisim_avr *k, int port, uint8_t before, uint8_t after);

/* A pin turned high or low at `cycle`, which may have passed */
void buses_edge(kisim_avr *k, int port, uint8_t mask, int high, uint64_t cycle);

#endif
