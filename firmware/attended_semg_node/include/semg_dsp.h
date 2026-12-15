#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>

namespace arbor {
namespace semg {

constexpr float kPi = 3.14159265358979323846f;

enum class SessionMode : uint8_t {
    ATTENDED_DAYTIME = 0,
    UNATTENDED_DAYTIME = 1,
    UNATTENDED_NIGHT = 2,
};

struct BiquadCoeffs {
    float b0 = 0.0f;
    float b1 = 0.0f;
    float b2 = 0.0f;
    float a1 = 0.0f;
    float a2 = 0.0f;
};

inline BiquadCoeffs designLowPass(float fc, float fs, float q) {
    const float omega = 2.0f * kPi * fc / fs;
    const float cs = std::cos(omega);
    const float alpha = std::sin(omega) / (2.0f * q);
    const float b0 = (1.0f - cs) / 2.0f;
    const float b1 = 1.0f - cs;
    const float a0 = 1.0f + alpha;
    return BiquadCoeffs{
        b0 / a0,
        b1 / a0,
        b0 / a0,
        (-2.0f * cs) / a0,
        (1.0f - alpha) / a0,
    };
}

inline BiquadCoeffs designHighPass(float fc, float fs, float q) {
    const float omega = 2.0f * kPi * fc / fs;
    const float cs = std::cos(omega);
    const float alpha = std::sin(omega) / (2.0f * q);
    const float b0 = (1.0f + cs) / 2.0f;
    const float b1 = -(1.0f + cs);
    const float a0 = 1.0f + alpha;
    return BiquadCoeffs{
        b0 / a0,
        b1 / a0,
        b0 / a0,
        (-2.0f * cs) / a0,
        (1.0f - alpha) / a0,
    };
}

inline BiquadCoeffs designNotch(float f0, float fs, float q) {
    const float omega = 2.0f * kPi * f0 / fs;
    const float cs = std::cos(omega);
    const float alpha = std::sin(omega) / (2.0f * q);
    const float a0 = 1.0f + alpha;
    return BiquadCoeffs{
        1.0f / a0,
        (-2.0f * cs) / a0,
        1.0f / a0,
        (-2.0f * cs) / a0,
        (1.0f - alpha) / a0,
    };
}

class Biquad {
  public:
    Biquad() = default;

    explicit Biquad(BiquadCoeffs coeffs) { configure(coeffs); }

    void configure(BiquadCoeffs coeffs) {
        coeffs_ = coeffs;
        reset();
    }

    void reset() {
        x1_ = 0.0f;
        x2_ = 0.0f;
        y1_ = 0.0f;
        y2_ = 0.0f;
    }

    float process(float x) {
        const float y = coeffs_.b0 * x + coeffs_.b1 * x1_ + coeffs_.b2 * x2_ -
                        coeffs_.a1 * y1_ - coeffs_.a2 * y2_;
        x2_ = x1_;
        x1_ = x;
        y2_ = y1_;
        y1_ = y;
        return y;
    }

  private:
    BiquadCoeffs coeffs_{};
    float x1_ = 0.0f;
    float x2_ = 0.0f;
    float y1_ = 0.0f;
    float y2_ = 0.0f;
};

// 4th-order Butterworth bandpass is realized as a cascade of a 2nd-order
// high-pass at 20 Hz and a 2nd-order low-pass at 450 Hz. A 50 Hz notch then
// removes Bangladesh AC mains interference.
class SemgDsp {
  public:
    explicit SemgDsp(float sample_rate_hz = 1000.0f)
        : hp_(designHighPass(20.0f, sample_rate_hz, 0.70710678f)),
          lp_(designLowPass(450.0f, sample_rate_hz, 0.70710678f)),
          notch_(designNotch(50.0f, sample_rate_hz, 30.0f)),
          sample_rate_hz_(sample_rate_hz) {}

    void reset() {
        hp_.reset();
        lp_.reset();
        notch_.reset();
    }

    float process(float sample) {
        return notch_.process(lp_.process(hp_.process(sample)));
    }

    void process_block(const float* input, float* output, std::size_t count) {
        if (input == nullptr || output == nullptr) {
            return;
        }
        for (std::size_t i = 0; i < count; ++i) {
            output[i] = process(input[i]);
        }
    }

    float sample_rate_hz() const { return sample_rate_hz_; }

  private:
    Biquad hp_;
    Biquad lp_;
    Biquad notch_;
    float sample_rate_hz_;
};

struct SemgEnvelope {
    float emg_rms_uv = 0.0f;
    float mav_uv = 0.0f;
    float zcr = 0.0f;
};

inline SemgEnvelope compute_envelope(const float* samples, std::size_t count) {
    SemgEnvelope envelope;
    if (samples == nullptr || count == 0) {
        return envelope;
    }
    float sum_squares = 0.0f;
    float sum_abs = 0.0f;
    std::size_t zero_crossings = 0;
    float previous = samples[0];
    for (std::size_t i = 0; i < count; ++i) {
        const float value = samples[i];
        sum_squares += value * value;
        sum_abs += value < 0.0f ? -value : value;
        if ((previous < 0.0f && value >= 0.0f) || (previous >= 0.0f && value < 0.0f)) {
            ++zero_crossings;
        }
        previous = value;
    }
    const float n = static_cast<float>(count);
    envelope.emg_rms_uv = std::sqrt(sum_squares / n);
    envelope.mav_uv = sum_abs / n;
    envelope.zcr = static_cast<float>(zero_crossings) / n;
    return envelope;
}

inline bool emg_contact_ok(const float* samples, std::size_t count) {
    if (samples == nullptr || count == 0) {
        return false;
    }
    float sum_abs = 0.0f;
    for (std::size_t i = 0; i < count; ++i) {
        const float value = samples[i];
        sum_abs += value < 0.0f ? -value : value;
    }
    const float mean_abs = sum_abs / static_cast<float>(count);
    return mean_abs > 1.0e-9f;
}

class SemgTransmitInterlock {
  public:
    bool allow_transmit(SessionMode session_mode, bool bed_present, bool emg_contact_ok_flag) const {
        return session_mode == SessionMode::ATTENDED_DAYTIME &&
               !bed_present &&
               emg_contact_ok_flag;
    }
};

}  // namespace semg
}  // namespace arbor
