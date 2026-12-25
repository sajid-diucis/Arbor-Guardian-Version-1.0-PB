#pragma once

#include <cstdint>
#include <cstddef>

namespace arbor {
namespace bedroom_node {

// Device identity defaults. These four values MUST match the device's entry in
// device_registry.json (or the device_registry table) on the gateway.
constexpr const char* kDeviceId = "esp32s3-dhaka-bed-001";
constexpr const char* kTenantId = "t1";
constexpr const char* kPatientId = "p1";
constexpr const char* kTelemetryOrigin = "EDGE_MQTT";

constexpr uint32_t kBedDebounceMs = 3000;
constexpr uint32_t kRoutineTelemetryMs = 15000;
constexpr uint32_t kCalibrationSamples = 20;
constexpr uint32_t kSeqBlockSize = 64;
constexpr std::size_t kPendingQueueCapacity = 64;

}  // namespace bedroom_node
}  // namespace arbor
