# ESP32-S3 bench test guide

This file is for the team that has the real ESP32-S3 board. It is a checklist, not a claim.
The firmware is reference code for Arbor Guardian Version 1. It has not been tested on hardware yet.

## 1. Wiring

Use these pins on the ESP32-S3 DevKitC-1:

| Part | Pin |
| --- | --- |
| Under-mattress force strip (FSR-406) | GPIO5 |
| Piezo (restlessness) | GPIO4 |
| DHT22 temperature and humidity | GPIO8 |
| Privacy switch | GPIO9 |
| Status LED | GPIO10 |

The force strip has a resistor of about 1 MOhm in parallel with it at the far end. An empty bed
gives a small non-zero reading. A broken or pulled-out wire gives almost zero. Almost zero is
reported as `null`, never as "out of bed".

## 2. Secrets

Copy the example:

```sh
cp firmware/esp32s3_bedroom_node/include/secrets.example.h \
   firmware/esp32s3_bedroom_node/include/secrets.h
```

Fill in the Wi-Fi name, the Wi-Fi password, and the gateway address in `secrets.h`.
`secrets.h` is ignored by git. Never commit it.

## 3. Flash

```sh
pio run -d firmware/esp32s3_bedroom_node -t upload
```

Open the serial monitor at 115200 baud. On first start the board prints its public key:

```text
EDGE PUBLIC KEY:
-----BEGIN PUBLIC KEY-----
...
-----END PUBLIC KEY-----
```

The private key stays on the board in flash. It is never printed.

## 4. Calibrate

With the serial monitor open, type `calibrate` and press Enter. Follow the two prompts:

1. Clear the bed, then send `ok`. The board measures the empty reading.
2. Lie in bed normally, then send `ok`. The board measures the occupied reading.

The two limits are saved in flash. Turn over in bed for less than 3 seconds and the state will not
change.

## 5. Add the public key to the registry

Copy the printed public key into the device's entry. In `device_registry.json` it is the
`public_key_pem` field for `esp32s3-dhaka-bed-001`. The fields `patient_id`, `tenant_id` and
`telemetry_origin` must also match that entry. Restart the ingestion service after changing the
file.

If the deployment uses the PostgreSQL `device_registry` table instead, put the same PEM text there.

## 6. Bench checks

Save the serial log for each check, and a short video in `docs/evidence/`.

| # | Do this | Expect at the gateway |
| --- | --- | --- |
| 1 | Press the force strip like a person in bed | `bed_present: true` |
| 2 | Release the strip | `bed_present: false` after 3 seconds |
| 3 | Pull out the strip's wire | `bed_present: null`, and no absence alert |
| 4 | Turn the privacy switch on | No routine sensor values are sent |
| 5 | Restart the board | `seq_no` continues upward |
| 6 | Turn off the internet, keep Wi-Fi on | The gateway still receives messages |

The team will save the serial log and a short video in `docs/evidence/`.
