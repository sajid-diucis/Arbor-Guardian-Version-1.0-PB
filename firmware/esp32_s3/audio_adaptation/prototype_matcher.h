#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <memory>

namespace arbor {
namespace audio_adaptation {

constexpr std::size_t kDefaultEmbeddingDim = 64;
constexpr std::size_t kDefaultMaxNoiseEntries = 32;
constexpr std::size_t kMaxIntentCount = 8;
constexpr std::size_t kIntentLabelLength = 24;

// Threshold + debounce are per-elder tunables. The emergency keyword floor is
// NEVER lowered by cloud command: only signed caregiver downlinks may raise a
// non-emergency prototype threshold, and bangla_help_kws is excluded entirely.
constexpr float kDefaultMatchThreshold = 0.78f;
constexpr float kNoiseSuppressionThreshold = 0.90f;
constexpr std::uint32_t kDefaultDebounceMs = 150;

bool IsEmergencyIntent(const char* intent);

struct MatchResult {
    char intent[kIntentLabelLength] = {};
    float score = 0.0f;
    bool matched = false;
    bool noise_suppressed = false;
    bool triggered = false;
};

template <std::size_t Dim = kDefaultEmbeddingDim,
          std::size_t MaxNoiseEntries = kDefaultMaxNoiseEntries>
class PrototypeMatcher {
  public:
    static constexpr std::size_t kDimension = Dim;
    static constexpr std::size_t kMaxNoiseEntryCount = MaxNoiseEntries;

    void reset();
    bool enroll(const char* intent, const float* embedding);
    bool add_noise_embedding(const float* embedding);
    bool set_threshold(const char* intent, float threshold);
    float threshold_for(const char* intent) const;
    std::size_t noise_entry_count() const;
    MatchResult classify(const float* embedding, std::uint32_t now_ms);

  private:
    struct IntentPrototype {
        std::array<float, Dim> centroid{};
        std::array<char, kIntentLabelLength> label{};
        float threshold = kDefaultMatchThreshold;
        std::uint8_t enrollment_count = 0;
        bool occupied = false;
    };

    static float L2Norm(const float* vector);
    static void Normalize(const float* source, float* destination);
    static float Cosine(const float* left, const float* right);
    static bool LabelEquals(const char* left, const char* right);

    std::array<IntentPrototype, kMaxIntentCount> prototypes_{};
    std::array<std::array<float, Dim>, MaxNoiseEntries> noise_profiles_{};
    std::array<std::uint32_t, kMaxIntentCount> last_trigger_ms_{};
    std::size_t noise_count_ = 0;
    std::size_t noise_write_cursor_ = 0;
};

using DefaultPrototypeMatcher = PrototypeMatcher<kDefaultEmbeddingDim, kDefaultMaxNoiseEntries>;

std::unique_ptr<DefaultPrototypeMatcher> MakeDefaultPrototypeMatcher();

}  // namespace audio_adaptation
}  // namespace arbor
