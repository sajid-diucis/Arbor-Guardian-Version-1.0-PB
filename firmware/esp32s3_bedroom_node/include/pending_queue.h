#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace arbor {
namespace bedroom_node {

struct PendingMessage {
    std::string body;
    bool acute = false;
};

// Offline telemetry queue. Messages flush oldest-first so the gateway replays
// bed-state transitions in the order they happened; a stale "in bed" can never
// overtake a later "out of bed" and restart an absence timer. When the queue is
// full the oldest routine message is dropped to make room. Acute messages are
// never evicted in favour of routine telemetry.
class PendingQueue {
public:
    explicit PendingQueue(std::size_t capacity) : capacity_(capacity) {}

    std::size_t size() const { return entries_.size(); }
    bool empty() const { return entries_.empty(); }

    // Append a message. Returns false only when a routine message arrives at a
    // queue already full of acute messages, where there is nothing safe to drop.
    bool push(const std::string& body, bool acute) {
        if (entries_.size() < capacity_) {
            entries_.push_back(PendingMessage{body, acute});
            return true;
        }
        const std::size_t victim = oldest_routine_index();
        if (victim < entries_.size()) {
            entries_.erase(entries_.begin() + static_cast<std::ptrdiff_t>(victim));
            entries_.push_back(PendingMessage{body, acute});
            return true;
        }
        if (acute) {
            entries_.erase(entries_.begin());
            entries_.push_back(PendingMessage{body, acute});
            return true;
        }
        return false;
    }

    const PendingMessage& front() const { return entries_.front(); }
    void pop_front() { entries_.erase(entries_.begin()); }

private:
    std::size_t oldest_routine_index() const {
        for (std::size_t index = 0; index < entries_.size(); ++index) {
            if (!entries_[index].acute) {
                return index;
            }
        }
        return entries_.size();
    }

    std::size_t capacity_;
    std::vector<PendingMessage> entries_;
};

}  // namespace bedroom_node
}  // namespace arbor
