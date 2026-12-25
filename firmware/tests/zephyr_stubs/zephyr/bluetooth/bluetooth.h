#ifndef ARBOR_STUB_ZEPHYR_BLUETOOTH_BLUETOOTH_H
#define ARBOR_STUB_ZEPHYR_BLUETOOTH_BLUETOOTH_H
#include <zephyr/types.h>
typedef void (*bt_ready_cb_t)(int err);
static inline int bt_enable(bt_ready_cb_t cb) { (void)cb; return 0; }
#endif
