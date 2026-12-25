# WiFi CSI + Smart Pillow Multi-Modal Fusion & Edge Adaptation

Fixed TX-RX 2.4 GHz CSI sensing fuses with the FSR-406/HX711 + ceramic piezo Smart Pillow as the
ground-truth anchor. All P1/P2 decisions stay deterministic on the ESP32-S3; CSI and audio never
leave the room as raw data.

```mermaid
flowchart LR
  TX[Gateway TX<br/>fixed ch. 6, 50-100 Hz] -->|CSI beacon| RX[Bedroom ESP32-S3 RX<br/>IEEE 802.11 CSI]
  RX --> WIFI[Core 0<br/>WiFi driver + CSI ring buffer + MQTT/mTLS]
  PILLOW[FSR-406/HX711 + ceramic piezo] --> ADC[Core 1 ADC sampling]
  WIFI --> DSP[Core 1 DSP<br/>Hampel + bandpass + INT8 TinyML]
  ADC --> DSP
  DSP --> FUSE[5-state fusion engine]
  FUSE -->|P1/P2| WAV[<300ms Bangla WAV / <500ms gate]
  WAV --> GSM[SIM7600 GSM failover]
  FUSE -->|P4 restlessness| STAGE1[Stage 1 CUSUM]
  DSP --> ADAPT[EMA prototype adaptation]
  ADAPT --> NVS[NVS mutable prototypes 2-8 KB<br/>1-click factory rollback]
  NVS --> ROLLBACK
  FUSE -->|episode active| FREEZE[freeze all EMA updates]
  FREEZE --> ADAPT
  BED[bed_present=true calm] --> ADAPT
  WATCH[CSI watchdog 1s timeout] -->|stalled callback| GSM
```

## Hard boundaries

- **Zero-LLM critical path:** CSI/pillow fusion never touches LangGraph, vLLM, MedGemma, or any
  cloud service.
- **Zero raw CSI/audio egress:** only compact fused epochs and L2-normalized centroids leave the
  room or enter NVS.
- **Immutable factory weights:** INT8 TinyML weights live in a read-only OTA partition; mutable
  prototypes are clamped to ~2–8 KB of NVS and removable with `factory_rollback()`.
- **Drift guard:** EMA alpha is hard-clamped to `[0.01, 0.05]`, and every prototype update is
  blocked while `episode_active == true` so crisis never becomes the baseline.
- **Safety floor:** benign fan/AC/traffic suppression can fill all 32 NVS clusters and still never
  blind a `POTENTIAL_FALL` (sharp spike + >=10 s floor stillness) or a verified `bangla_help_kws`.
- **Authenticated feedback:** caregiver false-alarm embeddings are accepted only through the
  existing ECDSA P-256 signed downlink boundary.

## Code traceability

| Component | File | Verification |
| --- | --- | --- |
| Pinned constants / buffers | `firmware/esp32_s3/csi_fusion/csi_config.h` | static_asserts + compile gate |
| 5-state fusion engine | `firmware/esp32_s3/csi_fusion/sensor_fusion.h/.cpp` | `tests/test_csi_fusion.py` |
| EMA/NVS adaptation | `firmware/esp32_s3/csi_fusion/edge_adaptation.h/.cpp` | `tests/test_csi_fusion.py` |
| Python reference mirror | `firmware/esp32_s3/csi_fusion/python_reference/csi_fusion_ref.py` | offline pytest, ruff, mypy |
| Watchdog parity | `CSI_WATCHDOG_TIMEOUT_MS = 1000` | code + live bench TODO below |
| Wi-Fi learning loop (label collection, train, gate, drift, retrain) | `firmware/esp32_s3/csi_fusion/edge_adaptation.h/.cpp` (`WifiLabelLearner`), `firmware/esp32_s3/csi_fusion/python_reference/csi_learning_ref.py` | `tests/test_csi_learning.py`, `firmware/tests/test_csi_learning.cpp` |

## Supervised Wi-Fi learning loop (generated-data verified)

The wristband (walking/sitting/standing/still) and the bed sensor
(in_bed/left_bed/restless) supervise a Wi-Fi CSI activity model. The loop is:

1. **Match clocks.** Per-source median offset from paired sync beacons
   (`estimate_clock_offset_ms`); a 250 ms guard band drops boundary windows.
   Unaligned sources, ambiguous overlaps, and source/label mismatches never train.
2. **Collect labels.** CSI windows whose edge-clock center falls inside exactly
   one aligned label span become labeled samples (bounded 32 per class).
3. **Train.** Per-class L2-normalized centroids, minimum 8 samples per class;
   mirrors `WifiLabelLearner::train()` in `edge_adaptation.cpp`.
4. **Test on unseen days.** The holdout day must never appear in training; the
   candidate is adopted only if accuracy >= 0.85 and every class recall >= 0.60.
   A failed gate keeps the previously adopted model.
5. **Watch for change.** A 64-sample rolling correctness window flags drift when
   accuracy < 0.70 over >= 24 samples, triggering retraining through the same
   unseen-day gate.
6. **Stay advisory.** Similarity < 0.55 or margin < 0.10 answers "unknown".
   Disagreement with the bed sensor only requests the band again and may add an
   extra check (`apply_wifi_assist`); it never cancels, delays, or lowers a
   P1/P2 alert, bed-exit timer, or fusion state.

## Remaining bench validation (physical ESP32-S3 N16R8)

- Measure 50–100 Hz CSI beacon jitter and tune the Hampel/bandpass filter windows on real traffic.
- Capture real fan/AC multipath and verify `ENV_NOISE_FILTERED` does not mask a floor fall.
- Run a live Core 0 CSI-callback stall test to prove the 1 s watchdog never blocks Core 1 pillow
  audio or the SIM7600 offline path.
