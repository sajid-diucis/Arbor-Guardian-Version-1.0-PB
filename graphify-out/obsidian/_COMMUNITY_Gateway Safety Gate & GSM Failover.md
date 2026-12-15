---
type: community
cohesion: 0.05
members: 91
---

# Gateway Safety Gate & GSM Failover

**Cohesion:** 0.05 - loosely connected
**Members:** 91 nodes

## Members
- [[dot-__init__()_6]] - code - services/gateway_safety_gate/crypto_signer.py
- [[dot-__init__()_8]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-__init__()_10]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-__init__()_11]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-_configure()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-_gsm_poll_loop()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-_place_voice_calls()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-_post_fast_track()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-_publish_wav()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-_send_alert_sms()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-_wan_recovery_loop()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-ack()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-dispatch_offline()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-get()_1]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-handle_ack()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-handle_envelope()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-handle_inbound_sms()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-insert()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-list_pending_gsm()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-list_unsynced()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-mark_ack_status()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-mark_cloud_acked()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-mark_offline_dispatched()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-mark_synced()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[dot-place_voice_call()_1]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-poll_inbound_once_for()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-redial()]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-run()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[dot-send_sms()_1]] - code - services/gateway_safety_gate/gsm_failover.py
- [[dot-sign_digest()]] - code - services/gateway_safety_gate/crypto_signer.py
- [[dot-sign_digest()_1]] - code - services/gateway_safety_gate/crypto_signer.py
- [[dot-wan_recovery_once()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[Any_1]] - code
- [[Any_2]] - code
- [[Any_3]] - code
- [[AsyncBaseTransport]] - code
- [[DownlinkPublisher]] - code
- [[Durable SQLite WAL outbox; write commits strictly precede external IO.]] - rationale - services/gateway_safety_gate/wal_outbox.py
- [[ECDSASigner]] - code - services/gateway_safety_gate/crypto_signer.py
- [[GSMFailoverService]] - code - services/gateway_safety_gate/gsm_failover.py
- [[HandleResult]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[LocalPEMSigner]] - code - services/gateway_safety_gate/crypto_signer.py
- [[LocalSafetyGate_1]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[MockGSMDriver]] - code - services/gateway_safety_gate/gsm_failover.py
- [[Path_1]] - code
- [[PolicyMismatchError]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[Protocol]] - code
- [[Request]] - code
- [[Response]] - code
- [[RuntimeError_2]] - code
- [[Sign an already-computed SHA-256 digest and return a DER ECDSA signature.]] - rationale - services/gateway_safety_gate/crypto_signer.py
- [[WalOutbox]] - code - services/gateway_safety_gate/wal_outbox.py
- [[_noop_publisher()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[aiomqtt_1]] - concept
- [[asyncio_3]] - concept
- [[asyncio_2]] - code
- [[base64]] - concept
- [[base_payload()]] - code - tests/test_local_safety_gate.py
- [[build_gate()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[canonical_json()]] - code - services/gateway_safety_gate/crypto_signer.py
- [[capture_handler()]] - code - tests/test_local_safety_gate.py
- [[collections_abc]] - concept
- [[crypto_signer.py]] - code - services/gateway_safety_gate/crypto_signer.py
- [[fast_handler()]] - code - tests/test_local_safety_gate.py
- [[gsm_failover.py]] - code - services/gateway_safety_gate/gsm_failover.py
- [[httpx_1]] - concept
- [[json]] - concept
- [[local_safety_gate.py]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[logging]] - concept
- [[main()]] - code - services/gateway_safety_gate/local_safety_gate.py
- [[make_signer()]] - code - tests/test_local_safety_gate.py
- [[os]] - concept
- [[record_wav()]] - code - tests/test_local_safety_gate.py
- [[sign_payload()]] - code - services/gateway_safety_gate/crypto_signer.py
- [[slow_capture()]] - code - tests/test_local_safety_gate.py
- [[sqlite3]] - concept
- [[stall_handler()]] - code - tests/test_local_safety_gate.py
- [[subprocess]] - concept
- [[sys]] - concept
- [[test_cloud_stall_triggers_gsm_and_marks_offline()]] - code - tests/test_local_safety_gate.py
- [[test_http_202_fast_suppresses_gsm()]] - code - tests/test_local_safety_gate.py
- [[test_inbound_sms_1_stops_redials()]] - code - tests/test_local_safety_gate.py
- [[test_local_safety_gate.py]] - code - tests/test_local_safety_gate.py
- [[test_policy_hash_mismatch_fails_closed()]] - code - tests/test_local_safety_gate.py
- [[test_wan_recovery_syncs_offline_dispatched_cleanly()]] - code - tests/test_local_safety_gate.py
- [[test_wav_published_before_cloud_call_finishes()]] - code - tests/test_local_safety_gate.py
- [[time]] - concept
- [[typing]] - concept
- [[utcnow_iso()]] - code - services/gateway_safety_gate/wal_outbox.py
- [[uuid]] - concept
- [[wal_outbox.py]] - code - services/gateway_safety_gate/wal_outbox.py

## Live Query (requires Dataview plugin)

```dataview
TABLE source_file, type FROM #community/Gateway_Safety_Gate__GSM_Failover
SORT file.name ASC
```

## Connections to other communities
- 10 edges to [[_COMMUNITY_Stage 1 Policy & Worker]]
- 8 edges to [[_COMMUNITY_Policy Engine & Hash]]
- 7 edges to [[_COMMUNITY_WORM Audit Log]]
- 6 edges to [[_COMMUNITY_GSM Modem Driver]]
- 4 edges to [[_COMMUNITY_Telemetry & Severity Models]]
- 3 edges to [[_COMMUNITY_API & Wellness LLM Path]]
- 3 edges to [[_COMMUNITY_Stage 1 Bayesian Model]]
- 1 edge to [[_COMMUNITY_ATECC608B Crypto Signer]]

## Top bridge nodes
- [[typing]] - degree 9, connects to 4 communities
- [[test_local_safety_gate.py]] - degree 24, connects to 3 communities
- [[crypto_signer.py]] - degree 13, connects to 3 communities
- [[json]] - degree 9, connects to 3 communities
- [[local_safety_gate.py]] - degree 29, connects to 2 communities