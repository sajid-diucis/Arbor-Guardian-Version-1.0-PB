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

    EdgeAdaptation() = default;

    float clamp_alpha(float alpha) const;
    float ema_alpha() const;

    bool update_prototype(PrototypeKind kind, const float* embedding, float alpha);
    bool add_benign_cluster(const float* embedding, bool verified_downlink_auth);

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

    void NormalizeInto(const float* source, float* destination);

    std::array<Centroid, 3> centroids_{};
    std::array<std::array<float, kEmbeddingDim>, MAX_BENIGN_CLUSTERS> benign_{};
    std::size_t benign_count_ = 0;
    bool episode_active_ = false;
    float ema_alpha_ = EMA_ALPHA_DEFAULT;
};

}  // namespace csi_fusion
}  // namespace arbor
