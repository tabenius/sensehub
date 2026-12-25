/* SPDX-License-Identifier: GPL-2.0-or-later
 * SenseHub replacement for Espressif QEMU's strap-only GPIO model.
 * Based on Espressif's device skeleton (Copyright 2019 Espressif Systems).
 */
#include "qemu/osdep.h"
#include "qemu/error-report.h"
#include "qapi/error.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/gpio/esp32_gpio.h"

static void esp32_gpio_publish(Esp32GpioState *s)
{
    for (unsigned pin = 0; pin < 40; ++pin) {
        uint64_t bit = UINT64_C(1) << pin;
        qemu_set_irq(s->pins[pin], !!(s->digital.output & s->digital.enable & bit));
        qemu_set_irq(s->pins[40 + pin], !!(s->digital.enable & bit));
    }
}

static void esp32_gpio_input(void *opaque, int pin, int level)
{
    Esp32GpioState *s = opaque;
    sh_gpio_input(&s->digital, pin, level);
}

static uint64_t esp32_gpio_read(void *opaque, hwaddr addr, unsigned size)
{
    Esp32GpioState *s = opaque;
    return addr == A_GPIO_STRAP ? s->strap_mode : sh_gpio_read(&s->digital, addr);
}

static void esp32_gpio_write(void *opaque, hwaddr addr, uint64_t value, unsigned size)
{
    Esp32GpioState *s = opaque;
    sh_gpio_write(&s->digital, addr, value);
    esp32_gpio_publish(s);
}

static const MemoryRegionOps gpio_ops = {
    .read = esp32_gpio_read,
    .write = esp32_gpio_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4, .unaligned = false },
};

static void esp32_gpio_reset_hold(Object *obj, ResetType type)
{
    Esp32GpioState *s = ESP32_GPIO(obj);
    memset(&s->digital, 0, sizeof(s->digital));
    esp32_gpio_publish(s);
}

static void esp32_gpio_init(Object *obj)
{
    Esp32GpioState *s = ESP32_GPIO(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);
    object_property_set_int(obj, "strap_mode", ESP32_STRAP_MODE_FLASH_BOOT, &error_fatal);
    memory_region_init_io(&s->iomem, obj, &gpio_ops, s, TYPE_ESP32_GPIO, 0x1000);
    sysbus_init_mmio(sbd, &s->iomem);
    sysbus_init_irq(sbd, &s->irq);
    qdev_init_gpio_in(DEVICE(obj), esp32_gpio_input, 40);
    /* 0..39: output level; 40..79: output enable. Disabled is not LOW. */
    qdev_init_gpio_out(DEVICE(obj), s->pins, 80);
}

static Property esp32_gpio_properties[] = {
    DEFINE_PROP_UINT32("strap_mode", Esp32GpioState, strap_mode, 0),
    DEFINE_PROP_END_OF_LIST(),
};

static void esp32_gpio_class_init(ObjectClass *klass, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(klass);
    ResettableClass *rc = RESETTABLE_CLASS(klass);
    rc->phases.hold = esp32_gpio_reset_hold;
    device_class_set_props(dc, esp32_gpio_properties);
}

static const TypeInfo esp32_gpio_info = {
    .name = TYPE_ESP32_GPIO,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(Esp32GpioState),
    .instance_init = esp32_gpio_init,
    .class_init = esp32_gpio_class_init,
    .class_size = sizeof(Esp32GpioClass),
};

static void esp32_gpio_register_types(void)
{
    type_register_static(&esp32_gpio_info);
}
type_init(esp32_gpio_register_types)
