#pragma once

#include <array>
#include <cstddef>
#include <cstdint>

#include "firmware/esp32_s3/csi_fusion/csi_config.h"

namespace arbor {
namespace csi_fusion {

enum class PrototypeKind : std::uint8_t {
    FAN_AMBIENT_NOISE = 0,
    CALM_BREATHING = 1,
    NORMAL_GAIT = 2,
};

class EdgeAdaptation {
  public:
    static constexpr std::size_t kMaxBenignEntries = static_cast<std::size_t>(MAX_BENIGN_CLUSTERS);
    static constexpr std::size_t kMaxWifiLabels = static_cast<std::size_t>(MAX_WIFI_LABELS);

    EdgeAdaptation() = default;

    float clamp_alpha(float alpha) const;
    float ema_alpha() const;

    bool update_prototype(PrototypeKind kind, const float* embedding, float alpha);
    bool add_benign_cluster(const float* embedding, bool verified_downlink_auth);

    // Wi-Fi learning loop: train a labeled prototype and classify a CSI frame.
    // predict returns false (answer "unknown") on low confidence or a thin margin.
    bool update_labeled_prototype(std::size_t label, const float* embedding, float alpha);
    bool predict(const float* embedding, std::size_t& label_out, float& confidence_out) const;
    void reset_labeled_prototypes();
    std::size_t labeled_prototype_count() const;

    void set_episode_active(bool active);
    bool episode_active() const;

    bool prototype_initialized(PrototypeKind kind) const;
    std::size_t benign_cluster_count() const;

    void factory_rollback();

  private:
    struct Centroid {
        std::array<float, kEmbeddingDim> vector{};
        float weight = 0.0f;
        bool initialized = false;
    };

    void NormalizeInto(const float* source, float* destination) const;

    std::array<Centroid, 3> centroids_{};
    std::array<Centroid, kMaxWifiLabels> labeled_{};
    std::array<std::array<float, kEmbeddingDim>, MAX_BENIGN_CLUSTERS> benign_{};
    std::size_t benign_count_ = 0;
    bool episode_active_ = false;
    float ema_alpha_ = EMA_ALPHA_DEFAULT;
};

enum class ActivityLabel : std::uint8_t {
    WALKING = 0,
    SITTING = 1,
    STANDING = 2,
    STILL = 3,
    IN_BED = 4,
    LEFT_BED = 5,
    RESTLESS = 6,
};

constexpr std::size_t kActivityLabelCount = 7;

// Supervised Wi-Fi learning loop. Labels come from the wristband
// (walking/sitting/standing/still) and the bed sensor (in_bed/left_bed/restless)
// after clock alignment. Prediction is advisory only: it never cancels,
// delays, or lowers a fusion alert. Low confidence yields "unknown".
class WifiLabelLearner {
  public:
    static constexpr std::size_t kMaxSamplesPerClass = 32;
    static constexpr std::size_t kMinSamplesPerClass = 8;
    static constexpr std::int64_t kClockToleranceMs = 250;
    static constexpr float kMinTopSimilarity = 0.55f;
    static constexpr float kMinConfidenceMargin = 0.10f;
    static constexpr std::size_t kDriftWindow = 64;
    static constexpr std::size_t kDriftMinSamples = 24;
    static constexpr float kDriftMinAccuracy = 0.70f;

    WifiLabelLearner() = default;

    void set_clock_offset_ms(std::int64_t offset_ms);
    std::int64_t align_to_edge_ms(std::int64_t source_ms) const;

    bool collect_sample(ActivityLabel label, std::int64_t span_start_edge_ms,
                        std::int64_t span_end_edge_ms, std::int64_t window_center_edge_ms,
                        const float* embedding);
    std::size_t sample_count(ActivityLabel label) const;

    bool train();
    bool trained() const;

    bool predict(const float* embedding, ActivityLabel* label_out, float* margin_out) const;

    void note_prediction(bool correct);
    bool needs_retrain() const;

    void reset_learning();

  private:
    struct SampleRing {
        std::array<std::array<float, kEmbeddingDim>, kMaxSamplesPerClass> items{};
        std::size_t count = 0;
        std::size_t next = 0;
    };

    std::array<SampleRing, kActivityLabelCount> samples_{};
    std::array<std::array<float, kEmbeddingDim>, kActivityLabelCount> centroids_{};
    std::array<bool, kActivityLabelCount> centroid_ready_{};
    bool trained_ = false;
    std::int64_t clock_offset_ms_ = 0;
    std::array<bool, kDriftWindow> drift_{};
    std::size_t drift_count_ = 0;
    std::size_t drift_next_ = 0;
    std::size_t drift_correct_ = 0;
};

}  // namespace csi_fusion
}  // namespace arbor
