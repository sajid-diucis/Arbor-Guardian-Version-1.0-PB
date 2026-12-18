#include "firmware/esp32_s3/csi_fusion/edge_adaptation.h"

#include <algorithm>
#include <cmath>

namespace arbor {
namespace csi_fusion {

namespace {

std::size_t PrototypeIndex(PrototypeKind kind) {
    return static_cast<std::size_t>(kind);
}

float L2Norm(const float* vector) {
    float sum = 0.0f;
    for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
        sum += vector[i] * vector[i];
    }
    return std::sqrt(sum);
}

}  // namespace

void EdgeAdaptation::NormalizeInto(const float* source, float* destination) {
    const float norm = L2Norm(source);
    const float scale = norm > 1e-6f ? 1.0f / norm : 1.0f;
    for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
        destination[i] = source[i] * scale;
    }
}

float EdgeAdaptation::clamp_alpha(float alpha) const {
    return std::min(EMA_ALPHA_MAX, std::max(EMA_ALPHA_MIN, alpha));
}

float EdgeAdaptation::ema_alpha() const {
    return ema_alpha_;
}

bool EdgeAdaptation::prototype_initialized(PrototypeKind kind) const {
    return centroids_[PrototypeIndex(kind)].initialized;
}

std::size_t EdgeAdaptation::benign_cluster_count() const {
    return benign_count_;
}

bool EdgeAdaptation::episode_active() const {
    return episode_active_;
}

void EdgeAdaptation::set_episode_active(bool active) {
    episode_active_ = active;
}

bool EdgeAdaptation::update_prototype(PrototypeKind kind, const float* embedding, float alpha) {
    if (episode_active_ || embedding == nullptr) {
        return false;
    }
    const float clamped = clamp_alpha(alpha);
    ema_alpha_ = clamped;

    float unit[kEmbeddingDim];
    NormalizeInto(embedding, unit);

    Centroid& centroid = centroids_[PrototypeIndex(kind)];
    if (!centroid.initialized) {
        for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
            centroid.vector[i] = unit[i];
        }
        centroid.initialized = true;
        centroid.weight = 1.0f;
        return true;
    }

    for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
        float updated = (1.0f - clamped) * centroid.vector[i] + clamped * unit[i];
        centroid.vector[i] = updated;
    }
    NormalizeInto(centroid.vector.data(), centroid.vector.data());
    centroid.weight = std::min(centroid.weight + 1.0f, 65535.0f);
    return true;
}

bool EdgeAdaptation::add_benign_cluster(const float* embedding, bool verified_downlink_auth) {
    if (episode_active_ || !verified_downlink_auth || embedding == nullptr) {
        return false;
    }
    if (benign_count_ >= kMaxBenignEntries) {
        return false;
    }
    float unit[kEmbeddingDim];
    NormalizeInto(embedding, unit);
    for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
        benign_[benign_count_][i] = unit[i];
    }
    ++benign_count_;
    return true;
}

void EdgeAdaptation::factory_rollback() {
    centroids_ = {};
    benign_ = {};
    benign_count_ = 0;
    episode_active_ = false;
    ema_alpha_ = EMA_ALPHA_DEFAULT;
}

}  // namespace csi_fusion
}  // namespace arbor
