/* An AVR microcontroller, run by simavr, for kisim/mcu/avr.py.

   kisim_avr_run() runs the program up to a clock cycle, but stops as soon as an instruction
   changes what a pin does, so that KiSim can put each change into the circuit at its exact time.
   Cycles count from when the chip was made, through resets. */
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

#include "avr.h"
#include "avr_adc.h"
#include "avr_ioport.h"
#include "sim_core.h"
#include "sim_cycle_timers.h"
#include "sim_interrupts.h"

#include "kisim.h"

static void quiet(avr_t *avr, const int level, const char *format, va_list args) {}

static void on_pins(avr_irq_t *irq, uint32_t value, void *param) {
    ((kisim_avr *)param)->pins_changed = 1;
}

static void on_byte(avr_irq_t *irq, uint32_t value, void *param) {
    kisim_avr *k = param;
    if (k->out_length < OUT_SIZE)
        k->out[k->out_length++] = value;
}

static void on_ready(avr_irq_t *irq, uint32_t value, void *param) {
    if (value)
        ((kisim_avr *)param)->uart_ready = 1;
}

/* A typed byte takes as long to arrive as one on the pin does */
static avr_cycle_count_t on_typed(avr_t *avr, avr_cycle_count_t when, void *param) {
    kisim_avr *k = param;
    k->typing = 0;
    uint8_t byte = k->in[k->in_start];
    k->in_start = (k->in_start + 1) % IN_SIZE;
    k->in_length--;
    avr_raise_irq(k->uart_in, byte);
    return 0;
}

/* What each pin does now, from the port registers and the buses */
static void read_pins(kisim_avr *k, uint8_t *pins) {
    for (int i = 0; i < PORTS; i++) {
        avr_ioport_state_t state;
        if (!k->has_port[i])
            continue;
        avr_ioctl(k->avr, AVR_IOCTL_IOPORT_GETSTATE('A' + i), &state);
        pins[2 * i] = state.ddr;
        pins[2 * i + 1] = state.port;
    }
    buses_pins(k, pins);
}

/* Tell simavr the level of every pin of a port. As "external" levels it keeps them, where it
   would otherwise read an input with its pull-up on as high whatever holds it low */
static void set_levels(kisim_avr *k, int i, uint8_t levels) {
    avr_ioport_external_t external = { .name = 'A' + i, .mask = 0xff, .value = levels };
    avr_ioctl(k->avr, AVR_IOCTL_IOPORT_SET_EXTERNAL('A' + i), &external);
    avr_raise_irq(k->port_irq[i] + IOPORT_IRQ_PIN_ALL_IN, levels);
    k->levels[i] = levels;
}

/* Look at the pins again. Whether one that has something on it does something else now. One that
   has nothing on it is at what the chip itself does with it */
static int pins_differ(kisim_avr *k) {
    uint8_t now[sizeof k->pins] = {0};
    read_pins(k, now);
    for (int i = 0; i < PORTS; i++) {
        uint8_t alone = k->alone[i];
        if (!alone)
            continue;
        uint8_t levels = (k->levels[i] & ~alone) | (now[2 * i + 1] & alone);
        if (levels != k->levels[i])
            set_levels(k, i, levels);
        now[2 * i] &= ~alone;
        now[2 * i + 1] &= ~alone;
    }
    int differ = memcmp(k->pins, now, sizeof now) != 0;
    memcpy(k->pins, now, sizeof now);
    return differ;
}

static void after_reset(kisim_avr *k) {
    k->uart_ready = k->typing = 0;
    k->pins_changed = 1;
    buses_reset(k);
    for (int i = 0; i < PORTS; i++)
        if (k->has_port[i])
            set_levels(k, i, k->levels[i]);
}

EXPORT kisim_avr *kisim_avr_new(const char *core, uint32_t hertz) {
    avr_global_logger_set(quiet);
    avr_t *avr = avr_make_mcu_by_name(core);
    if (!avr)
        return NULL;
    avr_init(avr);
    avr->log = LOG_NONE;
    avr->frequency = hertz;
    avr->vcc = avr->avcc = avr->aref = 5000;
    kisim_avr *k = calloc(1, sizeof *k);
    k->avr = avr;
    for (int i = 0; i < PORTS; i++) {
        avr_ioport_state_t state;
        if (avr_ioctl(avr, AVR_IOCTL_IOPORT_GETSTATE('A' + i), &state) != 0)
            continue;
        k->has_port[i] = 1;
        k->port_irq[i] = avr_io_getirq(avr, AVR_IOCTL_IOPORT_GETIRQ('A' + i), 0);
        static const int watched[] = { IOPORT_IRQ_DIRECTION_ALL, IOPORT_IRQ_REG_PORT };
        for (int j = 0; j < 2; j++) {
            avr_irq_t *irq = k->port_irq[i] + watched[j];
            irq->flags &= ~IRQ_FLAG_FILTERED; /* or the first write after a reset is not told */
            avr_irq_register_notify(irq, on_pins, k);
        }
    }
    for (int i = 0; i < ANALOG; i++)
        k->adc_irq[i] = avr_io_getirq(avr, AVR_IOCTL_ADC_GETIRQ, ADC_IRQ_ADC0 + i);
    k->uart_in = avr_io_getirq(avr, AVR_IOCTL_UART_GETIRQ('0'), UART_IRQ_INPUT);
    if (k->uart_in) {
        uint32_t flags = 0; /* neither print to the terminal nor sleep */
        avr_ioctl(avr, AVR_IOCTL_UART_SET_FLAGS('0'), &flags);
        avr_irq_register_notify(k->uart_in + UART_IRQ_OUTPUT, on_byte, k);
        avr_irq_register_notify(k->uart_in + UART_IRQ_OUT_XON, on_ready, k);
    }
    buses_init(k);
    after_reset(k);
    return k;
}

/* Pin `bit` of `port` (0 for A) has this job, one of those in avr.h */
EXPORT void kisim_avr_job(kisim_avr *k, int job, int port, int bit) {
    k->jobs[job].port = port;
    k->jobs[job].mask = 1 << bit;
}

/* Each port's pins that have nothing on them */
EXPORT void kisim_avr_alone(kisim_avr *k, const uint8_t *alone) {
    memcpy(k->alone, alone, PORTS);
    k->pins_changed = 1;
}

/* A serial port's input turned high or low at `cycle`, which may have passed */
EXPORT void kisim_avr_edge(kisim_avr *k, int port, int bit, int high, uint64_t cycle) {
    buses_edge(k, port, 1 << bit, high, cycle);
}

/* Which buses, of WHOLE_I2C and WHOLE_SPI, may hand over the bytes they send whole, rather than bit
   by bit on their pins. For those with only KiSim's own devices on them, it is much quicker */
EXPORT void kisim_avr_whole(kisim_avr *k, int buses) {
    k->whole = buses;
}

/* Take the byte that made kisim_avr_run() return 2: which bus sent it, times 256, and the byte */
EXPORT int kisim_avr_byte(kisim_avr *k) {
    int found = k->byte_ready << 8 | k->byte;
    k->byte_ready = 0;
    return found;
}

/* What the SPI device sent during that byte */
EXPORT void kisim_avr_answer(kisim_avr *k, uint8_t byte) {
    k->spi.in = byte;
}

EXPORT void kisim_avr_free(kisim_avr *k) {
    if (!k)
        return;
    avr_terminate(k->avr);
    free(k->avr);
    free(k);
}

/* Put `size` bytes of program at `address`. 0, or -1 if they do not fit */
EXPORT int kisim_avr_load(kisim_avr *k, const uint8_t *code, uint32_t size, uint32_t address) {
    uint32_t flash = k->avr->flashend + 1;
    if (address > flash || size > flash - address)
        return -1;
    memcpy(k->avr->flash + address, code, size);
    return 0;
}

EXPORT void kisim_avr_reset(kisim_avr *k) {
    k->base += k->avr->cycle;
    avr_reset(k->avr);
    k->last = 0;
    after_reset(k);
}

EXPORT uint64_t kisim_avr_cycle(kisim_avr *k) {
    return k->base + k->avr->cycle;
}

/* The address of the instruction it is at, in bytes */
EXPORT uint32_t kisim_avr_pc(kisim_avr *k) {
    return k->avr->pc;
}

EXPORT const uint8_t *kisim_avr_pins(kisim_avr *k) {
    return k->pins;
}

/* Bytes for the serial port to receive. Returns how many there was room for */
EXPORT unsigned kisim_avr_serial_in(kisim_avr *k, const uint8_t *bytes, unsigned size) {
    unsigned taken = 0;
    while (taken < size && k->in_length < IN_SIZE)
        k->in[(k->in_start + k->in_length++) % IN_SIZE] = bytes[taken++];
    return taken;
}

/* Take what the serial port sent since the last call. `into` has room for `size` bytes */
EXPORT unsigned kisim_avr_serial_out(kisim_avr *k, uint8_t *into, unsigned size) {
    unsigned length = k->out_length < size ? k->out_length : size;
    memcpy(into, k->out, length);
    memmove(k->out, k->out + length, k->out_length - length);
    k->out_length -= length;
    return length;
}

/* Run until cycle `until`, or just past the first change to a pin. `levels` are each port's
   pins, A to L, as they read; `millivolts` each analog input's; `supply` and `reference` are in
   millivolts too. Returns 0 at `until`, 1 for a pin change, 2 for a whole byte,
   -1 if the program crashed. */
EXPORT int kisim_avr_run(kisim_avr *k, uint64_t until, const uint8_t *levels,
                         const uint16_t *millivolts, unsigned supply, unsigned reference) {
    avr_t *avr = k->avr;
    avr->vcc = avr->avcc = supply;
    avr->aref = reference;
    for (int i = 0; i < PORTS; i++) {
        uint8_t level = (levels[i] & ~k->alone[i]) | (k->levels[i] & k->alone[i]);
        if (k->has_port[i] && level != k->levels[i])
            set_levels(k, i, level);
    }
    for (int i = 0; i < ANALOG; i++)
        if (k->adc_irq[i] && millivolts[i] != k->millivolts[i])
            avr_raise_irq(k->adc_irq[i], k->millivolts[i] = millivolts[i]);

    while (k->base + avr->cycle < until || k->pins_changed || k->byte_ready) {
        if (k->pins_changed) {
            k->pins_changed = 0;
            if (pins_differ(k))
                return 1;
            continue;
        }
        if (k->byte_ready)
            return 2;
        if (k->in_length && k->uart_ready && !k->typing) {
            k->uart_ready = 0; /* until the program has taken it: nothing typed gets lost */
            k->typing = 1;
            avr_cycle_timer_register(avr, k->uart[0].p->cycles_per_byte, on_typed, k);
        }
        /* As simavr's avr_callback_run_raw(), but never sleeping past `until`, and without
           stopping for good at a sleep or an endless loop with interrupts off */
        if (avr->state == cpu_Running)
            avr->pc = avr_run_one(avr);
        avr_cycle_count_t sleep = avr_cycle_timer_process(avr);
        if (avr->state == cpu_Sleeping) {
            uint64_t now = k->base + avr->cycle, left = until > now ? until - now : 1;
            avr->cycle += sleep + 1 < left ? sleep + 1 : left;
        } else if (avr->state != cpu_Running) {
            return -1;
        }
        if (avr->interrupt_state)
            avr_service_interrupts(avr);
        if (avr->cycle < k->last) { /* the watchdog reset it */
            k->base += k->last;
            after_reset(k);
        }
        k->last = avr->cycle;
    }
    return 0;
}
