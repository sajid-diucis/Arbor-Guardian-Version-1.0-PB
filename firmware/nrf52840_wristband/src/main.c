/*
 * Node B - nRF52840 Daytime Wristband.
 *
 * Intentional nocturnal bathroom boundary: when Node A sends CMD_BEDTIME_SLEEP
 * this device enters System OFF / sub-5 uA sleep. Night-time bathroom safety is
 * handled exclusively by the bed-exit timer T_{i,95}, acoustic events and the
 * bedside voice check on Node A. No nocturnal wearable telemetry is assumed.
 */

#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/sensor.h>
#include <zephyr/kernel.h>
#include <zephyr/settings/settings.h>
#include <zephyr/types.h>
#include <zephyr/bluetooth/bluetooth.h>
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/gatt.h>
#include <zephyr/bluetooth/uuid.h>
#include <zephyr/logging/log.h>
#include <zephyr/pm/pm.h>
#include <zephyr/pm/device.h>

LOG_MODULE_REGISTER(wristband, LOG_LEVEL_DBG);

#define SW1_NODE DT_ALIAS(sw0)
#define HAPTIC_NODE DT_ALIAS(haptic)

static const struct gpio_dt_spec sw1 = GPIO_DT_SPEC_GET(SW1_NODE, gpios);
static const struct gpio_dt_spec haptic = GPIO_DT_SPEC_GET(HAPTIC_NODE, gpios);

static bool fall_detected;
static bool sos_pressed;
static bool bedtime_sleep;

static void haptic_pulse(void) {
    gpio_pin_set_dt(&haptic, 1);
    k_msleep(80);
    gpio_pin_set_dt(&haptic, 0);
    k_msleep(120);
    gpio_pin_set_dt(&haptic, 1);
    k_msleep(80);
    gpio_pin_set_dt(&haptic, 0);
}

static void sw1_isr(const struct device *dev, struct gpio_callback *cb, uint32_t pins) {
    ARG_UNUSED(dev);
    ARG_UNUSED(cb);
    ARG_UNUSED(pins);
    if (bedtime_sleep) {
        return;
    }
    k_sleep(K_MSEC(1500));
    if (gpio_pin_get_dt(&sw1) != 0) {
        return;
    }
    sos_pressed = true;
}

void main(void) {
    int rc = gpio_is_ready_dt(&sw1);
    __ASSERT(rc != 0, "sw1 not ready");
    gpio_pin_configure_dt(&sw1, GPIO_INPUT | GPIO_PULL_UP);
    gpio_pin_interrupt_configure_dt(&sw1, GPIO_INT_EDGE_TO_ACTIVE);

    static struct gpio_callback sw1_cb;
    gpio_init_callback(&sw1_cb, sw1_isr, BIT(sw1.pin));
    gpio_add_callback(sw1.port, &sw1_cb);

    settings_subsys_init();
    bt_enable(NULL);

    while (1) {
        if (bedtime_sleep) {
            pm_state_force(0, &(struct pm_state_info){PM_STATE_SOFT_OFF, 0, 0});
        }
        if (sos_pressed) {
            sos_pressed = false;
            fall_detected = false;
        }
        k_msleep(50);
    }
}
