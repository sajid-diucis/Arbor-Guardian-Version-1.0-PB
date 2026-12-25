// Host-side verification of the WifiLabelLearner in edge_adaptation.cpp using
// deterministic generated data. Advisory-only learning: unknown on low
// confidence, bounded buffers, drift watch, clock-aligned collection.

#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>

#include "firmware/esp32_s3/csi_fusion/edge_adaptation.h"

namespace {

using arbor::csi_fusion::ActivityLabel;
using arbor::csi_fusion::kActivityLabelCount;
using arbor::csi_fusion::kEmbeddingDim;
using arbor::csi_fusion::WifiLabelLearner;

int failures = 0;

void Check(bool condition, const char* name) {
    if (!condition) {
        ++failures;
        std::printf("FAIL: %s\n", name);
    }
}

std::uint64_t lcg_state = 20261225u;

float UniformNoise(float amplitude) {
    lcg_state = lcg_state * 6364136223846793005ULL + 1442695040888963407ULL;
    const double unit = static_cast<double>(lcg_state >> 11) / static_cast<double>(1ULL << 53);
    return static_cast<float>((unit * 2.0 - 1.0) * amplitude);
}

void MakeEmbedding(std::size_t label, float noise, std::array<float, kEmbeddingDim>* out) {
    for (std::size_t dim = 0; dim < kEmbeddingDim; ++dim) {
        (*out)[dim] = (dim % kActivityLabelCount == label ? 1.0f : 0.0f) + UniformNoise(noise);
    }
}

void CollectClass(WifiLabelLearner* learner, std::size_t label, std::size_t count, float noise) {
    std::array<float, kEmbeddingDim> embedding{};
    for (std::size_t item = 0; item < count; ++item) {
        MakeEmbedding(label, noise, &embedding);
        const std::int64_t center = 10000 + static_cast<std::int64_t>(item) * 1000;
        const bool ok = learner->collect_sample(static_cast<ActivityLabel>(label), 0, 1000000,
                                                center, embedding.data());
        Check(ok, "collect_sample accepts aligned window");
    }
}

}  // namespace

int main() {
    WifiLabelLearner learner;

    learner.set_clock_offset_ms(-1200);
    Check(learner.align_to_edge_ms(10000) == 8800, "clock offset alignment");

    std::array<float, kEmbeddingDim> embedding{};
    MakeEmbedding(0, 0.05f, &embedding);
    Check(!learner.collect_sample(ActivityLabel::WALKING, 8800, 18800, 9000, embedding.data()),
          "window inside tolerance guard rejected");
    Check(learner.collect_sample(ActivityLabel::WALKING, 8800, 18800, 9500, embedding.data()),
          "aligned window accepted");
    Check(!learner.collect_sample(ActivityLabel::WALKING, 8800, 18800, 9500, nullptr),
          "null embedding rejected");

    Check(!learner.train(), "train fails below minimum samples per class");
    Check(!learner.trained(), "learner stays untrained");
    ActivityLabel predicted = ActivityLabel::WALKING;
    float margin = 0.0f;
    Check(!learner.predict(embedding.data(), &predicted, &margin), "untrained predict is unknown");

    learner.reset_learning();
    for (std::size_t label = 0; label < kActivityLabelCount; ++label) {
        CollectClass(&learner, label, 12, 0.05f);
    }
    Check(learner.train(), "train succeeds with enough labeled samples");
    Check(learner.trained(), "learner marked trained");

    for (std::size_t label = 0; label < kActivityLabelCount; ++label) {
        for (int trial = 0; trial < 8; ++trial) {
            MakeEmbedding(label, 0.05f, &embedding);
            const bool ok = learner.predict(embedding.data(), &predicted, &margin);
            Check(ok, "unseen noisy sample predicted");
            Check(ok && static_cast<std::size_t>(predicted) == label, "prediction matches label");
            Check(margin >= WifiLabelLearner::kMinConfidenceMargin, "margin above floor");
        }
    }

    embedding.fill(1.0f);
    Check(!learner.predict(embedding.data(), &predicted, &margin), "flat low-confidence input is unknown");

    WifiLabelLearner capped;
    CollectClass(&capped, 1, WifiLabelLearner::kMaxSamplesPerClass + 8, 0.05f);
    Check(capped.sample_count(ActivityLabel::SITTING) == WifiLabelLearner::kMaxSamplesPerClass,
          "per-class ring stays bounded");

    WifiLabelLearner drift;
    for (int i = 0; i < 23; ++i) {
        drift.note_prediction(true);
    }
    Check(!drift.needs_retrain(), "drift watch waits for minimum samples");
    for (int i = 0; i < 24; ++i) {
        drift.note_prediction(false);
    }
    Check(drift.needs_retrain(), "sustained errors flag retrain");
    for (int i = 0; i < 64; ++i) {
        drift.note_prediction(true);
    }
    Check(!drift.needs_retrain(), "recovered accuracy clears retrain flag");

    learner.reset_learning();
    Check(!learner.trained(), "reset clears trained model");
    Check(learner.sample_count(ActivityLabel::WALKING) == 0, "reset clears samples");
    Check(!learner.predict(embedding.data(), &predicted, &margin), "reset predict is unknown");

    if (failures == 0) {
        std::printf("test_csi_learning: all checks passed\n");
        return 0;
    }
    std::printf("test_csi_learning: %d failures\n", failures);
    return 1;
}
