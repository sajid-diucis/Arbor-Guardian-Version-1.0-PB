#include <cstdint>
#include <cstdio>

#include "../nrf52840_wristband/include/sos_state.h"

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

void test_short_press_does_not_send() {
    SosState sos;
    sos_init(&sos);
    sos_press_edge(&sos, 1000u);
    check(sos_tick(&sos, 2400u) == SOS_ACTION_NONE, "1400 ms press is not a long press");
    sos_release_edge(&sos, 2400u);
    check(sos_tick(&sos, 5000u) == SOS_ACTION_NONE, "released short press never sends");
    check(sos.counter == 0u, "short press does not consume a counter");
}

void test_long_press_sends_once_then_repeats() {
    SosState sos;
    sos_init(&sos);
    sos_press_edge(&sos, 1000u);
    check(sos_tick(&sos, 2499u) == SOS_ACTION_NONE, "no send before 1500 ms held");
    check(sos_tick(&sos, 2500u) == SOS_ACTION_SEND, "1500 ms held triggers SOS send");
    check(sos.counter == 1u, "first SOS uses counter 1");
    check(sos_tick(&sos, 3000u) == SOS_ACTION_NONE, "held button does not retrigger");
    check(sos_tick(&sos, 3499u) == SOS_ACTION_NONE, "no repeat before 1000 ms");
    check(sos_tick(&sos, 3500u) == SOS_ACTION_SEND, "unacked SOS repeats after 1000 ms");
    check(sos.counter == 1u, "repeats carry the same counter");
}

void test_release_does_not_cancel_unacked_sos() {
    SosState sos;
    sos_init(&sos);
    sos_press_edge(&sos, 0u);
    check(sos_tick(&sos, 1500u) == SOS_ACTION_SEND, "long press sends");
    sos_release_edge(&sos, 1600u);
    check(sos_tick(&sos, 2500u) == SOS_ACTION_SEND, "release keeps unacked SOS repeating");
    check(sos.counter == 1u, "release does not change the counter");
}

void test_ack_stops_repeats_only_for_matching_counter() {
    SosState sos;
    sos_init(&sos);
    sos_press_edge(&sos, 0u);
    sos_tick(&sos, 1500u);
    sos_on_ack(&sos, 99u);
    check(sos.sending, "wrong-counter ACK does not stop the SOS");
    check(sos_tick(&sos, 2500u) == SOS_ACTION_SEND, "still repeating after wrong ACK");
    sos_on_ack(&sos, 1u);
    check(!sos.sending, "matching-counter ACK stops the SOS");
    check(sos_tick(&sos, 9000u) == SOS_ACTION_NONE, "no sends after gateway confirms");
}

void test_new_press_increments_counter() {
    SosState sos;
    sos_init(&sos);
    sos_press_edge(&sos, 0u);
    sos_tick(&sos, 1500u);
    sos_on_ack(&sos, 1u);
    sos_release_edge(&sos, 2000u);
    sos_press_edge(&sos, 5000u);
    check(sos_tick(&sos, 6500u) == SOS_ACTION_SEND, "second long press sends again");
    check(sos.counter == 2u, "new SOS episode increments the counter");
    sos_on_ack(&sos, 1u);
    check(sos.sending, "stale ACK for counter 1 cannot silence counter 2");
    sos_on_ack(&sos, 2u);
    check(!sos.sending, "ACK for counter 2 confirms the new SOS");
}

void test_counter_wraparound_intervals() {
    SosState sos;
    sos_init(&sos);
    const uint32_t near_max = 0xFFFFF000u;
    sos_press_edge(&sos, near_max);
    check(sos_tick(&sos, near_max + 1499u) == SOS_ACTION_NONE, "wrap: no early send");
    check(sos_tick(&sos, near_max + 1500u) == SOS_ACTION_SEND,
          "uint32 wraparound keeps the long-press interval correct");
    check(sos_tick(&sos, near_max + 2499u) == SOS_ACTION_NONE, "wrap: no early repeat");
    check(sos_tick(&sos, near_max + 2500u) == SOS_ACTION_SEND,
          "uint32 wraparound keeps the repeat interval correct");
}

void test_ack_while_idle_is_harmless() {
    SosState sos;
    sos_init(&sos);
    sos_on_ack(&sos, 0u);
    check(!sos.sending && sos.counter == 0u, "ACK while idle changes nothing");
}

}  // namespace

int main() {
    test_short_press_does_not_send();
    test_long_press_sends_once_then_repeats();
    test_release_does_not_cancel_unacked_sos();
    test_ack_stops_repeats_only_for_matching_counter();
    test_new_press_increments_counter();
    test_counter_wraparound_intervals();
    test_ack_while_idle_is_harmless();
    if (g_failures != 0) {
        std::printf("%d FAILURE(S)\n", g_failures);
        return 1;
    }
    std::printf("ALL WRISTBAND SOS TESTS PASSED\n");
    return 0;
}
