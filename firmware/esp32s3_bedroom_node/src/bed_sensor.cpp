#include "bed_sensor.h"

namespace arbor {
namespace bedroom_node {

BedPresenceTracker::BedPresenceTracker(uint32_t debounce_ms)
    : debounce_ms_(debounce_ms) {}

void BedPresenceTracker::set_calibration(const BedCalibration& calibration) {
    cal_ = calibration;
    state_ = BedPresence::UNKNOWN;
    candidate_ = BedPresence::UNKNOWN;
    candidate_since_ms_ = 0;
}

BedPresence BedPresenceTracker::observe(uint16_t raw, uint32_t now_ms) {
    if (!cal_.valid()) {
        state_ = BedPresence::UNKNOWN;
        candidate_ = BedPresence::UNKNOWN;
        return state_;
    }

    if (raw < cal_.fault_max()) {
        // A broken or disconnected wire is a sensor fault, never "out of bed".
        state_ = BedPresence::UNKNOWN;
        candidate_ = BedPresence::UNKNOWN;
        return state_;
    }

    BedPresence target = BedPresence::UNKNOWN;
    if (raw >= cal_.in_bed_threshold()) {
        target = BedPresence::IN_BED;
    } else if (raw <= cal_.out_of_bed_threshold()) {
        target = BedPresence::OUT_OF_BED;
    } else {
        // Hysteresis band: keep the last confirmed state.
        target = state_;
    }

    if (target == state_) {
        candidate_ = target;
        return state_;
    }

    if (target != candidate_) {
        candidate_ = target;
        candidate_since_ms_ = now_ms;
        return state_;
    }

    if (now_ms - candidate_since_ms_ >= debounce_ms_) {
        state_ = target;
    }
    return state_;
}

}  // namespace bedroom_node
}  // namespace arbor
