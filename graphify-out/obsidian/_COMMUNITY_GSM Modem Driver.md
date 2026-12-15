---
type: community
cohesion: 0.16
members: 14
---

# GSM Modem Driver

**Cohesion:** 0.16 - loosely connected
**Members:** 14 nodes

## Members
- [[dot-__init__()_9]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-_run()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-place_voice_call()_2]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-place_voice_call()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-poll_inbound_sms()_2]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-poll_inbound_sms()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-poll_inbound_sms()_1]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-send_sms()_2]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-send_sms()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[GSMModemDriver]] - code - services/gateway_safety_gate/gsm_failover.py
- [[GammuSIM7600Driver]] - code - services/gateway_safety_gate/gsm_failover.py
- [[InboundSMS]] - code - services/gateway_safety_gate/gsm_failover.py
- [[Protocol_1]] - code
- [[SIM7600 via the `gammu` CLI; voice DTMF is never used for ACK.]] - rationale - services/gateway_safety_gate/gsm_failover.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/GSM_Modem_Driver
SORT file.name ASC
```

## Connections to other communities
- 6 edges to [[_COMMUNITY_Gateway Safety Gate & GSM Failover]]

## Top bridge nodes
- [[GammuSIM7600Driver]] - degree 9, connects to 1 community
- [[GSMModemDriver]] - degree 5, connects to 1 community
- [[InboundSMS]] - degree 4, connects to 1 community
- [[dot-poll_inbound_sms()_1]] - degree 2, connects to 1 community