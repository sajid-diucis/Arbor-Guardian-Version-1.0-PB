#ifndef ARBOR_STUB_ZEPHYR_DRIVERS_GPIO_H
#define ARBOR_STUB_ZEPHYR_DRIVERS_GPIO_H
#include <zephyr/device.h>
#include <zephyr/kernel.h>
struct gpio_dt_spec {
    const struct device *port;
    uint32_t pin;
    uint32_t dt_flags;
};
struct gpio_callback;
typedef void (*gpio_callback_handler_t)(const struct device *dev,
                                        struct gpio_callback *cb, uint32_t pins);
struct gpio_callback {
    gpio_callback_handler_t handler;
    uint32_t pin_mask;
};
extern const struct device arbor_stub_gpio_port;
#define DT_ALIAS(alias) 0
#define GPIO_DT_SPEC_GET(node, prop) { &arbor_stub_gpio_port, 0u, 0u }
#define GPIO_INPUT 1
#define GPIO_PULL_UP 2
#define GPIO_INT_EDGE_BOTH 4
static inline int gpio_is_ready_dt(const struct gpio_dt_spec *spec) {
    ARG_UNUSED(spec); return 1;
}
static inline int gpio_pin_configure_dt(const struct gpio_dt_spec *spec, uint32_t flags) {
    ARG_UNUSED(spec); ARG_UNUSED(flags); return 0;
}
static inline int gpio_pin_interrupt_configure_dt(const struct gpio_dt_spec *spec,
                                                  uint32_t flags) {
    ARG_UNUSED(spec); ARG_UNUSED(flags); return 0;
}
static inline int gpio_pin_get_dt(const struct gpio_dt_spec *spec) {
    ARG_UNUSED(spec); return 0;
}
static inline int gpio_pin_set_dt(const struct gpio_dt_spec *spec, int value) {
    ARG_UNUSED(spec); ARG_UNUSED(value); return 0;
}
static inline void gpio_init_callback(struct gpio_callback *cb,
                                      gpio_callback_handler_t handler, uint32_t mask) {
    cb->handler = handler;
    cb->pin_mask = mask;
}
static inline int gpio_add_callback(const struct device *port, struct gpio_callback *cb) {
    ARG_UNUSED(port); ARG_UNUSED(cb); return 0;
}
#endif
