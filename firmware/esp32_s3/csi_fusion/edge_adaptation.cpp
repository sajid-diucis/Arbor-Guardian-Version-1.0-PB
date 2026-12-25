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

void NormalizeVector(const float* source, float* destination) {
    const float norm = L2Norm(source);
    const float scale = norm > 1e-6f ? 1.0f / norm : 1.0f;
    for (std::size_t dim = 0; dim < kEmbeddingDim; ++dim) {
        destination[dim] = source[dim] * scale;
    }
}

}  // namespace

void EdgeAdaptation::NormalizeInto(const float* source, float* destination) const {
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

bool EdgeAdaptation::update_labeled_prototype(std::size_t label, const float* embedding,
                                              float alpha) {
    if (episode_active_ || embedding == nullptr || label >= kMaxWifiLabels) {
        return false;
    }
    const float clamped = clamp_alpha(alpha);
    ema_alpha_ = clamped;

    float unit[kEmbeddingDim];
    NormalizeInto(embedding, unit);

    Centroid& centroid = labeled_[label];
    if (!centroid.initialized) {
        for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
            centroid.vector[i] = unit[i];
        }
        centroid.initialized = true;
        centroid.weight = 1.0f;
        return true;
    }
    for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
        centroid.vector[i] = (1.0f - clamped) * centroid.vector[i] + clamped * unit[i];
    }
    NormalizeInto(centroid.vector.data(), centroid.vector.data());
    centroid.weight = std::min(centroid.weight + 1.0f, 65535.0f);
    return true;
}

bool EdgeAdaptation::predict(const float* embedding, std::size_t& label_out,
                             float& confidence_out) const {
    if (embedding == nullptr) {
        return false;
    }
    float unit[kEmbeddingDim];
    NormalizeInto(embedding, unit);

    std::size_t best_label = 0;
    float best_score = -2.0f;
    float second_score = -2.0f;
    bool any_initialized = false;
    for (std::size_t label = 0; label < kMaxWifiLabels; ++label) {
        const Centroid& centroid = labeled_[label];
        if (!centroid.initialized) {
            continue;
        }
        float score = 0.0f;
        for (std::size_t i = 0; i < kEmbeddingDim; ++i) {
            score += unit[i] * centroid.vector[i];
        }
        any_initialized = true;
        if (score > best_score) {
            second_score = best_score;
            best_score = score;
            best_label = label;
        } else if (score > second_score) {
            second_score = score;
        }
    }
    if (!any_initialized) {
        return false;
    }
    confidence_out = best_score;
    if (best_score < WIFI_UNKNOWN_CONFIDENCE) {
        return false;
    }
    if (second_score > -1.0f && (best_score - second_score) < WIFI_UNKNOWN_MARGIN) {
        return false;
    }
    label_out = best_label;
    return true;
}

void EdgeAdaptation::reset_labeled_prototypes() {
    labeled_ = {};
}

std::size_t EdgeAdaptation::labeled_prototype_count() const {
    std::size_t count = 0;
    for (std::size_t label = 0; label < kMaxWifiLabels; ++label) {
        if (labeled_[label].initialized) {
            ++count;
        }
    }
    return count;
}

void EdgeAdaptation::factory_rollback() {
    centroids_ = {};
    labeled_ = {};
    benign_ = {};
    benign_count_ = 0;
    episode_active_ = false;
    ema_alpha_ = EMA_ALPHA_DEFAULT;
}

void WifiLabelLearner::set_clock_offset_ms(std::int64_t offset_ms) {
    clock_offset_ms_ = offset_ms;
}

std::int64_t WifiLabelLearner::align_to_edge_ms(std::int64_t source_ms) const {
    return source_ms + clock_offset_ms_;
}

bool WifiLabelLearner::collect_sample(ActivityLabel label, std::int64_t span_start_edge_ms,
                                      std::int64_t span_end_edge_ms,
                                      std::int64_t window_center_edge_ms,
                                      const float* embedding) {
    const std::size_t index = static_cast<std::size_t>(label);
    if (index >= kActivityLabelCount || embedding == nullptr) {
        return false;
    }
    if (window_center_edge_ms < span_start_edge_ms + kClockToleranceMs ||
        window_center_edge_ms > span_end_edge_ms - kClockToleranceMs) {
        return false;
    }
    SampleRing& ring = samples_[index];
    NormalizeVector(embedding, ring.items[ring.next].data());
    ring.next = (ring.next + 1) % kMaxSamplesPerClass;
    if (ring.count < kMaxSamplesPerClass) {
        ++ring.count;
    }
    return true;
}

std::size_t WifiLabelLearner::sample_count(ActivityLabel label) const {
    const std::size_t index = static_cast<std::size_t>(label);
    return index < kActivityLabelCount ? samples_[index].count : 0;
}

bool WifiLabelLearner::train() {
    std::array<std::array<float, kEmbeddingDim>, kActivityLabelCount> pending{};
    std::array<bool, kActivityLabelCount> ready{};
    bool any = false;
    for (std::size_t label = 0; label < kActivityLabelCount; ++label) {
        const SampleRing& ring = samples_[label];
        if (ring.count < kMinSamplesPerClass) {
            continue;
        }
        std::array<float, kEmbeddingDim> mean{};
        for (std::size_t item = 0; item < ring.count; ++item) {
            for (std::size_t dim = 0; dim < kEmbeddingDim; ++dim) {
                mean[dim] += ring.items[item][dim];
            }
        }
        for (float& value : mean) {
            value /= static_cast<float>(ring.count);
        }
        NormalizeVector(mean.data(), pending[label].data());
        ready[label] = true;
        any = true;
    }
    if (!any) {
        return false;
    }
    centroids_ = pending;
    centroid_ready_ = ready;
    trained_ = true;
    return true;
}

bool WifiLabelLearner::trained() const {
    return trained_;
}

bool WifiLabelLearner::predict(const float* embedding, ActivityLabel* label_out,
                               float* margin_out) const {
    if (margin_out != nullptr) {
        *margin_out = 0.0f;
    }
    if (!trained_ || embedding == nullptr) {
        return false;
    }
    float unit[kEmbeddingDim];
    NormalizeVector(embedding, unit);
    float top = -1.0f;
    float runner = -1.0f;
    std::size_t top_index = kActivityLabelCount;
    for (std::size_t label = 0; label < kActivityLabelCount; ++label) {
        if (!centroid_ready_[label]) {
            continue;
        }
        float similarity = 0.0f;
        for (std::size_t dim = 0; dim < kEmbeddingDim; ++dim) {
            similarity += unit[dim] * centroids_[label][dim];
        }
        if (similarity > top) {
            runner = top;
            top = similarity;
            top_index = label;
        } else if (similarity > runner) {
            runner = similarity;
        }
    }
    if (top_index >= kActivityLabelCount) {
        return false;
    }
    const float margin = top - runner;
    if (margin_out != nullptr) {
        *margin_out = margin;
    }
    if (top < kMinTopSimilarity || margin < kMinConfidenceMargin) {
        return false;
    }
    if (label_out != nullptr) {
        *label_out = static_cast<ActivityLabel>(top_index);
    }
    return true;
}

void WifiLabelLearner::note_prediction(bool correct) {
    if (drift_count_ == kDriftWindow && drift_[drift_next_]) {
        --drift_correct_;
    }
    drift_[drift_next_] = correct;
    drift_next_ = (drift_next_ + 1) % kDriftWindow;
    if (drift_count_ < kDriftWindow) {
        ++drift_count_;
    }
    if (correct) {
        ++drift_correct_;
    }
}

bool WifiLabelLearner::needs_retrain() const {
    if (drift_count_ < kDriftMinSamples) {
        return false;
    }
    const float accuracy = static_cast<float>(drift_correct_) / static_cast<float>(drift_count_);
    return accuracy < kDriftMinAccuracy;
}

void WifiLabelLearner::reset_learning() {
    samples_ = {};
    centroids_ = {};
    centroid_ready_ = {};
    trained_ = false;
    clock_offset_ms_ = 0;
    drift_ = {};
    drift_count_ = 0;
    drift_next_ = 0;
    drift_correct_ = 0;
}

}  // namespace csi_fusion
}  // namespace arbor
