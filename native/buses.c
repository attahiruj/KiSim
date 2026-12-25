/* The AVR's I2C (TWI), SPI and serial ports, bit by bit on its pins.

   simavr hands over whole bytes, to C code that stands for the other device. Here the other
   devices are KiSim's, or the user's circuit, and see only pins. So these take over the registers
   of simavr's TWI and SPI, and send and receive what its UART does.

   Each is a timer that makes one change to the pins at a time and then waits for it to reach the
   circuit: the levels it reads are always those after its last change. The chip is the I2C
   controller and the SPI controller only, never the device that answers one. */
#include <string.h>

#include "avr.h"
#include "sim_core.h"
#include "sim_cycle_timers.h"
#include "sim_interrupts.h"

static int level(kisim_avr *k, int job) {
    return (k->levels[k->jobs[job].port] & k->jobs[job].mask) != 0;
}

static int is_output(kisim_avr *k, int job) {
    int port = k->jobs[job].port;
    return ((k->pins[2 * port] | k->alone[port]) & k->jobs[job].mask) != 0;
}

/* A change is still on its way to the circuit: come back once it is there */
#define AFTER_LAST_CHANGE(k) \
    if ((k)->pins_changed) return (k)->avr->cycle + 1

static avr_io_t *find(avr_t *avr, const char *kind, int skip) {
    for (avr_io_t *io = avr->io_port; io; io = io->next)
        if (!strcmp(io->kind, kind) && !skip--)
            return io;
    return NULL;
}

static void take_write(avr_t *avr, avr_io_addr_t address, avr_io_write_t write, void *param) {
    avr->io[AVR_DATA_TO_IO(address)].w.c = write;
    avr->io[AVR_DATA_TO_IO(address)].w.param = param;
}

static void take_read(avr_t *avr, avr_io_addr_t address, avr_io_read_t read, void *param) {
    avr->io[AVR_DATA_TO_IO(address)].r.c = read;
    avr->io[AVR_DATA_TO_IO(address)].r.param = param;
}

/* --- I2C */

enum {
    IDLE, START_DATA, START_RISE, START_HIGH, START_LOW,
    BIT_DATA, BIT_RISE, BIT_END, BYTE_END, STOP_DATA, STOP_RISE, STOP_HIGH,
};

/* The status codes in TWSR */
enum {
    STARTED = 0x08, STARTED_AGAIN = 0x10, WRITE_ADDRESS = 0x18, WRITE_DATA = 0x28, LOST = 0x38,
    READ_ADDRESS = 0x40, READ_DATA = 0x50, NOT_ACKNOWLEDGED = 0x08, NOTHING = 0xf8,
};

static void twi_done(kisim_avr *k, uint8_t status) {
    k->twi.step = IDLE;
    avr_regbit_setto_raw(k->avr, k->twi.p->twsr, status);
    avr_raise_interrupt(k->avr, &k->twi.p->twi);
}

static uint32_t twi_half(kisim_avr *k) {
    avr_twi_t *p = k->twi.p;
    return 8 + ((uint32_t)k->avr->data[p->r_twbr] << 2 * avr_regbit_get(k->avr, p->twps));
}

static void twi_lines(kisim_avr *k, int sda, int scl) {
    k->twi.sda = sda;
    k->twi.scl = scl;
    k->pins_changed = 1;
}

static avr_cycle_count_t twi_step(avr_t *avr, avr_cycle_count_t when, void *param) {
    kisim_avr *k = param;
    twi_bus *t = &k->twi;
    AFTER_LAST_CHANGE(k);
    uint32_t half = twi_half(k);
    switch (t->step) {
    case START_DATA: /* again, without a stop: SCL is held low */
        twi_lines(k, 1, 0);
        t->step = START_RISE;
        return when + half;
    case START_RISE:
        twi_lines(k, 1, 1);
        t->step = START_HIGH;
        return when + half;
    case START_HIGH: /* once both lines are free. Without pull-ups they never are */
        if (!level(k, SCL) || !level(k, SDA) || (t->busy && !t->owned))
            return when + half;
        twi_lines(k, 0, 1);
        t->step = START_LOW;
        return when + half;
    case START_LOW:
        twi_lines(k, 0, 0);
        twi_done(k, t->owned ? STARTED_AGAIN : STARTED);
        t->owned = t->addressing = 1;
        t->reading = 0; /* the address is always written */
        return 0;
    case BIT_DATA: {
        int bit = 1;
        if (t->bit == 0 && !t->reading && k->whole & WHOLE_I2C) {
            t->bit = 8; /* the acknowledge goes over the pins as ever */
            t->step = BYTE_END;
            return when + 16 * half - half / 4;
        }
        if (t->bit == 8)
            bit = !(t->reading && t->acknowledge);
        else if (!t->reading)
            bit = t->out >> (7 - t->bit) & 1;
        twi_lines(k, bit, 0);
        t->step = BIT_RISE;
        return when + half - half / 4;
    }
    case BIT_RISE:
        twi_lines(k, t->sda, 1);
        t->step = BIT_END;
        return when + half;
    case BIT_END: {
        if (!level(k, SCL))
            return when + half / 4; /* the device stretches the clock */
        int bit = level(k, SDA);
        if (t->bit < 8) {
            t->in = t->in << 1 | bit;
            if (!t->reading && t->sda && !bit) { /* another controller holds it low */
                t->owned = 0;
                twi_lines(k, 1, 1);
                twi_done(k, LOST);
                return 0;
            }
        }
        twi_lines(k, t->sda, 0);
        if (t->bit++ < 8) {
            t->step = BIT_DATA;
            return when + half / 4;
        }
        if (t->reading) {
            avr->data[t->p->r_twdr] = t->in;
            twi_done(k, READ_DATA + (t->acknowledge ? 0 : NOT_ACKNOWLEDGED));
        } else if (t->addressing) {
            t->addressing = 0;
            t->reading = t->out & 1;
            twi_done(k, (t->reading ? READ_ADDRESS : WRITE_ADDRESS) + (bit ? NOT_ACKNOWLEDGED : 0));
        } else {
            twi_done(k, WRITE_DATA + (bit ? NOT_ACKNOWLEDGED : 0));
        }
        return 0;
    }
    case BYTE_END:
        k->byte = t->out;
        k->byte_ready = WHOLE_I2C;
        t->step = BIT_DATA;
        return when + half / 4;
    case STOP_DATA:
        twi_lines(k, 0, 0);
        t->step = STOP_RISE;
        return when + half;
    case STOP_RISE:
        twi_lines(k, 0, 1);
        t->step = STOP_HIGH;
        return when + half;
    case STOP_HIGH:
        if (!level(k, SCL))
            return when + half / 4;
        twi_lines(k, 1, 1);
        t->owned = 0;
        avr_regbit_clear(avr, t->p->twsto);
        avr_regbit_setto_raw(avr, t->p->twsr, NOTHING);
        t->step = avr_regbit_get(avr, t->p->twsta) ? START_HIGH : IDLE;
        return t->step == IDLE ? 0 : when + half;
    }
    return 0;
}

static void twi_go(kisim_avr *k, int step, uint32_t cycles) {
    k->twi.step = step;
    avr_cycle_timer_register(k->avr, cycles, twi_step, k);
}

static void twi_control(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    kisim_avr *k = param;
    twi_bus *t = &k->twi;
    uint8_t flag = t->p->twi.raised.mask << t->p->twi.raised.bit;
    int raised = avr_regbit_get(avr, t->p->twi.raised);
    avr_core_watch_write(avr, address, (value & ~flag) | (raised ? flag : 0));
    k->pins_changed = 1; /* it takes the pins over, or gives them back */
    if (!avr_regbit_get(avr, t->p->twen)) {
        avr_cycle_timer_cancel(avr, twi_step, k);
        t->step = IDLE;
        t->owned = t->busy = 0;
        t->sda = t->scl = 1;
        return;
    }
    if (!(value & flag)) {
        if (raised) /* its interrupt may have been turned on just now */
            avr_raise_interrupt(avr, &t->p->twi);
        return;
    }
    avr_clear_sticky_interrupt(avr, &t->p->twi);
    if (t->step != IDLE)
        return;
    uint32_t half = twi_half(k);
    if (avr_regbit_get(avr, t->p->twsto)) {
        if (t->owned) {
            twi_go(k, STOP_DATA, half / 4);
            return;
        }
        avr_regbit_clear(avr, t->p->twsto);
        avr_regbit_setto_raw(avr, t->p->twsr, NOTHING);
    }
    if (avr_regbit_get(avr, t->p->twsta)) {
        t->reading = 0;
        twi_go(k, t->owned ? START_DATA : START_HIGH, t->owned ? half / 4 : half);
    } else if (t->owned) {
        t->bit = 0;
        t->out = avr->data[t->p->r_twdr];
        t->acknowledge = avr_regbit_get(avr, t->p->twea);
        twi_go(k, BIT_DATA, half / 4);
    }
}

static void twi_data(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    avr_core_watch_write(avr, address, value);
}

static uint8_t twi_read(avr_t *avr, avr_io_addr_t address, void *param) {
    return avr_core_watch_read(avr, address);
}

/* Only the prescaler can be written */
static void twi_status(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    avr_core_watch_write(avr, address, (avr->data[address] & 0xf8) | (value & 0x03));
}

/* --- SPI */

enum { LEAD = 1, TRAIL, FINISH, BYTE_SENT, BYTE_DONE };
#define ORDER 0x20 /* SPCR's bits: least significant bit first, */
#define POLARITY 0x08 /* the clock rests high, */
#define PHASE 0x04    /* and data is taken at its second edge */

static avr_cycle_count_t spi_step(avr_t *avr, avr_cycle_count_t when, void *param) {
    kisim_avr *k = param;
    spi_bus *s = &k->spi;
    AFTER_LAST_CHANGE(k);
    uint8_t control = avr->data[s->p->r_spcr];
    int rest = (control & POLARITY) != 0, late = (control & PHASE) != 0;
    uint32_t half = (uint32_t[]){2, 8, 32, 64}[control & 3];
    if (avr_regbit_get(avr, s->p->spr[2]))
        half /= 2;
#define TAKE() (s->in = s->in << 1 | level(k, MISO))
#define PUT() (s->data = s->out >> (7 - s->bit) & 1)
    if (s->step == LEAD && s->whole) {
        s->step = BYTE_SENT;
        return when + (late ? 16 : 15) * half - 1;
    }
    if (s->step == BYTE_SENT) {
        k->byte = s->out;
        k->byte_ready = WHOLE_SPI;
        s->step = BYTE_DONE; /* by when kisim_avr_answer() has set `in` */
        return when + 1;
    }
    k->pins_changed = s->step != BYTE_DONE;
    switch (s->step) {
    case LEAD:
        if (late) {
            if (s->bit)
                TAKE();
            PUT();
        }
        s->clock = !rest;
        s->step = TRAIL;
        return when + half;
    case TRAIL:
        if (!late)
            TAKE();
        s->clock = rest;
        if (++s->bit < 8) {
            if (!late)
                PUT();
            s->step = LEAD;
            return when + half;
        }
        if (late) {
            s->step = FINISH;
            return when + half;
        }
        break;
    case FINISH:
        TAKE();
    }
    if (control & ORDER) {
        uint8_t turned = 0;
        for (int i = 0; i < 8; i++)
            turned |= (s->in >> i & 1) << (7 - i);
        s->in = turned;
    }
    s->step = 0;
    avr->data[s->p->r_spdr] = s->in;
    avr_raise_interrupt(avr, &s->p->spi);
    return 0;
}

static void spi_data(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    kisim_avr *k = param;
    spi_bus *s = &k->spi;
    if (s->step)
        return; /* a byte is still on its way: this one is lost, as the datasheet says */
    avr_clear_sticky_interrupt(avr, &s->p->spi);
    if (!avr_regbit_get(avr, s->p->spe) || !avr_regbit_get(avr, s->p->mstr))
        return;
    uint8_t control = avr->data[s->p->r_spcr];
    s->out = value;
    if (control & ORDER) {
        s->out = 0;
        for (int i = 0; i < 8; i++)
            s->out |= (value >> i & 1) << (7 - i);
    }
    s->in = 0;
    s->bit = 0;
    s->step = LEAD;
    /* KiSim's devices do modes 0 and 3, and hear nothing from pins that are not outputs */
    s->whole = k->whole & WHOLE_SPI && !(control & POLARITY) == !(control & PHASE) &&
               is_output(k, SCK) && is_output(k, MOSI);
    if (!(control & PHASE) && !s->whole) {
        s->data = s->out >> 7;
        k->pins_changed = 1;
    }
    avr_cycle_timer_register(avr, 2, spi_step, k);
}

static uint8_t spi_read(avr_t *avr, avr_io_addr_t address, void *param) {
    kisim_avr *k = param;
    avr_clear_sticky_interrupt(avr, &k->spi.p->spi);
    return avr_core_watch_read(avr, address);
}

static void spi_control(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    kisim_avr *k = param;
    avr_core_watch_write(avr, address, value);
    if (!k->spi.step)
        k->spi.clock = (value & POLARITY) != 0;
    k->pins_changed = 1;
}

/* --- Serial ports */

static uint32_t uart_bit_cycles(uart_line *u) {
    avr_t *avr = u->k->avr;
    uint32_t rate = avr_regbit_get(avr, u->p->ubrrl) | avr_regbit_get(avr, u->p->ubrrh) << 8;
    return (rate + 1) * (avr_regbit_get(avr, u->p->u2x) ? 8 : 16);
}

static int uart_data_bits(uart_line *u) {
    avr_t *avr = u->k->avr;
    int size = 5 + avr_regbit_get(avr, u->p->ucsz);
    return size > 8 ? 8 : size;
}

static avr_cycle_count_t uart_send_step(avr_t *avr, avr_cycle_count_t when, void *param) {
    uart_line *u = param;
    AFTER_LAST_CHANGE(u->k);
    if (!u->frame_bits) {
        if (!u->count) {
            u->sending = 0;
            return 0;
        }
        uint32_t byte = u->waiting[u->first];
        u->first = (u->first + 1) % WAITING;
        u->count--;
        int bits = uart_data_bits(u), stops = 1 + avr_regbit_get(avr, u->p->usbs);
        uint8_t parity = avr->data[u->p->r_ucsrc] >> 4 & 3; /* 2 is even, 3 odd */
        byte &= (1u << bits) - 1;
        u->frame = byte << 1;
        u->frame_bits = 1 + bits;
        if (parity & 2)
            u->frame |= (uint32_t)(__builtin_parity(byte) ^ (parity & 1)) << u->frame_bits++;
        while (stops--)
            u->frame |= 1u << u->frame_bits++;
        u->bit_cycles = uart_bit_cycles(u);
    }
    int bit = u->frame & 1;
    if (bit != u->level) {
        u->level = bit;
        u->k->pins_changed = 1;
    }
    u->frame >>= 1;
    u->frame_bits--;
    return when + u->bit_cycles;
}

static void uart_on_byte(avr_irq_t *irq, uint32_t value, void *param) {
    uart_line *u = param;
    kisim_avr *k = u->k;
    int job = TXD0 + 2 * u->number;
    if (!k->jobs[job].mask || k->alone[k->jobs[job].port] & k->jobs[job].mask)
        return; /* nobody can see it */
    if (u->count == WAITING)
        return;
    u->waiting[(u->first + u->count++) % WAITING] = value;
    if (!u->sending) {
        u->sending = 1;
        u->frame_bits = 0;
        avr_cycle_timer_register(k->avr, 1, uart_send_step, u);
    }
}

/* Receiving looks back in time. When two processors run beside each other one may be a little
   ahead, and hear of what the other did after it happened. So edges come with their times, and
   each bit is read once every edge up to its middle must be known. */
static int uart_level_at(uart_line *u, uint64_t cycle) {
    while (u->edge_count && u->edges[u->first_edge].cycle <= cycle) {
        u->line = u->edges[u->first_edge].high;
        u->first_edge = (u->first_edge + 1) % EDGES;
        u->edge_count--;
    }
    return u->line;
}

/* How long to wait before reading the current bit */
static avr_cycle_count_t uart_next_look(uart_line *u) {
    uint64_t middle = u->receive_start + u->receive_cycles / 2 +
                      (uint64_t)u->received_bits * u->receive_cycles;
    uint64_t look = middle + u->k->avr->frequency / LATE, now = u->k->base + u->k->avr->cycle;
    return look > now ? look - now : 1;
}

static avr_cycle_count_t uart_receive_step(avr_t *avr, avr_cycle_count_t when, void *param);

/* Look for a start bit in the edges */
static int uart_find_start(uart_line *u) {
    while (!u->receiving && u->edge_count) {
        uint64_t cycle = u->edges[u->first_edge].cycle;
        int before = u->line, now = uart_level_at(u, cycle);
        if (before && !now) {
            u->receiving = 1;
            u->received = u->received_bits = 0;
            u->receive_cycles = uart_bit_cycles(u);
            u->receive_start = cycle;
        }
    }
    return u->receiving;
}

static avr_cycle_count_t uart_receive_step(avr_t *avr, avr_cycle_count_t when, void *param) {
    uart_line *u = param;
    int bits = uart_data_bits(u), parity = avr->data[u->p->r_ucsrc] >> 5 & 1;
    int bit = u->received_bits;
    int high = uart_level_at(u, u->receive_start + u->receive_cycles / 2 +
                                    (uint64_t)bit * u->receive_cycles);
    if (bit && bit <= bits)
        u->received |= (uint32_t)high << (bit - 1);
    if (bit == bits + parity + 1)
        avr_raise_irq(u->p->io.irq + UART_IRQ_INPUT, u->received | (high ? 0 : UART_INPUT_FE));
    if ((!bit && high) || bit == bits + parity + 1) { /* too short for a start bit, or the end */
        u->receiving = 0;
        if (!uart_find_start(u))
            return 0;
    } else {
        u->received_bits++;
    }
    return avr->cycle + uart_next_look(u);
}

void buses_edge(kisim_avr *k, int port, uint8_t mask, int high, uint64_t cycle) {
    for (int i = 0; i < UARTS; i++) {
        uart_line *u = &k->uart[i];
        int job = RXD0 + 2 * i;
        if (!u->p || k->jobs[job].port != port || k->jobs[job].mask != mask)
            continue;
        if (!avr_regbit_get(k->avr, u->p->rxen) || u->edge_count == EDGES) {
            u->edge_count = 0;
            u->line = high;
            continue;
        }
        unsigned last = (u->first_edge + u->edge_count++) % EDGES;
        u->edges[last].cycle = cycle;
        u->edges[last].high = high;
        if (!u->receiving && uart_find_start(u))
            avr_cycle_timer_register(k->avr, uart_next_look(u), uart_receive_step, u);
    }
}

static void uart_control(avr_t *avr, avr_io_addr_t address, uint8_t value, void *param) {
    uart_line *u = param;
    int was_on = avr_regbit_get(avr, u->p->txen);
    u->control(avr, address, value, u->control_param);
    /* simavr tells of the empty data register only when that interrupt is enabled last */
    if (!was_on && avr_regbit_get(avr, u->p->txen) && avr_regbit_get(avr, u->p->udrc.enable))
        avr_raise_interrupt(avr, &u->p->udrc);
    if (!avr_regbit_get(avr, u->p->txen)) {
        avr_cycle_timer_cancel(avr, uart_send_step, u);
        u->sending = 0;
        u->count = 0;
        u->level = 1;
    }
    if (!avr_regbit_get(avr, u->p->rxen)) {
        avr_cycle_timer_cancel(avr, uart_receive_step, u);
        u->receiving = 0;
    }
    u->k->pins_changed = 1;
}

/* --- All of them */

void buses_init(kisim_avr *k) {
    avr_t *avr = k->avr;
    avr_twi_t *twi = k->twi.p = (avr_twi_t *)find(avr, "twi", 0);
    if (twi) {
        take_write(avr, twi->twen.reg, twi_control, k);
        take_write(avr, twi->r_twdr, twi_data, k);
        take_read(avr, twi->r_twdr, twi_read, k);
        take_write(avr, twi->twsr.reg, twi_status, k);
    }
    avr_spi_t *spi = k->spi.p = (avr_spi_t *)find(avr, "spi", 0);
    if (spi) {
        take_write(avr, spi->r_spdr, spi_data, k);
        take_read(avr, spi->r_spdr, spi_read, k);
        take_write(avr, spi->r_spcr, spi_control, k);
    }
    for (int i = 0; i < UARTS; i++) {
        avr_uart_t *uart = (avr_uart_t *)find(avr, "uart", i);
        if (!uart)
            break;
        uart_line *u = &k->uart[uart->name - '0'];
        u->k = k;
        u->p = uart;
        u->number = uart->name - '0';
        u->control = avr->io[AVR_DATA_TO_IO(uart->r_ucsrb)].w.c;
        u->control_param = avr->io[AVR_DATA_TO_IO(uart->r_ucsrb)].w.param;
        take_write(avr, uart->r_ucsrb, uart_control, u);
        avr_irq_register_notify(uart->io.irq + UART_IRQ_OUTPUT, uart_on_byte, u);
    }
    buses_reset(k);
}

void buses_levels(kisim_avr *k, int port, uint8_t before, uint8_t after) {
    twi_bus *t = &k->twi;
    uint8_t scl = k->jobs[SCL].mask;
    if (!t->p || !scl || k->jobs[SCL].port != port || !(before & after & scl) ||
        !((before ^ after) & k->jobs[SDA].mask) || !avr_regbit_get(k->avr, t->p->twen))
        return;
    t->busy = !(after & k->jobs[SDA].mask); /* a start, or a stop */
}

void buses_reset(kisim_avr *k) {
    twi_bus *t = &k->twi;
    spi_bus *s = &k->spi;
    *t = (twi_bus){ .p = t->p, .sda = 1, .scl = 1 };
    *s = (spi_bus){ .p = s->p };
    k->byte_ready = 0;
    if (t->p) {
        k->avr->data[t->p->twsr.reg] = NOTHING;
        k->avr->data[t->p->r_twdr] = 0xff;
    }
    for (int i = 0; i < UARTS; i++) {
        uart_line *u = &k->uart[i];
        if (u->p) /* simavr turns it on, which would take the pin before the program asks */
            avr_regbit_clear(k->avr, u->p->txen);
        u->sending = u->receiving = 0;
        u->count = u->frame_bits = u->edge_count = 0;
        u->level = 1;
        u->line = !k->jobs[RXD0 + 2 * i].mask || level(k, RXD0 + 2 * i);
    }
}

/* Make a pin an output at `high`, or an input that keeps the pull-up its port gives it */
static void put(kisim_avr *k, uint8_t *pins, int job, int output, int high) {
    int port = 2 * k->jobs[job].port;
    uint8_t mask = k->jobs[job].mask;
    pins[port] = output ? pins[port] | mask : pins[port] & ~mask;
    if (output)
        pins[port + 1] = high ? pins[port + 1] | mask : pins[port + 1] & ~mask;
}

void buses_pins(kisim_avr *k, uint8_t *pins) {
    avr_t *avr = k->avr;
    if (k->twi.p && avr_regbit_get(avr, k->twi.p->twen)) {
        put(k, pins, SDA, !k->twi.sda, 0);
        put(k, pins, SCL, !k->twi.scl, 0);
    }
    if (k->spi.p && avr_regbit_get(avr, k->spi.p->spe) && avr_regbit_get(avr, k->spi.p->mstr)) {
        /* The program must make these outputs itself */
        put(k, pins, SCK, (pins[2 * k->jobs[SCK].port] & k->jobs[SCK].mask) != 0, k->spi.clock);
        put(k, pins, MOSI, (pins[2 * k->jobs[MOSI].port] & k->jobs[MOSI].mask) != 0, k->spi.data);
        put(k, pins, MISO, 0, 0);
    }
    for (int i = 0; i < UARTS; i++) {
        uart_line *u = &k->uart[i];
        if (!u->p)
            continue;
        if (avr_regbit_get(avr, u->p->txen))
            put(k, pins, TXD0 + 2 * i, 1, u->level);
        if (avr_regbit_get(avr, u->p->rxen))
            put(k, pins, RXD0 + 2 * i, 0, 0);
    }
}
