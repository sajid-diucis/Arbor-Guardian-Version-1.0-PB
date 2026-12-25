#pragma once

#include <cstdint>
#include <optional>
#include <string>

namespace arbor {
namespace bedroom_node {

// The fields Stage 1 and the ingestion adapter expect from an enrolled edge
// device. Device identity must match the device's entry in device_registry.json.
struct TelemetryMessage {
    std::string device_id;
    std::string tenant_id;
    std::string patient_id;
    std::string telemetry_origin;
    uint64_t seq_no = 0;
    std::optional<bool> bed_present;
    std::optional<float> restlessness_idx;
    std::optional<float> temp_c;
    std::optional<float> humidity_pct;
    bool privacy_paused = false;
};

// Exactly one decimal place, e.g. 28.0 or 28.5. Two decimals (28.50) fail the
// gateway's canonical-signature rebuild.
std::string format_one_decimal(float value);

// Compact ASCII JSON with keys in alphabetical order. The byte output must be
// identical to Python's json.dumps(..., sort_keys=True, separators=(",", ":"))
// so the signed text matches the text the gateway rebuilds.
std::string build_canonical_json(const TelemetryMessage& message);

}  // namespace bedroom_node
}  // namespace arbor
