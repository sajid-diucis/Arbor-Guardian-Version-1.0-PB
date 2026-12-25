#ifndef ARBOR_STUB_ZEPHYR_BLUETOOTH_UUID_H
#define ARBOR_STUB_ZEPHYR_BLUETOOTH_UUID_H
#include <zephyr/types.h>
struct bt_uuid { uint8_t type; };
struct bt_uuid_128 {
    struct bt_uuid uuid;
    uint8_t val[16];
};
#define BT_UUID_128_ENCODE(w32, w1, w2, w3, w48) \
    0u, 1u, 2u, 3u, 4u, 5u, 6u, 7u, 8u, 9u, 10u, 11u, 12u, 13u, 14u, 15u
#define BT_UUID_INIT_128(value) { .uuid = { .type = 4u }, .val = { value } }
#endif
