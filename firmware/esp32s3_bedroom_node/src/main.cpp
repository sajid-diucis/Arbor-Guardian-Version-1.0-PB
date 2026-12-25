#include <Arduino.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <DHT.h>

#include <algorithm>
#include <cstddef>
#include <cmath>
#include <string>
#include <vector>

#include "bed_sensor.h"
#include "config.h"
#include "device_crypto.h"
#include "inmp441_mic.h"
#include "pending_queue.h"
#include "pin_config.h"
#include "secrets.h"
#include "telemetry_message.h"

namespace {

using arbor::bedroom_node::BedCalibration;
using arbor::bedroom_node::BedPresence;
using arbor::bedroom_node::BedPresenceTracker;
using arbor::bedroom_node::EdgeIdentity;
using arbor::bedroom_node::Inmp441Mic;
using arbor::bedroom_node::PendingQueue;
using arbor::bedroom_node::TelemetryMessage;

DHT g_dht(arbor::bedroom_node::PIN_DHT22, DHT22);
BedPresenceTracker g_bed(arbor::bedroom_node::kBedDebounceMs);
EdgeIdentity g_identity;
Preferences g_edge_prefs;
Preferences g_seq_prefs;
Preferences g_cal_prefs;

uint64_t g_seq = 1;
uint64_t g_seq_watermark = 1;
uint32_t g_last_telem_ms = 0;
bool g_privacy_paused = false;
PendingQueue g_pending(arbor::bedroom_node::kPendingQueueCapacity);
Inmp441Mic g_mic(arbor::bedroom_node::PIN_INMP441_SCK, arbor::bedroom_node::PIN_INMP441_WS,
                 arbor::bedroom_node::PIN_INMP441_SD, arbor::bedroom_node::inmp441_i2s_read);

bool read_privacy_toggle() {
    return digitalRead(arbor::bedroom_node::PIN_PRIVACY_SW) == LOW;
}

void set_status_led(bool privacy_paused) {
    digitalWrite(arbor::bedroom_node::PIN_STATUS_LED, privacy_paused ? HIGH : LOW);
}

uint64_t next_seq_no() {
    const uint64_t value = g_seq;
    g_seq += 1;
    if (g_seq + 16 >= g_seq_watermark) {
        g_seq_watermark = g_seq + arbor::bedroom_node::kSeqBlockSize;
        g_seq_prefs.putULong64("next", g_seq_watermark);
    }
    return value;
}

String gateway_url() {
    return String("http://") + arbor::bedroom_node::secrets::kGatewayAddr + String(":") +
           String(arbor::bedroom_node::secrets::kGatewayPort) + String("/api/v1/ingest");
}

bool http_post_canonical(const std::string& body, const std::string& signature_b64) {
    WiFiClient client;
    HTTPClient http;
    client.setTimeout(5000);
    if (!http.begin(client, gateway_url())) {
        return false;
    }
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-Payload-Signature", String(signature_b64.c_str()));
    const int status = http.POST(reinterpret_cast<uint8_t*>(const_cast<char*>(body.data())), body.size());
    http.end();
    return status == 202;
}

bool sign_text(const std::string& text, std::string& signature_b64) {
    return arbor::bedroom_node::edge_sign_canonical(g_identity, text.data(), text.size(),
                                                    signature_b64);
}

void flush_pending() {
    if (!g_identity.ready || WiFi.status() != WL_CONNECTED) {
        return;
    }
    // Oldest first: replay bed-state transitions in the order they happened so a
    // stale "in bed" cannot overtake a later "out of bed" and restart a timer.
    while (!g_pending.empty()) {
        const std::string body = g_pending.front().body;
        std::string signature_b64;
        if (!sign_text(body, signature_b64)) {
            return;
        }
        if (!http_post_canonical(body, signature_b64)) {
            return;
        }
        g_pending.pop_front();
    }
}

float read_restlessness_idx() {
    const int raw = analogRead(arbor::bedroom_node::PIN_PIEZO_ADC);
    return std::min(1.0f, std::max(0.0f, static_cast<float>(raw) / 4095.0f));
}

std::optional<float> dht_temperature() {
    const float value = g_dht.readTemperature();
    return std::isnan(value) ? std::nullopt : std::optional<float>(value);
}

std::optional<float> dht_humidity() {
    const float value = g_dht.readHumidity();
    return std::isnan(value) ? std::nullopt : std::optional<float>(value);
}

std::optional<bool> bed_present_value() {
    switch (g_bed.state()) {
        case BedPresence::IN_BED:
            return std::optional<bool>(true);
        case BedPresence::OUT_OF_BED:
            return std::optional<bool>(false);
        case BedPresence::UNKNOWN:
        default:
            return std::nullopt;
    }
}

std::string build_message() {
    TelemetryMessage message;
    message.device_id = arbor::bedroom_node::kDeviceId;
    message.tenant_id = arbor::bedroom_node::kTenantId;
    message.patient_id = arbor::bedroom_node::kPatientId;
    message.telemetry_origin = arbor::bedroom_node::kTelemetryOrigin;
    message.seq_no = next_seq_no();
    message.bed_present = bed_present_value();
    message.restlessness_idx = std::optional<float>(read_restlessness_idx());
    message.temp_c = dht_temperature();
    message.humidity_pct = dht_humidity();
    message.privacy_paused = false;
    return arbor::bedroom_node::build_canonical_json(message);
}

void send_or_queue(const std::string& body, bool acute) {
    // Never let a live message overtake queued ones: drain the queue first so the
    // gateway always sees messages in seq_no order.
    if (g_pending.empty() && g_identity.ready && WiFi.status() == WL_CONNECTED) {
        std::string signature_b64;
        if (sign_text(body, signature_b64) && http_post_canonical(body, signature_b64)) {
            return;
        }
    }
    g_pending.push(body, acute);
}

void ensure_wifi() {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }
    static uint32_t last_attempt_ms = 0;
    const uint32_t now = millis();
    if (now - last_attempt_ms >= 10000) {
        last_attempt_ms = now;
        WiFi.disconnect();
        WiFi.begin(arbor::bedroom_node::secrets::kWifiSsid,
                   arbor::bedroom_node::secrets::kWifiPass);
    }
}

bool await_serial_ok() {
    while (true) {
        if (!Serial.available()) {
            delay(20);
            continue;
        }
        const String line = Serial.readStringUntil('\n');
        if (line == "ok" || line == "OK") {
            return true;
        }
        if (line == "cancel") {
            return false;
        }
    }
}

uint16_t stable_adc(int pin) {
    std::vector<uint16_t> samples;
    samples.reserve(arbor::bedroom_node::kCalibrationSamples);
    for (uint32_t index = 0; index < arbor::bedroom_node::kCalibrationSamples; ++index) {
        samples.push_back(static_cast<uint16_t>(analogRead(pin)));
        delay(20);
    }
    std::sort(samples.begin(), samples.end());
    return samples[samples.size() / 2];
}

void calibrate_bed() {
    Serial.println("Calibration: clear the bed, then send 'ok'. Send 'cancel' to abort.");
    if (!await_serial_ok()) {
        Serial.println("Calibration cancelled.");
        return;
    }
    const uint16_t empty = stable_adc(arbor::bedroom_node::PIN_FSR406_ADC);
    Serial.printf("Empty reading: %u. Now lie in bed normally, then send 'ok'.\n", empty);
    if (!await_serial_ok()) {
        Serial.println("Calibration cancelled.");
        return;
    }
    const uint16_t occupied = stable_adc(arbor::bedroom_node::PIN_FSR406_ADC);

    BedCalibration calibration;
    calibration.empty_raw = empty;
    calibration.occupied_raw = occupied;
    if (!calibration.valid()) {
        Serial.println("Calibration rejected: occupied reading must exceed empty by more than 50.");
        return;
    }
    g_cal_prefs.putUShort("empty", empty);
    g_cal_prefs.putUShort("occupied", occupied);
    g_bed.set_calibration(calibration);
    Serial.printf("Calibrated empty=%u occupied=%u in_threshold=%u out_threshold=%u fault_max=%u\n",
                  empty, occupied, calibration.in_bed_threshold(),
                  calibration.out_of_bed_threshold(), calibration.fault_max());
}

void poll_serial() {
    static String line;
    while (Serial.available()) {
        const char ch = static_cast<char>(Serial.read());
        if (ch == '\n' || ch == '\r') {
            if (line.length() > 0) {
                if (line == "calibrate") {
                    calibrate_bed();
                } else if (line == "status") {
                    Serial.printf("privacy=%s bed=%d seq=%llu pending=%u sound_model=%s\n",
                                  g_privacy_paused ? "on" : "off",
                                  static_cast<int>(g_bed.state()),
                                  static_cast<unsigned long long>(g_seq - 1),
                                  static_cast<unsigned int>(g_pending.size()),
                                  Inmp441Mic::sound_model_status());
                }
                line = "";
            }
        } else if (line.length() < 64) {
            line += ch;
        }
    }
}

}  // namespace

void setup() {
    Serial.begin(115200);

    pinMode(arbor::bedroom_node::PIN_FSR406_ADC, INPUT);
    pinMode(arbor::bedroom_node::PIN_PIEZO_ADC, INPUT);
    pinMode(arbor::bedroom_node::PIN_PRIVACY_SW, INPUT_PULLUP);
    pinMode(arbor::bedroom_node::PIN_STATUS_LED, OUTPUT);
    digitalWrite(arbor::bedroom_node::PIN_STATUS_LED, LOW);
    g_dht.begin();

    if (arbor::bedroom_node::inmp441_i2s_begin(g_mic.sck_pin(), g_mic.ws_pin(), g_mic.sd_pin())) {
        Serial.println("INMP441: I2S ready (SCK=15 WS=16 SD=17)");
    } else {
        Serial.println("INMP441: I2S init failed");
    }
    Serial.printf("SOUND_MODEL: %s (no sound model)\n", Inmp441Mic::sound_model_status());
    Serial.println("NO_SOUND_MODEL: no sound events will be raised; raw audio never leaves the device");

    g_cal_prefs.begin("cal", false);
    BedCalibration calibration;
    calibration.empty_raw = g_cal_prefs.getUShort("empty", 0);
    calibration.occupied_raw = g_cal_prefs.getUShort("occupied", 0);
    if (calibration.valid()) {
        g_bed.set_calibration(calibration);
    }

    g_identity.init();
    unsigned char raw_private[32] = {0};
    g_edge_prefs.begin("edge", false);
    const size_t stored_len = g_edge_prefs.getBytes("key", raw_private, sizeof(raw_private));
    if (stored_len != sizeof(raw_private)) {
        if (!arbor::bedroom_node::edge_identity_generate(raw_private)) {
            Serial.println("EDGE KEY: GENERATE FAILED");
        } else {
            g_edge_prefs.putBytes("key", raw_private, sizeof(raw_private));
        }
    }
    if (!arbor::bedroom_node::edge_identity_ensure(g_identity, raw_private,
                                                   sizeof(raw_private))) {
        Serial.println("EDGE KEY: FAILED");
    } else {
        unsigned char public_pem[256] = {0};
        if (arbor::bedroom_node::edge_identity_public_pem(g_identity, public_pem,
                                                          sizeof(public_pem))) {
            Serial.println("EDGE PUBLIC KEY:");
            Serial.println(reinterpret_cast<const char*>(public_pem));
        }
    }

    g_seq_prefs.begin("seq", false);
    g_seq = g_seq_prefs.getULong64("next", 1);
    g_seq_watermark = g_seq + arbor::bedroom_node::kSeqBlockSize;
    g_seq_prefs.putULong64("next", g_seq_watermark);

    WiFi.mode(WIFI_STA);
    WiFi.begin(arbor::bedroom_node::secrets::kWifiSsid, arbor::bedroom_node::secrets::kWifiPass);
}

void loop() {
    poll_serial();
    ensure_wifi();

    const bool privacy_now = read_privacy_toggle();
    if (privacy_now != g_privacy_paused) {
        g_privacy_paused = privacy_now;
        set_status_led(g_privacy_paused);
        if (!g_privacy_paused) {
            g_last_telem_ms = millis();
        }
    }

    if (g_privacy_paused) {
        g_mic.purge();
        delay(50);
        return;
    }

    g_mic.poll_and_purge();

    const uint32_t now = millis();
    const BedPresence previous = g_bed.state();
    const uint16_t bed_raw = static_cast<uint16_t>(analogRead(arbor::bedroom_node::PIN_FSR406_ADC));
    const BedPresence current = g_bed.observe(bed_raw, now);
    const bool bed_changed = current != previous;

    if (bed_changed || now - g_last_telem_ms >= arbor::bedroom_node::kRoutineTelemetryMs) {
        g_last_telem_ms = now;
        send_or_queue(build_message(), false);
    }

    if (!g_pending.empty()) {
        flush_pending();
    }
    delay(20);
}
