/*
 * Node B - nRF52840 Daytime Wristband.
 *
 * Intentional nocturnal bathroom boundary: when Node A sends CMD_BEDTIME_SLEEP
 * this device enters System OFF / sub-5 uA sleep. Night-time bathroom safety is
 * handled exclusively by the bed-exit timer T_{i,95}, acoustic events and the
 * bedside voice check on Node A. No nocturnal wearable telemetry is assumed.
 */

#include <errno.h>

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

#include "sos_state.h"

LOG_MODULE_REGISTER(wristband, LOG_LEVEL_DBG);

#define SW1_NODE DT_ALIAS(sw0)
#define HAPTIC_NODE DT_ALIAS(haptic)

static const struct gpio_dt_spec sw1 = GPIO_DT_SPEC_GET(SW1_NODE, gpios);
static const struct gpio_dt_spec haptic = GPIO_DT_SPEC_GET(HAPTIC_NODE, gpios);

static bool bedtime_sleep;
static SosState sos;
static uint8_t sos_frame[4];
static uint32_t haptic_done_counter;

/* Arbor SOS GATT service. SOS characteristic notifies a 4-byte little-endian
 * counter; the gateway writes the same counter to the ACK characteristic to
 * stop the repeats. Repeats carry the same counter so the gateway dedupes. */
static struct bt_uuid_128 sos_svc_uuid = BT_UUID_INIT_128(
    BT_UUID_128_ENCODE(0x6172626f, 0x7273, 0x6f73, 0x0000, 0x000000000001));
static struct bt_uuid_128 sos_char_uuid = BT_UUID_INIT_128(
    BT_UUID_128_ENCODE(0x6172626f, 0x7273, 0x6f73, 0x0000, 0x000000000002));
static struct bt_uuid_128 ack_char_uuid = BT_UUID_INIT_128(
    BT_UUID_128_ENCODE(0x6172626f, 0x7273, 0x6f73, 0x0000, 0x000000000003));

static void encode_counter(uint32_t counter) {
    sos_frame[0] = (uint8_t)(counter & 0xffu);
    sos_frame[1] = (uint8_t)((counter >> 8) & 0xffu);
    sos_frame[2] = (uint8_t)((counter >> 16) & 0xffu);
    sos_frame[3] = (uint8_t)((counter >> 24) & 0xffu);
}

static ssize_t ack_write(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                         const void *buf, uint16_t len, uint16_t offset, uint8_t flags) {
    ARG_UNUSED(conn);
    ARG_UNUSED(attr);
    ARG_UNUSED(offset);
    ARG_UNUSED(flags);
    if (len != sizeof(sos_frame)) {
        return BT_GATT_ERR(BT_ATT_ERR_INVALID_ATTRIBUTE_LEN);
    }
    const uint8_t *raw = buf;
    uint32_t counter = (uint32_t)raw[0] | ((uint32_t)raw[1] << 8) |
                       ((uint32_t)raw[2] << 16) | ((uint32_t)raw[3] << 24);
    sos_on_ack(&sos, counter);
    return len;
}

BT_GATT_SERVICE_DEFINE(arbor_sos_svc,
    BT_GATT_PRIMARY_SERVICE(&sos_svc_uuid.uuid),
    BT_GATT_CHARACTERISTIC(&sos_char_uuid.uuid, BT_GATT_CHRC_NOTIFY,
                           BT_GATT_PERM_NONE, NULL, NULL, NULL),
    BT_GATT_CCC(NULL, BT_GATT_PERM_READ | BT_GATT_PERM_WRITE),
    BT_GATT_CHARACTERISTIC(&ack_char_uuid.uuid, BT_GATT_CHRC_WRITE,
                           BT_GATT_PERM_WRITE, NULL, ack_write, NULL),
);

static void haptic_pulse(void) {
    gpio_pin_set_dt(&haptic, 1);
    k_msleep(80);
    gpio_pin_set_dt(&haptic, 0);
    k_msleep(120);
    gpio_pin_set_dt(&haptic, 1);
    k_msleep(80);
    gpio_pin_set_dt(&haptic, 0);
}

/* Safety invariant: ISR records the edge only. Long-press detection and
 * sending run in the main loop, never here. */
static void sw1_isr(const struct device *dev, struct gpio_callback *cb, uint32_t pins) {
    ARG_UNUSED(dev);
    ARG_UNUSED(cb);
    ARG_UNUSED(pins);
    uint32_t now_ms = (uint32_t)k_uptime_get_32();
    if (gpio_pin_get_dt(&sw1) != 0) {
        sos_press_edge(&sos, now_ms);
    } else {
        sos_release_edge(&sos, now_ms);
    }
}

void main(void) {
    int rc = gpio_is_ready_dt(&sw1);
    __ASSERT(rc != 0, "sw1 not ready");
    gpio_pin_configure_dt(&sw1, GPIO_INPUT | GPIO_PULL_UP);
    gpio_pin_interrupt_configure_dt(&sw1, GPIO_INT_EDGE_BOTH);

    static struct gpio_callback sw1_cb;
    gpio_init_callback(&sw1_cb, sw1_isr, BIT(sw1.pin));
    gpio_add_callback(sw1.port, &sw1_cb);

    settings_subsys_init();
    bt_enable(NULL);
    sos_init(&sos);

    while (1) {
        if (bedtime_sleep) {
            pm_state_force(0, &(struct pm_state_info){PM_STATE_SOFT_OFF, 0, 0});
        }
        if (!bedtime_sleep && sos_tick(&sos, (uint32_t)k_uptime_get_32()) == SOS_ACTION_SEND) {
            encode_counter(sos.counter);
            if (haptic_done_counter != sos.counter) {
                haptic_done_counter = sos.counter;
                haptic_pulse();
            }
            int err = bt_gatt_notify(NULL, &arbor_sos_svc.attrs[2], sos_frame,
                                     sizeof(sos_frame));
            if (err != 0 && err != -ENOTCONN) {
                LOG_ERR("SOS notify failed (%d)", err);
            }
        }
        k_msleep(50);
    }
}
