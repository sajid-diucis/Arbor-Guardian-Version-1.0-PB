#include "firmware/esp32_s3/audio_adaptation/prototype_matcher.h"

#include <algorithm>
#include <cmath>

namespace arbor {
namespace audio_adaptation {

bool IsEmergencyIntent(const char* intent) {
    if (intent == nullptr) {
        return false;
    }
    return std::strncmp(intent, "bangla_help_kws", kIntentLabelLength) == 0;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
void PrototypeMatcher<Dim, MaxNoiseEntries>::reset() {
    prototypes_ = {};
    noise_profiles_ = {};
    last_trigger_ms_ = {};
    noise_count_ = 0;
    noise_write_cursor_ = 0;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
float PrototypeMatcher<Dim, MaxNoiseEntries>::L2Norm(const float* vector) {
    float sum = 0.0f;
    for (std::size_t i = 0; i < Dim; ++i) {
        sum += vector[i] * vector[i];
    }
    return std::sqrt(sum);
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
void PrototypeMatcher<Dim, MaxNoiseEntries>::Normalize(const float* source, float* destination) {
    const float norm = L2Norm(source);
    const float scale = norm > 1e-6f ? 1.0f / norm : 1.0f;
    for (std::size_t i = 0; i < Dim; ++i) {
        destination[i] = source[i] * scale;
    }
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
float PrototypeMatcher<Dim, MaxNoiseEntries>::Cosine(const float* left, const float* right) {
    float dot = 0.0f;
    for (std::size_t i = 0; i < Dim; ++i) {
        dot += left[i] * right[i];
    }
    return dot;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
bool PrototypeMatcher<Dim, MaxNoiseEntries>::LabelEquals(const char* left, const char* right) {
    if (left == nullptr || right == nullptr) {
        return false;
    }
    return std::strncmp(left, right, kIntentLabelLength) == 0;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
bool PrototypeMatcher<Dim, MaxNoiseEntries>::enroll(const char* intent, const float* embedding) {
    if (intent == nullptr || embedding == nullptr) {
        return false;
    }
    float unit[Dim];
    Normalize(embedding, unit);

    IntentPrototype* target = nullptr;
    IntentPrototype* empty = nullptr;
    for (auto& prototype : prototypes_) {
        if (prototype.occupied && LabelEquals(prototype.label.data(), intent)) {
            target = &prototype;
            break;
        }
        if (!prototype.occupied && empty == nullptr) {
            empty = &prototype;
        }
    }
    if (target == nullptr && empty != nullptr) {
        target = empty;
        std::strncpy(target->label.data(), intent, kIntentLabelLength - 1);
        target->label[kIntentLabelLength - 1] = '\0';
        target->occupied = true;
    }
    if (target == nullptr) {
        return false;
    }

    const float count = static_cast<float>(target->enrollment_count);
    float merged[Dim];
    for (std::size_t i = 0; i < Dim; ++i) {
        merged[i] = (target->centroid[i] * count + unit[i]) / (count + 1.0f);
    }
    Normalize(merged, target->centroid.data());
    target->enrollment_count = static_cast<std::uint8_t>(
        std::min<std::size_t>(target->enrollment_count + 1, 255));
    return true;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
bool PrototypeMatcher<Dim, MaxNoiseEntries>::add_noise_embedding(const float* embedding) {
    if (embedding == nullptr) {
        return false;
    }
    float unit[Dim];
    Normalize(embedding, unit);
    noise_profiles_[noise_write_cursor_] = {};
    std::copy(unit, unit + Dim, noise_profiles_[noise_write_cursor_].begin());
    noise_write_cursor_ = (noise_write_cursor_ + 1) % MaxNoiseEntries;
    if (noise_count_ < MaxNoiseEntries) {
        ++noise_count_;
    }
    return true;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
bool PrototypeMatcher<Dim, MaxNoiseEntries>::set_threshold(const char* intent, float threshold) {
    if (threshold <= 0.0f || threshold > 1.0f) {
        return false;
    }
    for (auto& prototype : prototypes_) {
        if (prototype.occupied && LabelEquals(prototype.label.data(), intent)) {
            prototype.threshold = threshold;
            return true;
        }
    }
    return false;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
float PrototypeMatcher<Dim, MaxNoiseEntries>::threshold_for(const char* intent) const {
    for (const auto& prototype : prototypes_) {
        if (prototype.occupied && LabelEquals(prototype.label.data(), intent)) {
            return prototype.threshold;
        }
    }
    return kDefaultMatchThreshold;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
std::size_t PrototypeMatcher<Dim, MaxNoiseEntries>::noise_entry_count() const {
    return noise_count_;
}

template <std::size_t Dim, std::size_t MaxNoiseEntries>
MatchResult PrototypeMatcher<Dim, MaxNoiseEntries>::classify(const float* embedding,
                                                             std::uint32_t now_ms) {
    MatchResult result;
    if (embedding == nullptr) {
        return result;
    }

    float unit[Dim];
    Normalize(embedding, unit);

    int best_index = -1;
    float best_score = -2.0f;
    for (std::size_t i = 0; i < kMaxIntentCount; ++i) {
        if (!prototypes_[i].occupied) {
            continue;
        }
        const float score = Cosine(prototypes_[i].centroid.data(), unit);
        if (score > best_score) {
            best_score = score;
            best_index = static_cast<int>(i);
        }
    }
    if (best_index < 0) {
        return result;
    }

    float noise_sim = -2.0f;
    for (std::size_t i = 0; i < noise_count_; ++i) {
        noise_sim = std::max(noise_sim, Cosine(noise_profiles_[i].data(), unit));
    }

    const auto& prototype = prototypes_[static_cast<std::size_t>(best_index)];
    std::strncpy(result.intent, prototype.label.data(), kIntentLabelLength - 1);
    result.intent[kIntentLabelLength - 1] = '\0';
    result.score = best_score;
    result.matched = true;

    const bool emergency = IsEmergencyIntent(prototype.label.data());
    result.noise_suppressed =
        !emergency && noise_sim >= kNoiseSuppressionThreshold;

    const std::size_t index = static_cast<std::size_t>(best_index);
    const bool debounced = (now_ms - last_trigger_ms_[index]) >= kDefaultDebounceMs ||
                           last_trigger_ms_[index] == 0;
    result.triggered = result.noise_suppressed == false &&
                       best_score >= prototype.threshold && debounced;
    if (result.triggered) {
        last_trigger_ms_[index] = now_ms;
    }
    return result;
}

template class PrototypeMatcher<kDefaultEmbeddingDim, kDefaultMaxNoiseEntries>;

std::unique_ptr<DefaultPrototypeMatcher> MakeDefaultPrototypeMatcher() {
    return std::make_unique<DefaultPrototypeMatcher>();
}

}  // namespace audio_adaptation
}  // namespace arbor
