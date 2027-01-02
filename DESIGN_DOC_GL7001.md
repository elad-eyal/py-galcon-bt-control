# GL7001 Support Design (working document — removed before product release)

## Goal

Add support for the Galcon **GL7001A** single-zone Bluetooth irrigation
controller to this repository while preserving existing **GL6100** behavior.

This is a working design document. It will be removed before the product is
released; `GL7001_BLUETOOTH_PROTOCOL.md` (protocol reference only) is kept.

## Constraints

- GL6100 and GL7001 are separate device models. The model is chosen once
  (config/CLI flag); there is **no changing device models on the fly**.
- Default model remains `gl6100`; existing GL6100 behavior is unchanged.
- GL7001 is **one zone**, exposed as **zone 1**. Zones 2–4 are not supported
  and are not delivered.
- GL7001 hardware does **not support seasonal adjustment**. The app still
  exposes seasonal adjustment for GL7001, but as **always 100%, read-only**.
- Every MQTT topic/message the app supports should be exposed in GL7001 mode
  as well (zone 1 only, seasonal read-only at 100%).

## Protocol modules (new files)

For completeness and ease of maintenance, split the model-specific protocol
logic into two pure modules:

- `gl6100_protocol.py` — GL6100 UUIDs, frame builders, status/schedule
  decoders (extracted from `control_galcon.py` without behavior change).
- `gl7001_protocol.py` — GL7001 UUIDs, frame builders, status/program
  decoders (from `GL7001_BLUETOOTH_PROTOCOL.md`).

Keep `LocalBleBackend` / `EsphomeBleBackend` transport-only. Add a small
model-based dispatcher so `control_galcon.py` / `galcon_mqtt.py` / GUI / tray
use the right module for the selected model.

## Feature parity (GL7001 vs GL6100)

| Feature | GL6100 | GL7001 |
|---|---|---|
| Model | gl6100 (default) | gl7001 |
| Zones | 1–4 | zone 1 only (zones 2–4 not delivered) |
| BLE profile | `20900100-bdee-…` | `e868xxxx-9c4b-11e4-b5f7-0002a5d5c51b` |
| Status frame | 20-byte `20900102` | 7-byte `e8680102` |
| Valve open/close | 20-byte `20900103` | 7-byte `e8680103` |
| Wake / session | `02 00` to `20900106` | `01 02` to `e8680201` |
| Program | 4 zone records via `20900101` + selector | 1 record via `e8680101`, no selector |
| Seasonal adjustment | supported, writable | **always 100%, read-only** |
| Rain off | supported | supported (7-byte set/cancel) |
| Lock | not in current implementation | supported (`e8680103`, status byte 6) |
| Time sync | `20900104` | `e8680203` (weekday Sunday=0) |

## MQTT topics table

Every topic the app supports is exposed in GL7001 mode. Zone 2–4 topics are
not delivered for GL7001; zone 1 is the default/only zone. Seasonal adjustment
is always `100`, read-only for GL7001.

| MQTT topic (prefix = `galcon_<model>`) | Direction | GL6100 handling | GL7001 handling |
|---|---|---|---|
| `availability` | pub | online/offline | online/offline |
| `status` | pub | idle/running from status | idle/running from `e8680102` |
| `active_zone` | pub | active zone id | `1` if open else `0` |
| `active_zones` | pub | e.g. `[1]` | `[1]` or `[]` |
| `last_update` | pub | timestamp | timestamp |
| `ble` | pub | BLE state | BLE state |
| `refresh` | sub/pub | trigger status/program refresh | trigger status/program refresh |
| `zone/1/set` | sub | ON/OFF/OPEN:n/CLOSE zone 1 | same, via `e8680103` |
| `zone/1/state` | pub | ON/OFF | ON/OFF |
| `zone/1/remaining` | pub | seconds remaining | seconds remaining |
| `zone/1/manual_duration/set` | sub | set manual duration minutes | set manual duration minutes |
| `zone/1/manual_duration` | pub | current manual duration | current manual duration |
| `zone/1/program` | pub | weekly/cyclic/off | weekly/cyclic/off |
| `zone/1/program/details` | pub | full program JSON | full program JSON (zone 1 record) |
| `zone/1/program/duration` | pub | duration minutes | duration minutes |
| `zone/1/program/next_run` | pub | next run timestamp | next run timestamp (weekly/cyclic) |
| `zone/1/program/set` | sub | JSON schedule edit | JSON schedule edit → `e8680101` |
| `zone/1/program/commit` | pub/press | apply pending program changes | apply pending program changes |
| `zone/1/program/discard` | pub/press | discard pending program changes | discard pending program changes |
| `zone/1/program/pending` | pub | ON while staged edits await commit | ON while staged edits await commit |
| `zone/1/program/pending/duration` | pub | pending duration | pending duration |
| `zone/1/program/pending/duration/set` | sub | stage duration change | stage duration change |
| `zone/1/program/pending/day/<slug>` | pub | pending weekday ON/OFF | pending weekday ON/OFF |
| `zone/1/program/pending/day/<slug>/set` | sub | stage weekday change | stage weekday change |
| `zone/1/program/pending/window/<n>/enabled` | pub | pending window enabled | pending window enabled (n=1..4) |
| `zone/1/program/pending/window/<n>/enabled/set` | sub | stage window enable | stage window enable (n=1..4) |
| `zone/1/program/pending/window/<n>/hour` | pub | pending window hour | pending window hour (n=1..4) |
| `zone/1/program/pending/window/<n>/hour/set` | sub | stage window hour | stage window hour (n=1..4) |
| `zone/1/program/pending/window/<n>/minute` | pub | pending window minute | pending window minute (n=1..4) |
| `zone/1/program/pending/window/<n>/minute/set` | sub | stage window minute | stage window minute (n=1..4) |
| `zone/2..4/*` | pub/sub | zones 2–4 | **not delivered** |
| `device/seasonal` | pub | current percent | **always `100`, read-only** |
| `device/seasonal/enabled` | pub | ON/OFF | **always `OFF`, read-only** |
| `device/seasonal/set` | sub | stage seasonal % | **ignored/logged** (read-only) |
| `device/seasonal/enabled/set` | sub | OFF stages 100% | **ignored/logged** (read-only) |
| `device/rainoff` | pub | rain-off days | rain-off days (byte 6) |
| `device/rainoff/set` | sub | set rain-off days | set rain-off days via `e8680103` |
| `device/program/pending` | pub | ON while device settings pending | ON while rain-off pending |
| `device/program/commit` | pub/press | apply seasonal + rain-off | apply rain-off only |
| `device/program/discard` | pub/press | discard device settings | discard rain-off pending |
| `battery/raw` | pub | raw ADC counts | **not available** (omit) |
| `battery/low` | pub | ON/OFF from ADC threshold | ON/OFF from `byte0 & 0x04` |
| `battery/input_voltage` | pub | 9V/18V class | **not available** (omit) |
| `battery/details` | pub | diagnostic JSON | **not available** (omit) |
| `device/valve_count` | pub | 4 (read-only) | 1 (read-only) |
| `device/supply_type` | pub | DC/AC | **not available** (omit) |
| `device/firmware_version` | pub | status byte 14 | **not available** (omit) |
| `device/signal_strength` | pub | dBm | **not available** (omit) |
| `device/sensor_wet` | pub | ON/OFF | **not available** (omit) |
| `device/master_open` | pub | ON/OFF | **not available** (omit) |
| `device/fertilizer` | pub | ON/OFF | **not available** (omit) |
| `device/ac_present` | pub | ON/OFF | **not available** (omit) |

Notes:

- GL7001 publishes zone 1 only. No `zone/2`, `zone/3`, `zone/4` topics.
- `device/seasonal` is published as `100` and `device/seasonal/enabled` as
  `OFF`, both read-only. `device/seasonal/set` and
  `device/seasonal/enabled/set` are accepted on the wire but ignored with a
  clear log message ("GL7001 does not support seasonal adjustment"); they never
  stage a pending change.
- GL7001 omits the GL6100-only diagnostic sensors (raw battery ADC, input
  voltage, valve count, supply type, firmware, signal strength, accessory
  flags) because the 7-byte status has no such fields. `battery/low` is the
  exception and is exposed from `status byte0 bit 0x04`.
- Rain off remains fully supported for GL7001 via the 7-byte `e8680103`
  set/cancel frames; `device/program/commit` applies rain-off only.

## Configuration

- `galcon_mqtt.example.json` stays GL6100 (`"prefix": "galcon_gl6100"`, no
  `model` field added). Existing GL6100 configs keep working unchanged.
- Add an optional `model` setting (`gl6100` default) to config/CLI. When
  `model` is `gl7001`, the GL7001 code path and zone-1-only topic layout are
  used. No runtime model switching.

## Implementation order (simple commits)

1. Docs: `GL7001_BLUETOOTH_PROTOCOL.md` (done) + this design doc.
2. `gl6100_protocol.py`: extract GL6100 constants/frame builders/decoders from
   `control_galcon.py`, re-exporting old names so behavior is unchanged.
3. `gl7001_protocol.py`: GL7001 constants/frame builders/decoders (pure).
4. Add `model` setting (default `gl6100`) to config and CLI; no behavior
   change for existing configs.
5. `control_galcon.py`: dispatch on model; GL7001 uses new module for
   status/open/close/program/rain-off.
6. `galcon_mqtt.py`: model-aware topic layout (zone 1 only, seasonal read-only
   at 100) for GL7001.
7. GUI/tray: model selector; zone-1-only and no seasonal controls for GL7001.
8. Tests: unit tests for both protocol modules.
9. Remove this design doc before product release.

## Definition of done

- GL6100 regression: unchanged (default model `gl6100`, example.json untouched).
- GL7001: discover/connect, read status, open/close timed, read/write weekly
  and cyclic program, set/cancel rain off, zone-1-only MQTT/GUI controls,
  seasonal read-only at 100%.
- `GL7001_BLUETOOTH_PROTOCOL.md` kept; this design doc removed before release.
