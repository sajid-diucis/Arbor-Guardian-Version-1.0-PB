#pragma once

#include <cstdint>

#include "firmware/esp32_s3/csi_fusion/csi_config.h"

namespace arbor {
namespace csi_fusion {

enum class FusionState : std::uint8_t {
    UNCALIBRATED = 0,
    CALM_SLEEP = 1,
    ENV_NOISE_FILTERED = 2,
    BED_EXIT_BATHROOM = 3,
    POTENTIAL_FALL = 4,
    RESTLESS_IN_BED = 5,
};

struct SensorSample {
    bool bed_present = false;
    float piezo_energy = 0.0f;         // normalized 0..1, steady low when calm
    float piezo_irregularity = 0.0f;   // normalized 0..1 variance measure
    float csi_energy = 0.0f;           // normalized 0..1 subcarrier energy
    float csi_irregularity = 0.0f;     // normalized 0..1 variance measure
    float csi_dominant_frequency_hz = 0.0f;
    float stillness_seconds = 0.0f;
    bool flatline_stillness = false;
    std::uint32_t timestamp_ms = 0;
    bool p2_check_unanswered = false;
};

struct FusionOutput {
    FusionState state = FusionState::UNCALIBRATED;
    bool csi_alarm_suppressed = false;
    bool start_timer_bed_exit = false;
    bool trigger_p2_check = false;
    bool trigger_p1 = false;
    float restlessness_index = 0.0f;
};

class SensorFusionEngine {
  public:
    explicit SensorFusionEngine(float t_i95_minutes = kT95DefaultMinutes);

    void set_t_i95_minutes(float value);
    float t_i95_minutes() const;
    void reset();

    FusionOutput process(const SensorSample& sample);

  private:
    float t_i95_minutes_;
    bool bed_present_prev_ = false;
    std::uint32_t bed_exit_start_ms_ = 0;
    bool bed_exit_active_ = false;
    bool bed_exit_p2_fired_ = false;
    bool bed_exit_p1_fired_ = false;
};

}  // namespace csi_fusion
}  // namespace arbor
