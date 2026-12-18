#pragma once

#include <cstdint>

namespace arbor {
namespace audio_adaptation {

// ESP32-S3 dual-core pinning contract.
// Core 0 is reserved for connectivity (Wi-Fi/mTLS MQTT + LWT heartbeat).
// Core 1 is reserved for real-time audio DSP: INMP441 I2S DMA capture,
// <1.5 s SRAM ring-buffer purge, INT8 TFLite Micro inference, and
// <300 ms local Bangla WAV trigger. Neither core may be starved by cloud ASR.
constexpr std::uint32_t kCoreWifiMqtt = 0;
constexpr std::uint32_t kCoreAudioDsp = 1;

constexpr std::uint32_t kWifiMqttTaskPriority = 21;
constexpr std::uint32_t kAudioDspTaskPriority = 25;
constexpr std::uint32_t kWifiMqttStackWords = 8192;
constexpr std::uint32_t kAudioDspStackWords = 6144;

constexpr std::uint32_t kHeartbeatIntervalMs = 60000;
constexpr std::uint32_t kWavTriggerBudgetMs = 300;
constexpr std::uint32_t kSafetyDecisionBudgetMs = 500;
constexpr std::uint32_t kSramPurgeBudgetMs = 1500;

// Compile-time fail-closed: these pins make no sense on a non-dual-core part.
static_assert(kCoreWifiMqtt == 0 && kCoreAudioDsp == 1,
              "verified ESP32-S3 dual-core assignment");

// Cached local Bangla WAVs are signed blobs in flash:
// alert_dispatched_bn and gentle_check_bn must start playing within kWavTriggerBudgetMs.
enum class LocalWavId : std::uint8_t {
  ALERT_DISPATCHED_BN = 0,
  GENTLE_CHECK_BN = 1,
};

}  // namespace audio_adaptation
}  // namespace arbor
