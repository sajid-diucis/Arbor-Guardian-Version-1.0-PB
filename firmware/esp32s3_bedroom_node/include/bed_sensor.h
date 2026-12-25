#pragma once

#include <cstdint>

namespace arbor {
namespace bedroom_node {

// Bed presence is deliberately a three-state value: UNKNOWN means the force
// strip is missing, uncalibrated, or its wire is broken. A broken wire must
// never be reported as "out of bed".
enum class BedPresence : uint8_t { UNKNOWN = 0, OUT_OF_BED = 1, IN_BED = 2 };

struct BedCalibration {
    uint16_t empty_raw = 0;     // ADC reading with the bed empty (person out)
    uint16_t occupied_raw = 0;  // ADC reading with the person in bed

    bool valid() const { return occupied_raw > empty_raw + 50; }

    // The wiring has about 1 MOhm in parallel with the strip at its far end.
    // An empty bed therefore gives a small non-zero reading; a broken wire
    // drops to nearly zero. Readings under this ceiling are a sensor fault.
    uint16_t fault_max() const { return empty_raw < 80 ? 20 : empty_raw / 4; }

    // Two separate, overlapping limits: one to leave the bed, one to enter it.
    uint16_t in_bed_threshold() const {
        return empty_raw + (occupied_raw - empty_raw) * 3 / 4;
    }
    uint16_t out_of_bed_threshold() const {
        return empty_raw + (occupied_raw - empty_raw) / 4;
    }
};

class BedPresenceTracker {
  public:
    explicit BedPresenceTracker(uint32_t debounce_ms = 3000);

    void set_calibration(const BedCalibration& calibration);

    // Feed one stable raw ADC reading with a monotonic millisecond timestamp.
    BedPresence observe(uint16_t raw, uint32_t now_ms);

    BedPresence state() const { return state_; }

  private:
    BedCalibration cal_;
    BedPresence state_ = BedPresence::UNKNOWN;
    uint32_t debounce_ms_;
    uint32_t candidate_since_ms_ = 0;
    BedPresence candidate_ = BedPresence::UNKNOWN;
};

}  // namespace bedroom_node
}  // namespace arbor
