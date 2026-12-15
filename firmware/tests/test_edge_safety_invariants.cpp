#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

#include "../esp32s3_bedroom_node/include/audio_ring_buffer.h"
#include "../attended_semg_node/include/semg_dsp.h"

namespace {

int g_failures = 0;

void check(bool condition, const char* message) {
    if (condition) {
        std::printf("PASS: %s\n", message);
    } else {
        std::printf("FAIL: %s\n", message);
        ++g_failures;
    }
}

float rms(const float* samples, std::size_t count) {
    float sum = 0.0f;
    for (std::size_t i = 0; i < count; ++i) {
        sum += samples[i] * samples[i];
    }
    return std::sqrt(sum / static_cast<float>(count));
}

void test_audio_buffer() {
    using arbor::bedroom_node::AudioRingBuffer;
    AudioRingBuffer ring;
    check(ring.capacity_seconds() < 1.5f, "audio ring capacity is strictly below 1.5s");

    std::array<int16_t, AudioRingBuffer::kCapacity + 64> source{};
    for (std::size_t i = 0; i < source.size(); ++i) {
        source[i] = static_cast<int16_t>((i % 1000) - 500);
    }
    for (std::size_t i = 0; i < source.size(); ++i) {
        ring.write(&source[i], 1);
    }
    check(ring.full(), "ring buffer wraps once capacity is reached");

    ring.secure_zero();
    check(ring.size() == 0, "secure_zero clears write position and full flag");
    bool all_zero = true;
    for (std::size_t i = 0; i < ring.capacity(); ++i) {
        if (ring.data()[i] != 0) {
            all_zero = false;
            break;
        }
    }
    check(all_zero, "secure_zero zeroes every sample after inference");
}

void test_semg_notch() {
    using arbor::semg::SemgDsp;
    SemgDsp dsp(1000.0f);

    constexpr std::size_t kCount = 4000;
    std::array<float, kCount> input_mains{};
    std::array<float, kCount> output_mains{};
    for (std::size_t i = 0; i < kCount; ++i) {
        const float t = static_cast<float>(i) / 1000.0f;
        input_mains[i] = std::sin(2.0f * arbor::semg::kPi * 50.0f * t);
    }
    dsp.reset();
    dsp.process_block(input_mains.data(), output_mains.data(), kCount);
    const float mains_ratio_db = 20.0f *
        std::log10(rms(output_mains.data() + kCount / 2, kCount / 2) /
                   rms(input_mains.data() + kCount / 2, kCount / 2));
    check(mains_ratio_db < -30.0f, "50 Hz mains attenuated more than 30 dB");

    std::array<float, kCount> input_emg{};
    std::array<float, kCount> output_emg{};
    for (std::size_t i = 0; i < kCount; ++i) {
        const float t = static_cast<float>(i) / 1000.0f;
        input_emg[i] = std::sin(2.0f * arbor::semg::kPi * 100.0f * t);
    }
    dsp.reset();
    dsp.process_block(input_emg.data(), output_emg.data(), kCount);
    const float emg_ratio_db = 20.0f *
        std::log10(rms(output_emg.data() + kCount / 2, kCount / 2) /
                   rms(input_emg.data() + kCount / 2, kCount / 2));
    check(emg_ratio_db > -3.0f, "100 Hz EMG band passes the cascade");
}

void test_transmit_interlock() {
    using arbor::semg::SemgTransmitInterlock;
    using arbor::semg::SessionMode;
    SemgTransmitInterlock interlock;

    check(interlock.allow_transmit(SessionMode::ATTENDED_DAYTIME, false, true),
          "attended daytime with contact allows transmit");
    check(!interlock.allow_transmit(SessionMode::UNATTENDED_NIGHT, false, true),
          "transmit blocked during UNATTENDED_NIGHT");
    check(!interlock.allow_transmit(SessionMode::ATTENDED_DAYTIME, true, true),
          "transmit blocked when bed_present is true");
    check(!interlock.allow_transmit(SessionMode::ATTENDED_DAYTIME, false, false),
          "transmit blocked when emg contact is lost");
}

}  // namespace

int main() {
    test_audio_buffer();
    test_semg_notch();
    test_transmit_interlock();

    if (g_failures != 0) {
        std::printf("%d test(s) failed\n", g_failures);
        return 1;
    }
    std::printf("all edge safety invariant tests passed\n");
    return 0;
}
