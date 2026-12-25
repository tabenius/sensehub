/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <assert.h>
#include "../qemu/sensehub_gpio_core.h"

int main(void)
{
    ShGpio s = {0};
    assert(sh_gpio_read(&s, 0x3c) == 0);
    sh_gpio_input(&s, 18, 1);
    sh_gpio_input(&s, 39, 1);
    assert(sh_gpio_read(&s, 0x3c) == (1u << 18));
    assert(sh_gpio_read(&s, 0x40) == (1u << 7));
    /* Latch, output-enable and W1TS/W1TC semantics. */
    sh_gpio_write(&s, 0x08, 1u << 18);
    assert(sh_gpio_read(&s, 0x04) == (1u << 18));
    sh_gpio_write(&s, 0x24, 1u << 18);
    sh_gpio_input(&s, 18, 0);
    assert(sh_gpio_read(&s, 0x3c) == (1u << 18));
    sh_gpio_write(&s, 0x0c, 1u << 18);
    assert(sh_gpio_read(&s, 0x3c) == 0);
    sh_gpio_input(&s, 18, 1);
    sh_gpio_write(&s, 0x28, 1u << 18);
    assert(sh_gpio_read(&s, 0x3c) == (1u << 18));
    /* Direct writes preserve the other bank. */
    sh_gpio_write(&s, 0x04, 1);
    sh_gpio_write(&s, 0x10, 2);
    sh_gpio_write(&s, 0x20, 1);
    sh_gpio_write(&s, 0x2c, 2);
    assert(sh_gpio_read(&s, 0x04) == 1);
    assert(sh_gpio_read(&s, 0x10) == 2);
    assert((sh_gpio_read(&s, 0x40) & 2) == 2);
    sh_gpio_write(&s, 0x14, 1);
    sh_gpio_write(&s, 0x30, 1);
    assert(sh_gpio_read(&s, 0x10) == 3);
    assert(sh_gpio_read(&s, 0x2c) == 3);
    sh_gpio_write(&s, 0x18, 2);
    sh_gpio_write(&s, 0x34, 2);
    assert(sh_gpio_read(&s, 0x10) == 1);
    assert(sh_gpio_read(&s, 0x2c) == 1);
    /* Input-only pins, holes and out-of-range pins cannot be outputs. */
    sh_gpio_write(&s, 0x04, UINT32_MAX);
    sh_gpio_write(&s, 0x10, UINT32_MAX);
    sh_gpio_write(&s, 0x20, UINT32_MAX);
    sh_gpio_write(&s, 0x2c, UINT32_MAX);
    assert(s.enable == SH_GPIO_OUTPUT);
    assert(s.output == SH_GPIO_OUTPUT);
    assert(!(s.enable & (UINT64_C(1) << 34)));
    sh_gpio_input(&s, 20, 1);
    sh_gpio_input(&s, 64, 1);
    assert(!(s.input & (UINT64_C(1) << 20)));
    sh_gpio_write(&s, 0x3c, 0);
    sh_gpio_write(&s, 0x05, 0);
    assert(s.output == SH_GPIO_OUTPUT);
    assert(sh_gpio_read(&s, 0x08) == 0);
    assert(sh_gpio_read(&s, 0x100) == 0);
    return 0;
}
