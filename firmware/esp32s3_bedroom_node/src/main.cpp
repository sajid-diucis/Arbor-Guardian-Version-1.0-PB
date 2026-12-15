#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>

#include "audio_ring_buffer.h"
#include "pin_config.h"

namespace {

constexpr uint32_t kRoutineTelemetryPeriodMs = 5 * 60 * 1000U;
constexpr uint32_t kHeartbeatPeriodMs = 60 * 1000U;

const char* kWifiSsid = "ARBOR_SSID";
const char* kWifiPass = "ARBOR_PASS";
const char* kBlynkToken = "BLYNK_TOKEN";
const char* kBlynkHost = "blynk.cloud";

arbor::bedroom_node::AudioRingBuffer g_audio;
bool g_privacy_paused = false;

void set_status_led(bool privacy_paused) {
    digitalWrite(arbor::bedroom_node::PIN_STATUS_LED, privacy_paused ? HIGH : LOW);
}

bool read_privacy_toggle() {
    return digitalRead(arbor::bedroom_node::PIN_PRIVACY_SW) == LOW;
}

void blynk_write_pin(const char* pin, float value) {
    WiFiClientSecure client;
    client.setInsecure();
    HTTPClient http;
    String url = String("https://") + kBlynkHost + "/external/api/update?token=" +
                 kBlynkToken + "&" + pin + "=" + String(value, 2);
    if (!http.begin(client, url)) {
        return;
    }
    http.GET();
    http.end();
}

void send_routine_telemetry() {
    if (g_privacy_paused) {
        return;
    }
    blynk_write_pin("v0", 0.0f);
}

void send_heartbeat() {
    WiFiClientSecure client;
    client.setInsecure();
    HTTPClient http;
    String url = String("https://") + kBlynkHost + "/external/api/update?token=" +
                 kBlynkToken + "&v1=1";
    if (!http.begin(client, url)) {
        return;
    }
    http.GET();
    http.end();
}

}  // namespace

void setup() {
    Serial.begin(115200);
    pinMode(arbor::bedroom_node::PIN_PRIVACY_SW, INPUT_PULLUP);
    pinMode(arbor::bedroom_node::PIN_STATUS_LED, OUTPUT);
    set_status_led(false);
    WiFi.begin(kWifiSsid, kWifiPass);
    while (WiFi.status() != WL_CONNECTED) {
        delay(200);
    }
}

void loop() {
    const bool privacy_now = read_privacy_toggle();
    if (privacy_now != g_privacy_paused) {
        g_privacy_paused = privacy_now;
        set_status_led(g_privacy_paused);
    }

    static uint32_t last_routine_ms = millis();
    static uint32_t last_heartbeat_ms = millis();
    const uint32_t now = millis();

    if (!g_privacy_paused && now - last_routine_ms >= kRoutineTelemetryPeriodMs) {
        last_routine_ms = now;
        send_routine_telemetry();
    }
    if (now - last_heartbeat_ms >= kHeartbeatPeriodMs) {
        last_heartbeat_ms = now;
        send_heartbeat();
    }

    g_audio.secure_zero();
    delay(100);
}
