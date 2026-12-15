#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

namespace arbor {
namespace bedroom_node {

enum class AcousticEvent : uint8_t {
    NONE = 0,
    VOCAL_DISTRESS = 1,
    ACOUSTIC_IMPACT = 2,
    BANGLA_HELP_KWS = 3,
};

// Static SRAM window strictly below 1.5 s at 16 kHz. 1.4 s = 22,400 samples.
// No heap allocation is used anywhere in this class on purpose.
class AudioRingBuffer {
  public:
    static constexpr std::size_t kSampleRateHz = 16000;
    static constexpr std::size_t kMaxWindowSecondsNum = 14;
    static constexpr std::size_t kMaxWindowSecondsDen = 10;
    static constexpr std::size_t kCapacity =
        kSampleRateHz * kMaxWindowSecondsNum / kMaxWindowSecondsDen;

    static_assert(kCapacity * sizeof(int16_t) <= 46080,
                  "acoustic window must fit in tightly bounded SRAM and stay below 1.5s");
    static_assert(kCapacity == 22400, "verified 16 kHz x 1.4 s capacity");

    void write(const int16_t* samples, std::size_t count) {
        if (samples == nullptr || count == 0) {
            return;
        }
        for (std::size_t i = 0; i < count; ++i) {
            buf_[head_] = samples[i];
            head_ = head_ + 1;
            if (head_ >= kCapacity) {
                head_ = 0;
                full_ = true;
            }
        }
    }

    std::size_t size() const { return full_ ? kCapacity : head_; }
    bool full() const { return full_; }
    std::size_t capacity() const { return kCapacity; }
    float capacity_seconds() const {
        return static_cast<float>(kCapacity) / static_cast<float>(kSampleRateHz);
    }

    const int16_t* data() const { return buf_.data(); }

    void secure_zero() {
        std::fill(buf_.begin(), buf_.end(), static_cast<int16_t>(0));
        head_ = 0;
        full_ = false;
    }

  private:
    std::array<int16_t, kCapacity> buf_{};
    std::size_t head_ = 0;
    bool full_ = false;
};

}  // namespace bedroom_node
}  // namespace arbor
