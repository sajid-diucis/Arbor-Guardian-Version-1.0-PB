#pragma once

#include <cstddef>
#include <cstdint>

namespace arbor {
namespace csi_fusion {

// Fixed TX-RX geometry: one gateway transmitter and one bedroom ESP32-S3 receiver
// on a pinned 2.4 GHz channel. CSI is sampled at a deterministic 50-100 Hz beacon rate.
constexpr float kTxRxDistanceMeters = 3.2f;
constexpr std::uint8_t kFixedWiFiChannel = 6;
constexpr float kCsiBeaconRateHzMin = 50.0f;
constexpr float kCsiBeaconRateHzMax = 100.0f;

// Pre-allocated (PSRAM/SRAM) window sizes inside ESP32-S3 N16R8. No runtime heap use.
constexpr std::size_t kCsiSubcarrierCount = 64;
constexpr std::size_t kCsiHistoryFrames = 128;     // 128 frames x 64 floats = 32 KiB PSRAM
constexpr std::size_t kFsrHistorySamples = 64;
constexpr std::size_t kPiezoHistorySamples = 64;

// Adaptation, drift, and watchdog invariants (fail-closed constants).
constexpr float EMA_ALPHA_MIN = 0.01f;
constexpr float EMA_ALPHA_MAX = 0.05f;
constexpr float EMA_ALPHA_DEFAULT = 0.02f;
constexpr std::uint8_t MAX_BENIGN_CLUSTERS = 32;
constexpr float STILLNESS_FALL_SEC = 10.0f;
constexpr std::uint32_t CSI_WATCHDOG_TIMEOUT_MS = 1000;

// ESP32-S3 dual-core pinning contract, kept in sync with audio_adaptation/core_layout.h.
constexpr std::uint32_t kCore0Wifi = 0;
constexpr std::uint32_t kCore1Dsp = 1;

// Deterministic fusion thresholds (normalized energies and 0..1 irregularity scores).
constexpr float kCalmPiezoEnergyMax = 0.15f;
constexpr float kCalmCsiEnergyMax = 0.20f;
constexpr float kCsiLowFrequencyMaxHz = 2.0f;
constexpr float kCsiHighNoiseFrequencyMinHz = 20.0f;
constexpr float kRestlessPiezoIrregularityMin = 0.5f;
constexpr float kRestlessCsiIrregularityMin = 0.5f;
constexpr float kFallSpikeCsiEnergyMin = 0.75f;

// T_i,95 bathroom-exit timer policy (personalized, cold-start default 15.0 min).
constexpr float kT95DefaultMinutes = 15.0f;
constexpr float kT95MinMinutes = 8.0f;
constexpr float kT95MaxMinutes = 120.0f;
constexpr float kP2CheckBedExitMinMinutes = 8.0f;
constexpr float kP2CheckFactor = 0.75f;
constexpr float kP1BedExitAddMinutes = 5.0f;
constexpr float kP1BedExitFloorMinutes = 18.0f;

constexpr std::size_t kEmbeddingDim = 64;

// Wi-Fi learning loop: wristband + bed labels train a bounded labeled-prototype
// classifier. Low cosine confidence or a thin margin answers "unknown".
constexpr std::uint8_t MAX_WIFI_LABELS = 8;
constexpr float WIFI_UNKNOWN_CONFIDENCE = 0.5f;
constexpr float WIFI_UNKNOWN_MARGIN = 0.05f;

static_assert(kCsiSubcarrierCount == kEmbeddingDim,
              "CSI subcarrier count must equal the prototype embedding dimension");
static_assert(kCsiHistoryFrames * kCsiSubcarrierCount * sizeof(float) <= 40 * 1024,
              "CSI history must fit the bounded PSRAM budget");
static_assert(EMA_ALPHA_MIN > 0.0f && EMA_ALPHA_MIN <= EMA_ALPHA_MAX && EMA_ALPHA_MAX <= 0.2f,
              "EMA alpha bounds are unsafe");
static_assert(kCore0Wifi == 0 && kCore1Dsp == 1, "verified dual-core pin assignment");

}  // namespace csi_fusion
}  // namespace arbor
