// Host-only test for the Wi-Fi learning-loop classifier in edge_adaptation.cpp.
// Compiled as a single translation unit with -I. so the root-relative include
// inside edge_adaptation.cpp resolves. No heap, no hardware.
#include <array>
#include <cstddef>
#include <cstdio>

#include "firmware/esp32_s3/csi_fusion/edge_adaptation.cpp"

namespace {

int g_failures = 0;

void check(bool condition, const char* message) {
    if (condition) {
        std::printf("PASS: %s\n", message);
    } else {
        std::printf("FAIL: %s\n", message);
        ++g_failures;
    }
}

std::array<float, arbor::csi_fusion::kEmbeddingDim> label_vector(std::size_t label) {
    std::array<float, arbor::csi_fusion::kEmbeddingDim> embedding{};
    embedding[label * 8 + 4] = 1.0f;
    return embedding;
}

}  // namespace

int main() {
    using arbor::csi_fusion::EdgeAdaptation;
    using arbor::csi_fusion::kEmbeddingDim;
    using arbor::csi_fusion::kMaxWifiLabels;

    EdgeAdaptation edge;
    constexpr std::size_t kNumLabels = 7;
    for (std::size_t label = 0; label < kNumLabels; ++label) {
        const auto embedding = label_vector(label);
        check(edge.update_labeled_prototype(label, embedding.data(), 0.02f),
              "labeled prototype accepts a valid embedding");
    }
    check(edge.labeled_prototype_count() == kNumLabels, "all seven labels trained");

    for (std::size_t label = 0; label < kNumLabels; ++label) {
        const auto embedding = label_vector(label);
        std::size_t predicted = 0;
        float confidence = 0.0f;
        const bool ok = edge.predict(embedding.data(), predicted, confidence);
        check(ok && predicted == label, "predict recovers the trained label");
        check(confidence >= 0.5f, "confident prediction clears the unknown floor");
    }

    const std::array<float, kEmbeddingDim> zero{};
    std::size_t predicted = 0;
    float confidence = 0.0f;
    check(!edge.predict(zero.data(), predicted, confidence),
          "low confidence answers unknown");
    check(!edge.predict(nullptr, predicted, confidence), "null embedding is unknown");

    const auto far = label_vector(0);
    check(!edge.update_labeled_prototype(kMaxWifiLabels, far.data(), 0.02f),
          "out-of-range label rejected");

    edge.set_episode_active(true);
    check(!edge.update_labeled_prototype(0, far.data(), 0.02f),
          "learning freezes during an active episode");
    edge.set_episode_active(false);

    edge.factory_rollback();
    check(edge.labeled_prototype_count() == 0, "factory rollback clears labeled prototypes");
    check(!edge.predict(far.data(), predicted, confidence),
          "untrained model answers unknown");

    if (g_failures == 0) {
        std::printf("test_wifi_learning_loop: all checks passed\n");
        return 0;
    }
    std::printf("test_wifi_learning_loop: %d failure(s)\n", g_failures);
    return 1;
}
