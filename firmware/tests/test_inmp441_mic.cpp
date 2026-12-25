#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>

#include "../esp32s3_bedroom_node/include/inmp441_mic.h"
#include "../esp32s3_bedroom_node/include/telemetry_message.h"

namespace {

int g_failures = 0;
std::size_t g_fake_calls = 0;

void check(bool condition, const char* message) {
    if (condition) {
        std::printf("PASS: %s\n", message);
    } else {
        std::printf("FAIL: %s\n", message);
        ++g_failures;
    }
}

bool fake_read_fill(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    ++g_fake_calls;
    const std::size_t count = max_samples < 300 ? max_samples : 300;
    for (std::size_t i = 0; i < count; ++i) {
        out[i] = static_cast<int16_t>((i % 2000) - 1000);
    }
    *read_count = count;
    return true;
}

bool fake_read_full_chunk(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    for (std::size_t i = 0; i < max_samples; ++i) {
        out[i] = 30000;
    }
    *read_count = max_samples;
    return true;
}

bool fake_read_overflow(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    for (std::size_t i = 0; i < max_samples; ++i) {
        out[i] = 1234;
    }
    *read_count = max_samples + 77;
    return true;
}

bool fake_read_fail(int16_t* out, std::size_t max_samples, std::size_t* read_count) {
    (void)out;
    (void)max_samples;
    *read_count = 42;
    return false;
}

bool ring_all_zero(const arbor::bedroom_node::AudioRingBuffer& ring) {
    for (std::size_t i = 0; i < ring.capacity(); ++i) {
        if (ring.data()[i] != 0) {
            return false;
        }
    }
    return true;
}

void test_pins_and_window() {
    using arbor::bedroom_node::Inmp441Mic;
    Inmp441Mic mic(15, 16, 17, fake_read_fill);
    check(mic.sck_pin() == 15, "INMP441 SCK is GPIO15");
    check(mic.ws_pin() == 16, "INMP441 WS is GPIO16");
    check(mic.sd_pin() == 17, "INMP441 SD is GPIO17");
    check(mic.buffer().capacity_seconds() < 1.5f, "sound buffer stays strictly below 1.5 s");
}

void test_no_sound_model() {
    using arbor::bedroom_node::AcousticEvent;
    using arbor::bedroom_node::AudioRingBuffer;
    using arbor::bedroom_node::Inmp441Mic;

    check(std::strcmp(Inmp441Mic::sound_model_status(), "none") == 0,
          "sound model status reports none (no sound model)");

    AudioRingBuffer loud_ring;
    std::array<int16_t, AudioRingBuffer::kCapacity> loud{};
    for (std::size_t i = 0; i < loud.size(); ++i) {
        loud[i] = (i % 2 == 0) ? 32000 : -32000;
    }
    loud_ring.write(loud.data(), loud.size());
    check(Inmp441Mic::classify(loud_ring) == AcousticEvent::NONE,
          "classify never raises a sound event even for a loud full window");
    loud_ring.secure_zero();
}

void test_poll_and_purge() {
    using arbor::bedroom_node::AcousticEvent;
    using arbor::bedroom_node::Inmp441Mic;
    Inmp441Mic mic(15, 16, 17, fake_read_fill);

    g_fake_calls = 0;
    const std::size_t count = mic.poll_and_purge();
    check(g_fake_calls == 1, "poll reads from the I2S read hook exactly once");
    check(count == 300, "poll returns the number of samples read");
    check(mic.last_event() == AcousticEvent::NONE, "poll raises no sound event");
    check(mic.buffer().size() == 0, "ring is empty immediately after every poll");
    check(ring_all_zero(mic.buffer()), "raw PCM is zeroed in SRAM after every poll");

    for (int iteration = 0; iteration < 200; ++iteration) {
        const std::size_t got = mic.poll_and_purge();
        if (got != 300 || mic.buffer().size() != 0 || !ring_all_zero(mic.buffer())) {
            check(false, "repeated polls stay bounded and always purge");
            return;
        }
    }
    check(true, "repeated polls stay bounded and always purge");
}

void test_poll_edge_cases() {
    using arbor::bedroom_node::AcousticEvent;
    using arbor::bedroom_node::Inmp441Mic;

    Inmp441Mic full_mic(15, 16, 17, fake_read_full_chunk);
    check(full_mic.poll_and_purge() == Inmp441Mic::kChunkSamples,
          "full chunk poll is accepted");
    check(full_mic.buffer().size() == 0 && ring_all_zero(full_mic.buffer()),
          "full chunk is purged after the poll");
    check(full_mic.last_event() == AcousticEvent::NONE, "loud chunk raises no sound event");

    Inmp441Mic overflow_mic(15, 16, 17, fake_read_overflow);
    check(overflow_mic.poll_and_purge() == Inmp441Mic::kChunkSamples,
          "reported sample count is clamped to the chunk capacity");
    check(overflow_mic.buffer().size() == 0, "overflow poll still purges the ring");

    Inmp441Mic fail_mic(15, 16, 17, fake_read_fail);
    check(fail_mic.poll_and_purge() == 0, "failed I2S read yields zero samples");
    check(fail_mic.buffer().size() == 0 && ring_all_zero(fail_mic.buffer()),
          "failed read still purges the ring");

    Inmp441Mic null_mic(15, 16, 17, nullptr);
    check(null_mic.poll_and_purge() == 0, "missing read hook yields zero samples");
    check(null_mic.last_event() == AcousticEvent::NONE, "missing read hook raises no event");
}

void test_no_raw_audio_in_telemetry() {
    arbor::bedroom_node::TelemetryMessage message;
    message.device_id = "bedroom-node-01";
    message.tenant_id = "tenant-a";
    message.patient_id = "patient-a";
    message.telemetry_origin = "edge";
    message.seq_no = 7;
    message.bed_present = true;
    message.privacy_paused = false;
    const std::string body = arbor::bedroom_node::build_canonical_json(message);

    const char* kForbidden[] = {"audio", "pcm", "sample", "sound", "mic", "inmp441"};
    bool clean = true;
    for (const char* key : kForbidden) {
        if (body.find(key) != std::string::npos) {
            clean = false;
        }
    }
    check(clean, "canonical telemetry carries no raw sound or audio fields");
}

}  // namespace

int main() {
    test_pins_and_window();
    test_no_sound_model();
    test_poll_and_purge();
    test_poll_edge_cases();
    test_no_raw_audio_in_telemetry();

    if (g_failures != 0) {
        std::printf("%d test(s) failed\n", g_failures);
        return 1;
    }
    std::printf("all INMP441 mic tests passed\n");
    return 0;
}
