#include "firmware/esp32_s3/csi_fusion/sensor_fusion.h"

#include <algorithm>

namespace arbor {
namespace csi_fusion {

namespace {

float Clamp01(float value) {
    return std::min(1.0f, std::max(0.0f, value));
}

float MinutesElapsed(std::uint32_t start_ms, std::uint32_t now_ms) {
    return static_cast<float>(now_ms - start_ms) / 60000.0f;
}

}  // namespace

SensorFusionEngine::SensorFusionEngine(float t_i95_minutes) : t_i95_minutes_(kT95DefaultMinutes) {
    set_t_i95_minutes(t_i95_minutes);
}

void SensorFusionEngine::set_t_i95_minutes(float value) {
    if (value < kT95MinMinutes) {
        t_i95_minutes_ = kT95MinMinutes;
    } else if (value > kT95MaxMinutes) {
        t_i95_minutes_ = kT95MaxMinutes;
    } else {
        t_i95_minutes_ = value;
    }
}

float SensorFusionEngine::t_i95_minutes() const {
    return t_i95_minutes_;
}

void SensorFusionEngine::reset() {
    bed_present_prev_ = false;
    bed_exit_start_ms_ = 0;
    bed_exit_active_ = false;
    bed_exit_p2_fired_ = false;
    bed_exit_p1_fired_ = false;
}

FusionOutput SensorFusionEngine::process(const SensorSample& sample) {
    FusionOutput output;

    const bool fall_condition = !sample.bed_present &&
                                sample.csi_energy >= kFallSpikeCsiEnergyMin &&
                                sample.flatline_stillness &&
                                sample.stillness_seconds >= STILLNESS_FALL_SEC;
    if (fall_condition) {
        output.state = FusionState::POTENTIAL_FALL;
        if (sample.p2_check_unanswered) {
            output.trigger_p1 = true;
        } else {
            output.trigger_p2_check = true;
        }
        return output;
    }

    if (sample.bed_present != bed_present_prev_) {
        if (bed_present_prev_ && !sample.bed_present) {
            bed_exit_start_ms_ = sample.timestamp_ms;
            bed_exit_active_ = true;
            bed_exit_p2_fired_ = false;
            bed_exit_p1_fired_ = false;
        } else if (!bed_present_prev_ && sample.bed_present) {
            bed_exit_p2_fired_ = false;
            bed_exit_p1_fired_ = false;
            bed_exit_start_ms_ = 0;
            bed_exit_active_ = false;
        }
        bed_present_prev_ = sample.bed_present;
    }

    if (!sample.bed_present && bed_exit_active_) {
        const float elapsed_min = MinutesElapsed(bed_exit_start_ms_, sample.timestamp_ms);
        const float p2_at_min = std::max(kP2CheckBedExitMinMinutes,
                                         kP2CheckFactor * t_i95_minutes_);
        const float p1_at_min = std::max(t_i95_minutes_ + kP1BedExitAddMinutes,
                                         kP1BedExitFloorMinutes);
        output.state = FusionState::BED_EXIT_BATHROOM;
        output.start_timer_bed_exit = true;
        if (elapsed_min >= p1_at_min && sample.p2_check_unanswered && !bed_exit_p1_fired_) {
            output.trigger_p1 = true;
            bed_exit_p1_fired_ = true;
        } else if (elapsed_min >= p2_at_min && !bed_exit_p2_fired_) {
            output.trigger_p2_check = true;
            bed_exit_p2_fired_ = true;
        }
        return output;
    }

    if (sample.bed_present) {
        const bool calm_piezo = sample.piezo_energy <= kCalmPiezoEnergyMax &&
                                sample.piezo_irregularity < kRestlessPiezoIrregularityMin;
        const bool restless = sample.piezo_irregularity >= kRestlessPiezoIrregularityMin &&
                              sample.csi_irregularity >= kRestlessCsiIrregularityMin;
        if (restless) {
            output.state = FusionState::RESTLESS_IN_BED;
            output.restlessness_index =
                Clamp01(0.5f * sample.piezo_irregularity + 0.5f * sample.csi_irregularity);
            return output;
        }
        if (calm_piezo &&
            sample.csi_dominant_frequency_hz <= kCsiLowFrequencyMaxHz &&
            sample.csi_energy <= kCalmCsiEnergyMax) {
            output.state = FusionState::CALM_SLEEP;
            return output;
        }
        output.state = FusionState::ENV_NOISE_FILTERED;
        output.csi_alarm_suppressed = true;
        return output;
    }

    const bool high_steady_noise =
        sample.csi_dominant_frequency_hz >= kCsiHighNoiseFrequencyMinHz;
    output.state = FusionState::ENV_NOISE_FILTERED;
    output.csi_alarm_suppressed = high_steady_noise;
    return output;
}

}  // namespace csi_fusion
}  // namespace arbor
