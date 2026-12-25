#ifndef ARBOR_STUB_ZEPHYR_PM_PM_H
#define ARBOR_STUB_ZEPHYR_PM_PM_H
#include <zephyr/kernel.h>
enum pm_state { PM_STATE_SOFT_OFF = 3 };
struct pm_state_info {
    enum pm_state state;
    uint8_t substate_id;
    uint32_t residency_us;
};
static inline void pm_state_force(uint8_t cpu, const struct pm_state_info *info) {
    ARG_UNUSED(cpu); ARG_UNUSED(info);
}
#endif
