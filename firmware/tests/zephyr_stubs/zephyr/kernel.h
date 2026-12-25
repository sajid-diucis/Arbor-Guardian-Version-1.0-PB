#ifndef ARBOR_STUB_ZEPHYR_KERNEL_H
#define ARBOR_STUB_ZEPHYR_KERNEL_H
#include <zephyr/types.h>
#define ARG_UNUSED(x) ((void)(x))
#define __ASSERT(cond, ...) ((void)(cond))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define BIT(n) (1UL << (n))
static inline int32_t k_msleep(int32_t ms) { ARG_UNUSED(ms); return 0; }
static inline uint32_t k_uptime_get_32(void) { return 0u; }
#endif
