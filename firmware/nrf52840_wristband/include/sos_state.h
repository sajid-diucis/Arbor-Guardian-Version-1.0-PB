/*
 * Wristband SOS state machine: pure C, no RTOS calls, host-testable.
 *
 * Safety invariant: the button ISR only records edges (sos_press_edge /
 * sos_release_edge). Long-press detection, BLE sends and repeat scheduling
 * run in the main loop via sos_tick. An SOS keeps repeating with the same
 * counter until the gateway acknowledges that exact counter.
 */
#ifndef ARBOR_WRISTBAND_SOS_STATE_H
#define ARBOR_WRISTBAND_SOS_STATE_H

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define SOS_LONG_PRESS_MS 1500u
#define SOS_REPEAT_MS 1000u

typedef enum {
    SOS_ACTION_NONE = 0,
    SOS_ACTION_SEND = 1
} SosAction;

typedef struct {
    bool press_active;
    bool long_press_latched;
    bool sending;
    uint32_t press_start_ms;
    uint32_t last_send_ms;
    uint32_t counter;
} SosState;

static inline void sos_init(SosState *state) {
    state->press_active = false;
    state->long_press_latched = false;
    state->sending = false;
    state->press_start_ms = 0u;
    state->last_send_ms = 0u;
    state->counter = 0u;
}

/* ISR context only: record the edge, never sleep or do I/O here. */
static inline void sos_press_edge(SosState *state, uint32_t now_ms) {
    state->press_active = true;
    state->long_press_latched = false;
    state->press_start_ms = now_ms;
}

/* ISR context only. Releasing never cancels an unacknowledged SOS. */
static inline void sos_release_edge(SosState *state, uint32_t now_ms) {
    (void)now_ms;
    state->press_active = false;
    state->long_press_latched = false;
}

/* Main-loop context: long-press latch and repeat scheduling.
 * Unsigned subtraction keeps intervals correct across uint32 wraparound. */
static inline SosAction sos_tick(SosState *state, uint32_t now_ms) {
    if (state->press_active && !state->long_press_latched &&
        (uint32_t)(now_ms - state->press_start_ms) >= SOS_LONG_PRESS_MS) {
        state->long_press_latched = true;
        state->sending = true;
        state->counter += 1u;
        state->last_send_ms = now_ms;
        return SOS_ACTION_SEND;
    }
    if (state->sending && (uint32_t)(now_ms - state->last_send_ms) >= SOS_REPEAT_MS) {
        state->last_send_ms = now_ms;
        return SOS_ACTION_SEND;
    }
    return SOS_ACTION_NONE;
}

/* GATT write context: the gateway confirms the counter it received. */
static inline void sos_on_ack(SosState *state, uint32_t counter) {
    if (state->sending && counter == state->counter) {
        state->sending = false;
    }
}

#ifdef __cplusplus
}
#endif

#endif /* ARBOR_WRISTBAND_SOS_STATE_H */
