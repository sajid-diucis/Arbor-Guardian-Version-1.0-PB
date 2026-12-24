#pragma once

#include <cstdint>

namespace arbor {
namespace bedroom_node {

// Planned, not yet tested on hardware ESP32-S3 DevKitC-1 pin assignments. Do not deviate; GPIO9 must stay
// the privacy toggle because it is used to gate all routine telemetry.
constexpr int PIN_FSR406_ADC = 5;
constexpr int PIN_PIEZO_ADC = 4;
constexpr int PIN_I2C_SDA = 21;
constexpr int PIN_I2C_SCL = 22;
constexpr int PIN_DHT22 = 8;
constexpr int PIN_INMP441_SCK = 15;
constexpr int PIN_INMP441_WS = 16;
constexpr int PIN_INMP441_SD = 17;
constexpr int PIN_PRIVACY_SW = 9;
constexpr int PIN_STATUS_LED = 10;

constexpr int LED_GREEN = 0;
constexpr int LED_AMBER = 1;

}  // namespace bedroom_node
}  // namespace arbor
