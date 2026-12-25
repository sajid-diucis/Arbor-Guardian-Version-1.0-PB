// Host-only CLI for CI: builds one canonical telemetry message from key=value
// arguments and prints the compact JSON bytes. Compiles with plain g++ so the
// message builder can be exercised without an ESP32 board.
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <string>

#include "telemetry_message.h"

namespace {

bool starts_with(const std::string& text, const char* prefix) {
    return text.rfind(prefix, 0) == 0;
}

std::string value_of(const std::string& arg) {
    const std::size_t pos = arg.find('=');
    return pos == std::string::npos ? std::string() : arg.substr(pos + 1);
}

float parse_float_or_nan(const std::string& value) {
    if (value.empty() || value == "null") {
        return 0.0f;
    }
    char* end = nullptr;
    const float parsed = std::strtof(value.c_str(), &end);
    return (end != value.c_str()) ? parsed : 0.0f;
}

}  // namespace

int main(int argc, char** argv) {
    arbor::bedroom_node::TelemetryMessage message;
    message.device_id = "esp32s3-dhaka-bed-001";
    message.tenant_id = "t1";
    message.patient_id = "p1";
    message.telemetry_origin = "EDGE_MQTT";

    for (int index = 1; index < argc; ++index) {
        const std::string arg(argv[index]);
        const std::string value = value_of(arg);

        if (starts_with(arg, "device_id=")) {
            message.device_id = value;
        } else if (starts_with(arg, "tenant_id=")) {
            message.tenant_id = value;
        } else if (starts_with(arg, "patient_id=")) {
            message.patient_id = value;
        } else if (starts_with(arg, "telemetry_origin=")) {
            message.telemetry_origin = value;
        } else if (starts_with(arg, "seq_no=")) {
            message.seq_no = static_cast<uint64_t>(std::strtoull(value.c_str(), nullptr, 10));
        } else if (starts_with(arg, "bed_present=")) {
            if (value == "true") {
                message.bed_present = true;
            } else if (value == "false") {
                message.bed_present = false;
            } else {
                message.bed_present = std::nullopt;
            }
        } else if (starts_with(arg, "restlessness_idx=")) {
            message.restlessness_idx =
                value == "null" ? std::nullopt : std::optional<float>(parse_float_or_nan(value));
        } else if (starts_with(arg, "temp_c=")) {
            message.temp_c =
                value == "null" ? std::nullopt : std::optional<float>(parse_float_or_nan(value));
        } else if (starts_with(arg, "humidity_pct=")) {
            message.humidity_pct =
                value == "null" ? std::nullopt : std::optional<float>(parse_float_or_nan(value));
        } else if (starts_with(arg, "privacy_paused=")) {
            message.privacy_paused = (value == "true");
        }
    }

    std::cout << arbor::bedroom_node::build_canonical_json(message);
    return 0;
}
