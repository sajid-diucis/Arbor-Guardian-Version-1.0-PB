// Host-only unit test for the pure bed-presence logic (no Arduino code).
#include <cstdint>
#include <cstdio>

#include "bed_sensor.h"

namespace {

int failures = 0;

void expect(bool condition, const char* label) {
    if (!condition) {
        std::fprintf(stderr, "FAIL: %s\n", label);
        ++failures;
    }
}

}  // namespace

int main() {
    using arbor::bedroom_node::BedCalibration;
    using arbor::bedroom_node::BedPresence;
    using arbor::bedroom_node::BedPresenceTracker;

    BedCalibration cal;
    cal.empty_raw = 300;
    cal.occupied_raw = 2500;
    expect(cal.valid(), "calibration is valid");

    BedPresenceTracker tracker(3000);
    tracker.set_calibration(cal);

    // Uncalibrated tracker must report UNKNOWN, never an absence.
    BedPresenceTracker uncalibrated(3000);
    expect(uncalibrated.observe(2500, 1000) == BedPresence::UNKNOWN,
           "uncalibrated reads as UNKNOWN");

    // A broken wire is almost zero and must be UNKNOWN, never out of bed.
    expect(tracker.observe(0, 0) == BedPresence::UNKNOWN, "broken wire is UNKNOWN");
    expect(tracker.observe(5, 1000) == BedPresence::UNKNOWN, "near-zero stays UNKNOWN");

    // Entering the bed needs the debounce window to elapse.
    tracker.observe(2500, 0);
    expect(tracker.state() == BedPresence::UNKNOWN, "in-bed needs debounce");
    tracker.observe(2500, 1000);
    tracker.observe(2500, 3000);
    expect(tracker.state() == BedPresence::IN_BED, "in-bed confirmed after 3s");

    // Leaving the bed also needs the debounce window.
    tracker.observe(300, 4000);
    tracker.observe(300, 6000);
    expect(tracker.state() == BedPresence::UNKNOWN || tracker.state() == BedPresence::IN_BED,
           "out-of-bed still debouncing");
    tracker.observe(300, 7000);
    expect(tracker.state() == BedPresence::OUT_OF_BED, "out-of-bed confirmed after 3s");

    // Hysteresis band holds the previous state.
    BedPresenceTracker hold(3000);
    hold.set_calibration(cal);
    hold.observe(2500, 0);
    hold.observe(2500, 3000);
    hold.observe(1600, 4000);  // between the two limits
    expect(hold.state() == BedPresence::IN_BED, "hysteresis band keeps IN_BED");

    if (failures != 0) {
        std::fprintf(stderr, "bed_sensor_test: %d failure(s)\n", failures);
        return 1;
    }
    std::printf("bed_sensor_test: PASS\n");
    return 0;
}
