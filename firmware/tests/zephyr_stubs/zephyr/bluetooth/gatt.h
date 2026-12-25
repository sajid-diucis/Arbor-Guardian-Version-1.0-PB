#ifndef ARBOR_STUB_ZEPHYR_BLUETOOTH_GATT_H
#define ARBOR_STUB_ZEPHYR_BLUETOOTH_GATT_H
#include <zephyr/bluetooth/conn.h>
#include <zephyr/bluetooth/uuid.h>
struct bt_gatt_attr {
    const struct bt_uuid *uuid;
    ssize_t (*read)(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                    void *buf, uint16_t len, uint16_t offset);
    ssize_t (*write)(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                     const void *buf, uint16_t len, uint16_t offset, uint8_t flags);
    void *user_data;
    uint16_t handle;
    uint8_t perm;
};
struct bt_gatt_service {
    const struct bt_gatt_attr *attrs;
    size_t attr_count;
};
#define BT_GATT_CHRC_NOTIFY 0x10
#define BT_GATT_CHRC_WRITE 0x08
#define BT_GATT_PERM_NONE 0x00
#define BT_GATT_PERM_READ 0x01
#define BT_GATT_PERM_WRITE 0x02
#define BT_ATT_ERR_INVALID_ATTRIBUTE_LEN 0x0d
#define BT_GATT_ERR(err) (-(err))
#define BT_GATT_PRIMARY_SERVICE(_svc) { .uuid = (_svc) }
#define BT_GATT_CHARACTERISTIC(_uuid, _props, _perm, _read, _write, _user) \
    { .uuid = (_uuid), .perm = (_perm) }, \
    { .uuid = (_uuid), .read = (_read), .write = (_write), .user_data = (_user), .perm = (_perm) }
#define BT_GATT_CCC(_changed, _perm) { .uuid = 0, .perm = (_perm) }
#define BT_GATT_SERVICE_DEFINE(_name, ...) \
    static const struct bt_gatt_attr _name##_attrs[] = { __VA_ARGS__ }; \
    static const struct bt_gatt_service _name = { \
        .attrs = _name##_attrs, \
        .attr_count = ARRAY_SIZE(_name##_attrs), \
    }
static inline int bt_gatt_notify(struct bt_conn *conn, const struct bt_gatt_attr *attr,
                                 const void *data, uint16_t len) {
    (void)conn; (void)attr; (void)data; (void)len;
    return 0;
}
#endif
