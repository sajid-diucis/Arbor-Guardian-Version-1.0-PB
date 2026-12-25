// Host-only unit test for the offline pending queue (no Arduino code).
#include <cstdio>
#include <string>
#include <vector>

#include "pending_queue.h"

namespace {

int failures = 0;

void expect(bool condition, const char* label) {
    if (!condition) {
        std::fprintf(stderr, "FAIL: %s\n", label);
        ++failures;
    }
}

std::vector<std::string> drain(arbor::bedroom_node::PendingQueue& queue) {
    std::vector<std::string> order;
    while (!queue.empty()) {
        order.push_back(queue.front().body);
        queue.pop_front();
    }
    return order;
}

}  // namespace

int main() {
    using arbor::bedroom_node::PendingQueue;

    // Flush is oldest-first: a stale "in bed" (seq 1) must precede the later
    // "out of bed" (seq 2) so the gateway ends on the true, latest bed state.
    PendingQueue fifo(64);
    fifo.push("in-bed-seq1", false);
    fifo.push("out-of-bed-seq2", false);
    fifo.push("in-bed-seq3", false);
    const std::vector<std::string> order = drain(fifo);
    expect(order.size() == 3, "all three messages flush");
    expect(order[0] == "in-bed-seq1", "oldest flushes first");
    expect(order[1] == "out-of-bed-seq2", "middle flushes second");
    expect(order[2] == "in-bed-seq3", "newest flushes last");

    // When full, the oldest routine message is dropped to make room.
    PendingQueue full(3);
    full.push("r1", false);
    full.push("r2", false);
    full.push("r3", false);
    expect(full.push("r4", false), "routine push evicts when full");
    const std::vector<std::string> kept = drain(full);
    expect(kept.size() == 3, "capacity respected");
    expect(kept[0] == "r2" && kept[1] == "r3" && kept[2] == "r4",
           "oldest routine dropped, newest kept");

    // Acute messages survive eviction of routine telemetry.
    PendingQueue mixed(3);
    mixed.push("acute1", true);
    mixed.push("r1", false);
    mixed.push("r2", false);
    expect(mixed.push("r3", false), "routine push evicts oldest routine, not acute");
    const std::vector<std::string> mixed_kept = drain(mixed);
    expect(mixed_kept.size() == 3, "mixed capacity respected");
    expect(mixed_kept[0] == "acute1", "acute kept at front");
    expect(mixed_kept[1] == "r2" && mixed_kept[2] == "r3", "oldest routine dropped");

    // A queue full of acute messages never drops acute for a routine arrival.
    PendingQueue acute_full(2);
    acute_full.push("a1", true);
    acute_full.push("a2", true);
    expect(!acute_full.push("r1", false), "routine refused when only acute remain");
    const std::vector<std::string> acute_kept = drain(acute_full);
    expect(acute_kept.size() == 2 && acute_kept[0] == "a1" && acute_kept[1] == "a2",
           "both acute messages preserved");

    // A new acute message may evict the oldest acute when nothing else is safe.
    PendingQueue acute_evict(2);
    acute_evict.push("a1", true);
    acute_evict.push("a2", true);
    expect(acute_evict.push("a3", true), "acute push evicts oldest acute");
    const std::vector<std::string> acute_order = drain(acute_evict);
    expect(acute_order.size() == 2 && acute_order[0] == "a2" && acute_order[1] == "a3",
           "oldest acute dropped, newest acute kept");

    if (failures == 0) {
        std::printf("pending_queue_test: all checks passed\n");
        return 0;
    }
    std::fprintf(stderr, "pending_queue_test: %d failure(s)\n", failures);
    return 1;
}
