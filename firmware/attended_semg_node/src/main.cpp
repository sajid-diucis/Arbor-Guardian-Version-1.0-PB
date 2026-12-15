#include <Arduino.h>

#include "semg_dsp.h"

namespace {

constexpr uint32_t kSamplePeriodUs = 1000;
constexpr size_t kEnvelopeWindow = 500;
constexpr float kAdcFullScaleUv = 2420000.0f;
constexpr uint32_t kAdcFullScaleCode = 8388607;

arbor::semg::SemgDsp g_dsp(1000.0f);
arbor::semg::SemgTransmitInterlock g_interlock;
float g_window[kEnvelopeWindow] = {0.0f};

bool g_bed_present = false;
arbor::semg::SessionMode g_session_mode = arbor::semg::SessionMode::ATTENDED_DAYTIME;

float adc_code_to_uv(int32_t code) {
    return (static_cast<float>(code) / static_cast<float>(kAdcFullScaleCode)) * kAdcFullScaleUv;
}

}  // namespace

void setup() {
    Serial.begin(115200);
    g_dsp.reset();
    pinMode(LED_BUILTIN, OUTPUT);
}

void loop() {
    static size_t sample_index = 0;
    const int32_t adc_code = 0;
    const float sample_uv = adc_code_to_uv(adc_code);
    const float filtered = g_dsp.process(sample_uv);
    g_window[sample_index % kEnvelopeWindow] = filtered;
    ++sample_index;

    if (sample_index >= kEnvelopeWindow) {
        const arbor::semg::SemgEnvelope envelope =
            arbor::semg::compute_envelope(g_window, kEnvelopeWindow);
        const bool contact_ok = arbor::semg::emg_contact_ok(g_window, kEnvelopeWindow);
        const bool allowed = g_interlock.allow_transmit(
            g_session_mode, g_bed_present, contact_ok);
        digitalWrite(LED_BUILTIN, allowed ? HIGH : LOW);
        (void)envelope;
    }

    delayMicroseconds(kSamplePeriodUs);
}
