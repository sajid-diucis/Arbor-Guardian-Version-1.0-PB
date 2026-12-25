#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

#include "audio_ring_buffer.h"

namespace arbor {
namespace bedroom_node {

// INMP441 I2S microphone (SCK=GPIO15, WS=GPIO16, SD=GPIO17). No sound model is
// installed on this node: samples stay in a <1.5 s SRAM window, are purged on
// every poll, and never leave the device. No acoustic event is ever raised.
class Inmp441Mic {
  public:
    using ReadFn = bool (*)(int16_t* out, std::size_t max_samples, std::size_t* read_count);

    static constexpr const char* kNoSoundModel = "none";
    static constexpr std::size_t kChunkSamples = 512;

    Inmp441Mic(int sck_pin, int ws_pin, int sd_pin, ReadFn read_fn)
        : sck_pin_(sck_pin), ws_pin_(ws_pin), sd_pin_(sd_pin), read_fn_(read_fn) {}

    static const char* sound_model_status() { return kNoSoundModel; }

    static AcousticEvent classify(const AudioRingBuffer& ring) {
        (void)ring;
        return AcousticEvent::NONE;
    }

    std::size_t poll_and_purge() {
        std::size_t count = 0;
        if (read_fn_ != nullptr && read_fn_(chunk_.data(), chunk_.size(), &count)) {
            if (count > chunk_.size()) {
                count = chunk_.size();
            }
            ring_.write(chunk_.data(), count);
            last_event_ = classify(ring_);
        } else {
            count = 0;
        }
        purge();
        return count;
    }

    void purge() {
        ring_.secure_zero();
        std::fill(chunk_.begin(), chunk_.end(), static_cast<int16_t>(0));
    }

    const AudioRingBuffer& buffer() const { return ring_; }
    AcousticEvent last_event() const { return last_event_; }
    int sck_pin() const { return sck_pin_; }
    int ws_pin() const { return ws_pin_; }
    int sd_pin() const { return sd_pin_; }

  private:
    int sck_pin_;
    int ws_pin_;
    int sd_pin_;
    ReadFn read_fn_;
    AudioRingBuffer ring_{};
    std::array<int16_t, kChunkSamples> chunk_{};
    AcousticEvent last_event_ = AcousticEvent::NONE;
};

bool inmp441_i2s_begin(int sck_pin, int ws_pin, int sd_pin);
bool inmp441_i2s_read(int16_t* out, std::size_t max_samples, std::size_t* read_count);

}  // namespace bedroom_node
}  // namespace arbor
