/* SPDX-License-Identifier: GPL-2.0-or-later
 * Minimal classic ESP32 digital GPIO model. No GPIO matrix or analog model.
 */
#ifndef SENSEHUB_GPIO_CORE_H
#define SENSEHUB_GPIO_CORE_H
#include <stdint.h>

#define SH_GPIO_VALID UINT64_C(0xff0eefffff)
#define SH_GPIO_OUTPUT (SH_GPIO_VALID & UINT64_C(0x03ffffffff))

typedef struct ShGpio {
    uint64_t input;
    uint64_t output;
    uint64_t enable;
} ShGpio;

static inline uint64_t sh_gpio_levels(const ShGpio *s)
{
    return ((s->input & ~s->enable) | (s->output & s->enable)) & SH_GPIO_VALID;
}

static inline uint32_t sh_gpio_read(const ShGpio *s, unsigned addr)
{
    switch (addr) {
    case 0x04: return (uint32_t)s->output;
    case 0x10: return (uint32_t)(s->output >> 32);
    case 0x20: return (uint32_t)s->enable;
    case 0x2c: return (uint32_t)(s->enable >> 32);
    case 0x3c: return (uint32_t)sh_gpio_levels(s);
    case 0x40: return (uint32_t)(sh_gpio_levels(s) >> 32);
    default: return 0;
    }
}

static inline void sh_gpio_write(ShGpio *s, unsigned addr, uint32_t value)
{
    uint64_t *reg;
    unsigned base, shift;
    if (addr >= 0x04 && addr <= 0x18) {
        reg = &s->output;
        shift = addr >= 0x10 ? 32 : 0;
        base = shift ? 0x10 : 0x04;
    } else if (addr >= 0x20 && addr <= 0x34) {
        reg = &s->enable;
        shift = addr >= 0x2c ? 32 : 0;
        base = shift ? 0x2c : 0x20;
    } else {
        return;
    }
    switch (addr - base) {
    case 0: *reg = (*reg & ~(UINT64_C(0xffffffff) << shift)) |
                   ((uint64_t)value << shift); break;
    case 4: *reg |= (uint64_t)value << shift; break;
    case 8: *reg &= ~((uint64_t)value << shift); break;
    default: return;
    }
    *reg &= SH_GPIO_OUTPUT;
}

static inline void sh_gpio_input(ShGpio *s, unsigned pin, int level)
{
    if (pin < 40 && (SH_GPIO_VALID & (UINT64_C(1) << pin))) {
        uint64_t bit = UINT64_C(1) << pin;
        s->input = level ? s->input | bit : s->input & ~bit;
    }
}
#endif
