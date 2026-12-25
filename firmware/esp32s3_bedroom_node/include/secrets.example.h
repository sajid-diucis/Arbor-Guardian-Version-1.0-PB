#pragma once

#include <cstdint>

// Copy this file to secrets.h, fill in the local values, and flash the board.
// secrets.h is git-ignored: never commit Wi-Fi credentials or private keys.
namespace arbor {
namespace bedroom_node {
namespace secrets {

constexpr const char* kWifiSsid = "CHANGE_ME_WIFI_SSID";
constexpr const char* kWifiPass = "CHANGE_ME_WIFI_PASSWORD";
constexpr const char* kGatewayAddr = "192.168.1.10";
constexpr uint16_t kGatewayPort = 8000;

}  // namespace secrets
}  // namespace bedroom_node
}  // namespace arbor
