# Galcon GL7001A protocol notes

Reverse-engineered protocol reference for the Galcon **GL7001A** single-zone
Bluetooth irrigation controller, recorded so support code can be rebuilt from
this document alone. This file describes the device; it does not change any
bridge code.

Validation basis: live device (advertised name `GL7001A--CF290B2`, MAC
`B2:90:F2:5C:01:70`) reached through an ESPHome Bluetooth proxy
(`athom-smart-plug-v3-8e0e04`, ESPHome 2026.11.2) at `10.55.0.81:6053` via
`esphome_ble.py` (`EsphomeBleProxy`). Initial observations date from 2026-12-05;
protocol and schedule read/write/execution were validated end-to-end on
2027-01-01 (see section 13, Validation log), cross-checked against public
reverse-engineering projects for the same `e868…` profile family (see
[Sources and credits](#sources-and-credits)).

Confidence labels used below:

- **Observed** — read, written, or exercised on this GL7001A unit.
- **Reference** — taken from the public implementations named in credits
  (some explicitly tested on real GL7001A hardware by their authors); not
  necessarily re-tested live here.
- **Hypothesis** — plausible interpretation, not proven.
- **Unknown** — not identified; do not write to these characteristics blindly.

## 1. Identity and discovery

- The GL7001A is a **single-zone** controller. There is no per-zone schedule
  selection or zone number in its frames (unlike the 4-zone GL6100). Map it to
  zone 1 at the application/bridge layer.
- It uses the vendor UUID family **`e868xxxx-9c4b-11e4-b5f7-0002a5d5c51b`**
  (services `e8680100`, `e8680200`, `e8680300`, `e8680400`). It does **not**
  expose the GL6100's `20900100-bdee-…` service; GL6100 client code cannot talk
  to it without a protocol-specific backend.
- Advertised complete local name on this unit: `GL7001A--CF290B2` (AD type
  `0x09`, with trailing NUL padding; general pattern observed in references:
  `GL7001A--` + 7 hex characters). Reported BLE address type is `0` (public);
  connecting with address type 0 works. (Reference note: other `e868` units
  such as some 9001BT units can use random addresses; handle address type from
  discovery rather than hard-coding.)
- Raw advertisement captured live on this unit (2027-01-01 13:14, RSSI
  `-75 dBm`, address type `0`):
  `02 01 06` (Flags `0x06` = LE General Discoverable + BR/EDR not supported),
  `12 09` + `47 4c 37 30 30 31 41 2d 2d 43 46 32 39 30 42 32 00` (AD type
  `0x09` Complete Local Name = 16 ASCII chars `GL7001A--CF290B2` + trailing
  `00` NUL), `05 12 06 00 50 00` (AD type `0x12` Slave Connection Interval
  Range: min `0x0006` = 7.5 ms, max `0x0050` = 100 ms), `02 0a 08` (AD type
  `0x0a` Tx Power Level = `+8 dBm`).
  **No 128-bit service UUID is present in this unit's advertisement payload.**
  (`ronshapiro` filters his device on advertised `e8680100` service UUID — do
  not rely on an advertised service UUID for GL7001A discovery; match MAC or
  name prefix `GL7001A`.)
- Standard Device Name characteristic (`00002a00`) reads `Galcon`.
- Discovery by MAC address is recommended. Name matching for the GL6100
  (`gl6100` substring in `control_galcon.py`/`esphome_ble.py` callers) does
  **not** match `GL7001A--…`.

## 1.1 GL6100 (existing) vs GL7001A (this unit) — key differences

This table summarizes the protocol delta; no bridge code was changed as part
of the protocol study.

| Area | GL6100 (supported today, `GL6100_BLUETOOTH_PROTOCOL.md` / `control_galcon.py`) | GL7001A observed (`GL7001A--CF290B2`, this unit) |
| --- | --- | --- |
| Product shape | 4-zone DC4 Bluetooth irrigation controller (zones 1–4). | Single-zone Bluetooth controller. No zone IDs in frames. |
| BLE profile | Service `20900100-bdee-493a-aa74-a8137c9d43f0`, chars `20900101`–`20900106` (20-byte status/control/program frames). | Vendor family `e868xxxx-9c4b-11e4-b5f7-0002a5d5c51b` (`e86801/02/03/04` services). Status/control are 7 bytes; program is 20 bytes. |
| Discovery name | Advertises `GL6100…`; code matches `gl6100`. | Advertises `GL7001A--CF290B2` (NUL-padded). `gl6100` name hint does not match. |
| Session / wake | No session login. Write `02 00` (2 bytes) to `20900106` before status polls and to wake stale status. Never send `01 02` to `20900101` (program write pipe — overwrites program bytes). | Write to `e8680201` (write-only). Both `FF` (1 byte) and `01 02` (2 bytes) work. `01 02` is the session refresh used by GL7001A-specific tools before status/program/clock reads and saves. Status reads on a fresh connection **before** the first `e8680201` write are unreliable (stale cached bytes or all zeros). |
| Pre-auth reads | N/A (poll `20900106` required for fresh status). | On a fresh connection before any `e8680201` write: program `e8680101` **reads live and correctly** every time; status `e8680102`, timestamp `e8680202`, and command register `e8680103` are **unreliable pre-poke** — they returned last-poke cached values in some sessions (even ~73 s later) and all zeros (`00…00`) in others (including only ~39 s after a prior session's last poke, and after >6 min idle). Never trust pre-poke status, command register, or clock — always poke `01 02` first and re-read (sections 5, 8, 13). |
| Status source | `20900102` (20 bytes) after `02 00` to `20900106`. `byte0 == 0xff` idle; `0xf0–0xf3` single zone; packed nibbles for two zones. Remaining **minutes/seconds** in bytes 2–3 (or 5–6 for second zone). | `e8680102` (7 bytes). `byte0` `0x58` = closed/idle, `0x59` = open (bit0 = valve open). `byte1` = manual flag (`0x01` manual BLE run, `0x00` scheduled program run). Bytes 2–4 = remaining **hours, minutes, seconds**. `byte5` ≈ battery percent (`0x47` = 71 here). `byte6` = normal (`0x00`) / lock (`0xff`) / Rain Off remaining days (`0x01`–`N`). High nibble is `0x50`, not `0x90` (do not apply 9001's `byte0 & 0xf0 == 0x90` mask). |
| Valve control | Write 20-byte frame to `20900103`: open `00 (80\|zone) 00 hh mm ss 00…`, close `<zone> 00…`. Per zone. | Write **7-byte** frame to `e8680103`: default open `00 01 00 00 00 00 00`, timed open `00 03 00 hh mm ss 00`, close `01 00 00 00 00 00 00`. Single zone. Readback returns the last command frame (command register), not a live state mirror. |
| Lock | No lock command. | Lock `00 00 01 00 00 00 ff`, unlock `00 00 02 00 00 00 00` on `e8680103`; status `byte6` = `0xff` / `0x00`. Lock shares `byte6` with Rain Off and shares its release frame with Rain Off cancel. |
| Rain Off | 20-byte command `00 00 01 00 00 00 <days> 00…` to `20900103` (`byte2=0x01`, days in byte6); days read from status `byte12` (`0` = none). Clear uses `byte2=0x01, byte6=0x00`. No lock field in byte 6. | **Live-verified on GL7001A:** set N days = write 7-byte `00 00 01 00 00 00 <N>` to `e8680103`; cancel = write `00 00 02 00 00 00 00` (byte2 `0x02`, same frame as unlock!) to `e8680103`. Read days from status `e8680102` **byte 6** (`0x00` = none, `1..N` = days, **`0xff` = locked — never report as 255 days**). Scheduled runs are skipped during Rain Off and the timer counts down autonomously (app shows an "Until date" day picker; 1-day indicator clears at local midnight — Reference `homebridge`). All verified from idle/unpaused state; valve stays closed (`58 00 00 00 00 47 <N>`). |
| Seasonal adjustment | 20-byte command `00 00 02 00 00 00 00 <pct> …` to `20900103` (`byte2=0x02`, `pct` in byte 7; `galcon_mqtt.py` accepts 0–250% in 10% steps, `100` = disabled/default); percent echoed in status byte 16. | **NOT SUPPORTED on GL7001A — model does not have this feature at all** (confirmed fact by owner, 2027-01-01; also absent from GL7001A-specific `homebridge-galcon-garden`). Not an un-discovered opcode — **do not search for or probe a seasonal command**. Consistent with all live evidence: 7-byte status has no seasonal byte, `e8680103` `byte2=0x02` is **release (unlock / cancel Rain Off)** (`00 00 02 00 00 00 00`), and program bytes `16–19` stay `00`. **Prefix collision warning:** GL6100's 20-byte seasonal frame begins `00 00 02 00 00 00 00` — that 7-byte prefix on `e8680103` is unlock/cancel-Rain-Off, never seasonal. |
| Battery / diagnostics | 20-byte status with raw ADC battery bytes 10–11, input class, sensor/master/fertilizer/AC flags, valve count, firmware byte, RSSI byte. | 7-byte status only. `byte0` bit2 (`0x04`) low-battery flag (Reference `alutov`, maps to 0%/100%); `byte5` battery percent candidate (`71` observed). RSSI from BLE discovery. No sensor/master/fertilizer/supply/firmware fields identified. |
| Time sync | `20900104` 8-byte `[century][year][month][day][hour][minute][second][weekday]`. | `e8680203` (write-only) 8-byte frame, same field positions, raw binary (not BCD). Weekday byte 7 uses **Sunday=0** (`0`=Sun … `6`=Sat). Device clock readback on `e8680202` (section 8). |
| PIN | `20900105` 4-byte register used as application credential / enrollment PIN. | `e8680401`: write 4 raw digit bytes (`0–9` each) -> controller **displays** the PIN. Read returns 8 zero bytes. Not a session credential; `01 02` alone authorizes session operations without a PIN write. |
| Schedule/programming | **4 separate zone records** on `20900101` (20 bytes each), selected via `20900106` `01 <zone>` (byte0 = zone ID must echo). Duration h/m at bytes **1–2**. Weekday mask at byte **4** with bit7 `0x80` = Cyclic flag (`0x00` = weekly with no days). **3** confirmed start windows at bytes **5–10** (`11–12` fixed internal). Cyclic offset byte 13 = `0x80 + delay_days`, cadence byte 14 = `0xc0 + days`. Strict transition consistency: controller **silently rejects** Cyclic→Weekly writes whose bytes 11–14 are not reset to `ff 00 80 00`. | **Single active record** on `e8680101` (20 bytes), no selector, byte0 = duration **hours** (not zone). Duration h/m at bytes **0–1**. Weekday mask at byte **2** with **no `0x80` flag**: `0x00` = Cyclic mode, `0x01–0x7f` = Weekly days. **4** `(h, m)` start windows at bytes **3–10**. Plain Cyclic fields at bytes **11–15** (`11` = Start-in days, `12` = interval days, `13` = interval hours, `14` = start hour, `15` = start minute). **No strict transition rejection observed:** firmware stored even Weekly records with non-zero Cyclic extension bytes byte-exactly. Section 9. |
| Schedule execution | Zones run their stored programs autonomously. | Runs its single stored program autonomously with **BLE completely disconnected** (validated live for Weekly on-time start, countdown, and auto-close at expiry, and for Cyclic — see 9.6 and 9.9). No "always-on BLE connection" needed. |
| Notifications | `20900101` / `20900102` notify and are relied on in practice. | `e8680102`/`0202`/`0302`/`0402` advertise Notify (props `0x12`), but **no notifications were observed** on this unit via ESPHome proxy across open/close/lock/program changes. Active polling (with `e8680201` refresh) is the reliable path; `homebridge-galcon-garden` and `alutov` also actively read/poll status. |

## 2. GATT map (observed)

UUID base for vendor services/characteristics:
`e868<sscc>-9c4b-11e4-b5f7-0002a5d5c51b` (e.g. `e8680101-9c4b-11e4-b5f7-0002a5d5c51b`).
Handles below were observed on this unit and match across reconnects; code
must discover characteristics by UUID, not hard-code handles.

Property bits (from GATT declaration / reference `PROFILE` table, where R=2,
WWR=4, W=8, N=16): `14` = Read + Write-without-response + Write, `18` = Read +
Notify, `12` = Write-without-response + Write.

| Service | Characteristic | Handle | Properties | Size (read/write) | Role |
| --- | --- | --- | --- | --- | --- |
| `00001801` | `00002a05` | 3 | indicate | - | Service Changed (standard) |
| `00001800` | `00002a00` | 7 | read/write | 6 | Device Name = `Galcon` |
| `00001800` | `00002a01` | 9 | read/write | 2 | Appearance (`00 00`) |
| `00001800` | `00002a04` | 11 | read | 8 | PPCP (`ff ff ff ff 00 00 ff ff`) |
| `e8680100` | `e8680101` | 14 | 14 (R/W/WWR) | 20 | **Active program record** (section 9) |
| `e8680100` | `e8680102` | 16 | 18 (R/N) | 7 | Runtime status (section 5) |
| `e8680100` | `e8680103` | 19 | 14 (R/W/WWR) | 7 | Valve, lock, and Rain Off commands; readback = last command (section 6) |
| `e8680200` | `e8680201` | 27 | 12 (W/WWR) | write | Session refresh / auth / wake poke (section 3.1) |
| `e8680200` | `e8680202` | 29 | 18 (R/N) | 8 | Device-clock time readback (section 8) |
| `e8680200` | `e8680203` | 32 | 12 (W/WWR) | write | Date/time sync (section 4) |
| `e8680300` | `e8680301` | 40 | 12 (W/WWR) | write | **Unknown** — never written (section 10) |
| `e8680300` | `e8680302` | 42 | 18 (R/N) | 20 | **Unknown** — always 20 zero bytes (section 10) |
| `e8680400` | `e8680401` | 53 | 14 (R/W/WWR) | 8 read / 4 write | PIN display (section 7) |
| `e8680400` | `e8680402` | 55 | 18 (R/N) | 6 | **Unknown** — always 6 zero bytes (section 10) |

Service `03` and `e8680402` are not referenced by any of the public `e868`
integrations surveyed (`alutov`, `suborb`/`sujeom`, `finassaf`, `ronshapiro`,
`sr01`, `eladhay`). `eladhay/homebridge-galcon-garden` explicitly decodes the
same profile and uses only `0101`, `0102`, `0103`, and `0201` for program,
status, and control.

## 3. Session sequence (status, valve, lock, Rain Off)

A minimal session that works reliably on this unit via `esphome_ble.py`:

1. Connect (`client = proxy.create_client(device, ...)` then
   `await client.connect()` — populates GATT characteristics by UUID).
   Do **not** call `proxy.api.bluetooth_gatt_get_services` a second time.
2. **Session refresh / wake:** write `01 02` (`response=True`) to `e8680201`
   (`FF` also works for valve/status sessions). Wait ~1.0–1.2 s settle.
3. Optionally sync device clock via `e8680203` (section 4) so device-local
   time and weekday match the garden's local timezone (important for
   schedules — section 9).
4. Read status from `e8680102`. For repeated polls, re-write `e8680201`
   before reading (or before reading after a command); without a refresh
   after a command, status reads can return cached/stale data.
5. Send valve/lock/Rain Off commands to `e8680103` with `response=True`.
6. **Poll status until the expected state appears.** Status can lag a valve
   command by a few seconds: poll every ~1.5–2 s (doing an `e8680201` poke and
   ~0.8–1.2 s settle before each read) until `byte0` / `byte1` match
   expectations and the countdown advances as expected.
7. Disconnect cleanly (`await client.disconnect()`). Disconnecting does
   **not** stop scheduled programs or a running manual countdown — the timer
   continues autonomously (verified live across multi-minute disconnects).

Notifications on `e8680102`/`e8680202`/`e8680302`/`e8680402` were subscribed
during validation, but **no notifications were observed** across lock,
unlock, open, close, and scheduled runs. Use active reads.

### 3.1 Session refresh / auth characteristic `e8680201` (write-only)

Payloads observed working on this unit:

| Payload | Source | Live result on GL7001A |
| --- | --- | --- |
| `01 02` (2 bytes) | 9001BT login (`suborb`, `sr01`, `finassaf`), GL7001A session refresh (`homebridge-galcon-garden` `REFRESH`) | Accepted. Status and program reads immediately sensible; required pre-write step for program saves. |
| `ff` (1 byte) | `alutov` GL9001A gateway (`DEV_TYP 73`) writes `0xff` before polls/commands | Accepted. Status reads immediately sensible. |
| `ff ff` (2 bytes) | `alutov` fallback branch when PassKey ≥ 10000 | Reference only (not written here); payload content appears to act as a generic wake/auth poke. |

`ronshapiro` also performs the "login" as: write 4 PIN digit bytes to
`e8680401`, then write `01 02` to `e8680201`. On this unit `01 02` **alone**
suffices for status, valve, lock, Rain Off, and program writes — the PIN write is not
required for session auth.

**Recommended for rebuild code:** write `01 02` to `e8680201` (`response=True`)
at the start of every session/transaction and allow ~1.0–1.2 s settle before
reads or critical writes. Program saves specifically must use `01 02` (section
9.8), matching the verified GL7001A save sequence.

## 4. Date/time sync `e8680203` (write-only)

8-byte frame, **raw binary integers (not BCD)**:

| Byte | Meaning | Formula / example (2027-01-01 13:05:09, Friday) |
| --- | --- | --- |
| 0 | Century/100 offset: `year // 100` (`tm_year / 100 + 19` in C for 2000s) | `20` (`0x14`) |
| 1 | Year within century: `year % 100` | `27` (`0x1b`, **not** BCD `0x27`) |
| 2 | Month (1–12) | `1` (`0x01`) |
| 3 | Day of month (1–31) | `1` (`0x01`) |
| 4 | Hour (0–23) | `13` (`0x0d`) |
| 5 | Minute (0–59) | `5` (`0x05`) |
| 6 | Second (0–59) | `9` (`0x09`) |
| 7 | Weekday, **Sunday = 0** (`tm_wday`: Sun=0 … Sat=6) | `5` (`0x05`, Friday) |

Example accepted frame for 2026-12-05 18:32:02 (Saturday): `14 1a 0c 05 12 20 02 06`.

Write with `response=True` to `e8680203` after an `e8680201` auth poke (the
`alutov` reference queues `FF` to `e8680201` immediately before the 8-byte
`e8680203` write).

Weekday byte 7 convention is **Sunday=0**, confirmed on this unit:
- On Friday 2027-01-01, `e8680202` readback byte 7 was `05`.
- A Weekly program with weekday mask byte2 `0x20` (bit5 = Friday under
  bit0=Sunday) executed autonomously on that Friday at 13:06 device time
  (section 13, Test B2a).
- Reference `alutov` also emits `tm_wday` (Sunday=0) by default. Its optional
  `bLtemp == 1` branch computes `(tm_wday - 1) & 7` clamped to 6 (which maps
  Sunday to 6) — avoid that branch; use `tm_wday` (Sunday=0).

Timezone note: `e8680203` sets the device clock fields directly; it carries no
timezone/UTC offset. The timer fires schedules according to this device-local
clock (validated: scheduled runs started at `HH:MM:00` of the `e8680202` clock,
not the host's wall clock — the device clock was ~11–12 s behind the test
container's clock and still fired at device-clock `HH:MM:00`). A rebuild must
sync `e8680203` to garden local time (and keep weekday/date consistent with
it) before relying on weekday/cyclic schedules.

## 5. Runtime status `e8680102` (read/notify, 7 bytes)

Always read after an `e8680201` session poke (`01 02`) and ~1.2 s settle.
On a fresh connection **before any `0201` write on that connection**,
`e8680102` is **not a reliable live status register**:

- Sometimes it returns a **cached frame from an earlier session's poke**:
  `58 00 00 00 00 47 00` at 13:14:10 (from the ~73 s-earlier poke), and during
  Rain Off `58 00 00 00 00 47 01` at 14:22:34 (~7 s after last poke).
- Sometimes it returns **all zeros** (`00 00 00 00 00 00 00`): early on
  2027-01-01 before that day's first poke, at 14:30:11 after ~6 min 19 s with
  no BLE link, and at **14:30:53 only ~39 s after the previous session's last
  `01 02` poke** (that session also read `e8680202` = `00 00 00 00 00 00 00 00`
  and `e8680103` = `00 00 00 00 00 00 00` pre-poke, then immediately after
  `01 02` read valid status `58 00 00 00 00 47 00` and clock
  `00 00 00 00 0e 1e 2b 05`).

So pre-poke GATT values are uninitialized/stale cache, **not** proof of current
state. An all-zero frame has `byte0 = 0x00` (bit0 = 0) and `byte5 = 0x00` — a
decoder that only checks `byte0 & 1` would misread it as "closed, 0% battery".
Treat a status frame as valid only when its high nibble is `0x50`
(`(byte0 & 0xf0) == 0x50`, i.e. `0x58`/`0x59` plus optional `0x04` low-battery
bit); otherwise poke `01 02`, wait ~1.2 s, and re-read.

| Byte | Meaning | Confidence |
| --- | --- | --- |
| 0 bit0 (`0x01`) | Valve open (1) / closed (0). Idle closed frame starts `0x58`, open frame starts `0x59` (`0x58 \| 1 = 0x59`). | Observed + all references |
| 0 bit2 (`0x04`) | Low-battery flag (1 = low/battery empty; `alutov` reports 0% when set else 100%). | Reference (`alutov` `DEV_TYP 73`) |
| 0 other bits | `0x58` / `0x59` on GL7001A (`0x98` / `0x99` on 9001BT). High nibble `0x50` — do **not** filter with `0x90`. | Observed discrepancy |
| 1 | Manual-operation flag: `0x01` after a manual open over BLE (`00 01 …` / `00 03 …`), `0x00` for a scheduled program run. Clears to `0x00` on close. (`suborb` README: "set if the valve has been opened manually (rather than by an irrigation program)". `homebridge` conservatively labels `(0x59, 0)` an unclassified `countdown` and `(0x59, 1)` `manual`.) | Observed (manual vs scheduled runs) + references |
| 2 | Remaining **hours** (0–23) | Observed (manual 90-min/2-min and scheduled 90-min/2-min countdowns) |
| 3 | Remaining **minutes** (0–59; `60` start-boundary artefact possible on default open) | Observed |
| 4 | Remaining **seconds** (0–59) | Observed |
| 5 | Battery percent candidate: `0x47` = 71 here (`0x46` = 70 also seen in reference samples), `0x3d` = 61 on 9001BT samples. Stable ~71% across open/close/program states during our tests. | Hypothesis (strong circumstantial) |
| 6 | Shared suspension/state byte: `0x00` = normal (unlocked, no Rain Off); `0xff` = **locked**; `1`–`N` (`0x01`–…) = **Rain Off active with N days (remaining)**. Lock and Rain Off share this single status byte. `0x01` (1-day, confirmed twice per session and on a **fresh BLE connection** both pre- and post-poke) and `0x03` (3-day, confirmed on two reads 4 s apart on the same connection) verified live by us via `e8680103` set commands (`58 00 00 00 00 47 01`, `58 00 00 00 00 47 03`); `0x02` (2-day) also seen by `homebridge` in app and private-controller trials. Scheduled runs are skipped while set (Reference `homebridge` acoustic/window trials), valve stays closed, and the timer maintains the countdown on its own without BLE (1-day indicator observed clearing at local midnight, not 24 h after setting — Reference). | Lock `00`/`ff` and Rain Off `01`/`03` set/read **Observed live**; `02` and midnight clear Reference (`homebridge-galcon-garden`) |

Sample frames observed on this unit:

- Closed, unlocked, normal: `58 00 00 00 00 47 00`
- Locked, closed: `58 00 00 00 00 47 ff`
- Rain Off 1 day active, valve closed: `58 00 00 00 00 47 01` (Observed live)
- Rain Off 3 days active, valve closed: `58 00 00 00 00 47 03` (Observed live)
- Manual open, default duration: `59 01 01 0e 3c 47 00` (`0x3c` = 60 s
  boundary carry -> 1 h 15 m 00 s remaining -> default open duration on this
  unit is ~75 minutes; recommend explicit timed opens for exact durations)
- Manual timed 2-minute open, +3 s: `59 01 00 01 39 47 00` (`1 m 57 s` left)
- Scheduled 90-minute Weekly run at 13:01:27 device time (started 13:01:00):
  `59 00 01 1d 21 47 00` (1 h 29 m 33 s left — exact 5400 − 27 s)
- Scheduled 2-minute Weekly run at 13:06:16 device time (started 13:06:00):
  `59 00 00 01 2c 47 00` (1 m 44 s left — exact 120 − 16 s)

Anomaly: a default-duration open's first status read can show seconds = 60
(`… 01 0e 3c …`); with explicit timed opens seconds count down normally.
Treat `seconds == 60` on the first sample as a boundary artefact (allow `<= 60`
in validators for byte 4, or clamp).

For bridge state decoding: first require `(byte0 & 0xf0) == 0x50` (reject
all-zero pre-poke frames by poking `01 02` and re-reading). Then check `byte0`
bit0 for valve open/close, `byte6 == 0xff` specifically for lock, and
`1 <= byte6 <= 0xfe` for Rain Off days remaining
(report `rainoff_days = byte6` in that range, and `0` when `byte6` is `0x00` or
`0xff` — **never report `byte6 == 0xff` as 255 rain-off days**). Do not treat
Rain Off (`byte6` in `1..254`) as a valve lock or an active run, and avoid
writing programs while Rain Off or a run is active unless explicitly intended
(section 9.8). On one fresh connection at 14:22:34 a pre-`01 02` status read
happened to reflect active Rain Off (`58 00 00 00 00 47 01`), but pre-poke
reads are inconsistent (above) — always poke `01 02` before status reads.

## 6. Valve, lock, and Rain Off commands `e8680103` (write/read, 7 bytes)

Write with `response=True` (ATT Write Request `0x12`) to `e8680103` after an
`e8680201` session poke (`01 02` + ~1.2 s settle).

| Byte | Meaning |
| --- | --- |
| 0 | `0x01` = close valve; `0x00` for open/lock/unlock/Rain Off commands |
| 1 | Open mode: `0x01` = open with default duration; `0x03` = open with duration in bytes 3–5 (`0x01 + 0x02`); `0x00` otherwise |
| 2 | Command selector: `0x00` = valve open/close; `0x01` = set lock / Rain Off (parameter in byte 6); `0x02` = release (unlock and/or cancel Rain Off; byte 6 = `0x00`) |
| 3 | Duration hours (only for timed open, byte1 `0x03`) |
| 4 | Duration minutes (only for timed open, byte1 `0x03`; 0–59) |
| 5 | Duration seconds (only for timed open, byte1 `0x03`; usually `00` — `homebridge` and `ronshapiro` send whole-minute durations with byte5 `0`, `alutov` passes seconds through) |
| 6 | Parameter for `byte2 = 0x01`: `0xff` = **lock**, `1..N` = **Rain Off days**; `0x00` for `byte2 = 0x02` release/unlock/cancel and for valve open/close commands |

Payloads validated live on this unit:

- Open, default duration: `00 01 00 00 00 00 00`
- Open, timed 2 minutes: `00 03 00 00 02 00 00` (counted down 1m57s, 1m55s, …)
- Close: `01 00 00 00 00 00 00`
- Lock: `00 00 01 00 00 00 ff` (status `byte6` -> `0xff`)
- Unlock: `00 00 02 00 00 00 00` (status `byte6` -> `0x00`)
- **Set Rain Off for N days: `00 00 01 00 00 00 <N>`** — verified live for
  `N = 1` (`00 00 01 00 00 00 01` -> status `58 00 00 00 00 47 01`) and `N = 3`
  (`00 00 01 00 00 00 03` -> status `58 00 00 00 00 47 03`). Valve stays
  closed, status `byte1` stays `0`, and `e8680101` program bytes are unchanged.
- **Cancel Rain Off: `00 00 02 00 00 00 00`** (same frame as unlock) — status
  `byte6` returns from `1` or `3` to `0x00` within ~1.2 s. Sent **5 times** in
  the 14:22–14:24 session: **3 writes transitioned an active Rain Off to `0`**
  (`byte6` `1 -> 0` twice and `3 -> 0` once; two more explicit set->cancel
  cycles succeeded end-to-end), and the other **2 writes were issued when
  `byte6` was already `0`** (our test helper's preflight auto-cleared a
  non-zero `byte6` with this same frame before the explicit cancel write) —
  both confirmed it is **idempotent** when no Rain Off is active, leaving
  status `58 00 00 00 00 47 00`.

Rain Off details and caveats:

- **Unification of lock, unlock, and Rain Off:** `byte2 = 0x01` writes a
  suspension parameter into status `byte 6` (`0xff` = indefinite lock, `N` =
  N-day Rain Off), and `byte2 = 0x02, byte6 = 0x00` releases it back to `0x00`.
  This also explains why lock and Rain Off cannot be distinguished from each
  other by anything other than `byte6` value, and why `00 00 02 00 00 00 00`
  cancels Rain Off **and** unlocks. Locking (`byte2 = 0x01, byte6 = 0xff`)
  and setting Rain Off (`byte2 = 0x01, byte6 = N`) were each only tested
  starting from `byte6 = 0x00`; precedence when issuing one directly over the
  other without an intervening `byte2 = 0x02` release was not tested — release
  first, verify `byte6 == 0`, then set the desired state.
- Compare GL6100: GL6100's rain-off frame on `20900103` is
  `00 00 01 00 00 00 <days> 00…` (20 bytes, `byte2 = 0x01` rain-off opcode,
  days in byte 6). GL7001A's set frame is the **exact same first 7 bytes**
  (`00 00 01 00 00 00 <days>`) sent to `e8680103`. **Do not** send the 20-byte
  frame to `e8680103` (wrong length — ATT error 13). For clear on GL7001A we
  verified `00 00 02 00 00 00 00` (`byte2 = 0x02`); `00 00 01 00 00 00 00`
  (GL6100's clear prefix with `byte2 = 0x01, days = 0`) was **not tested** and
  is unnecessary.
- **Verified precondition:** our set tests all started from **idle, unlocked,
  non-Rain-Off** status (`58 00 00 00 00 47 00`). Overwriting an existing
  Rain Off count directly (`byte6 = 1` -> `byte6 = 5` without cancelling first)
  was not separately tested — to change N, cancel first (`00 00 02 00 00 00 00`),
  confirm `byte6 == 0`, then set the new N (and verify `byte6 == N` after).
- **Range of N:** `N = 1` and `N = 3` verified live (`N = 2` also seen from
  Galcon BT by `homebridge`). The maximum N accepted by the firmware or shown
  by Galcon BT's day picker was not probed. **Never pass `N = 255` (`0xff`)** —
  that is the lock command.
- **Duration / countdown semantics (Reference + inference):** Galcon BT
  presents Rain Off as a day picker and shows an **Until \<date\>** (no time
  of day) plus a **Cancel Rain Off** button while active (`homebridge`
  `docs/RELEASE.md`). In `homebridge`'s 1-day app-set trial, the status
  indicator stayed `1` across scheduled run times (skipping them) and cleared
  **at local midnight** (<24 h after setting). The controller counts down on
  its own without BLE. Whether status `byte 6` decrements day-by-day (`3 -> 2
  -> 1 -> 0`) at each local midnight during a multi-day pause was not observed
  across midnight here; `byte 6` immediately reflects the `N` you set and
  returns to `0` on cancel. Verify calendar behavior over midnight before
  relying on exact day-boundary timing.
- **Other untested Rain Off interactions:** whether setting Rain Off while a
  valve run is active aborts the current run or only skips future scheduled
  starts, and whether manual BLE open is blocked by firmware during Rain Off
  (note `homebridge` blocks manual start in *its own software* during Rain
  Off — that is not proof of firmware blocking). Keep Rain Off changes to
  idle valve state.

Timed-open construction: `hours, rem = divmod(seconds_total, 3600)`;
`minutes = rem // 60`, `sec = rem % 60`; set `byte1 = 0x03` if any duration
component is non-zero else `0x01`. Observed manual run limit in reference:
`MAX_MANUAL_SECONDS = 10800` (3 hours). `OPEN:<minutes>` in `galcon_mqtt.py`
can be encoded as `divmod(minutes, 60)` into bytes 3–4.

Reading `e8680103` returns the **last command register** (the 7 bytes most
recently written to `e8680103`): after unlock/cancel it reads
`00 00 02 00 00 00 00`, after Rain Off set 3 it read `00 00 01 00 00 00 03`,
after Rain Off set 1 it read `00 00 01 00 00 00 01`; `finassaf` also observed
`00 03 00 00 01 00 00` (`manual(60)`). This fully explains `homebridge`'s
observation of a "retained control field" `00 00 02 00 00 00 00` lingering
after tapping **Cancel Rain Off** in Galcon BT and clearing to
`00 00 00 00 00 00 00` later: Galcon BT's cancel sends `00 00 02 00 00 00 00`
into `e8680103`, and a subsequent other command or timeout overwrites the
echo register. Do **not** use `e8680103` readback as live valve/lock/Rain Off
state — always use `e8680102` (`byte6` for lock/Rain Off).

## 7. PIN display `e8680401`

- Write the 4-digit PIN as **four raw digit bytes** (PIN `7159` ->
  `07 01 05 09`, each digit `0x00`–`0x09`, **not** ASCII and not a packed
  uint16). Accepted on this unit (`alutov` uses `ESP_GATT_WRITE_TYPE_RSP`).
- Reads return **8 zero bytes** before and after writing. The value is shown
  on the controller's display; it is not read back and is **not** a session
  credential (see 3.1: `01 02` alone authenticates sessions).
- Distinct from GL6100's `20900105` 4-byte PIN used for application-level
  authentication.

## 8. Device-clock characteristic `e8680202` (read/notify, 8 bytes)

**Verified snapshot semantics (Test C0, 2027-01-01 13:14): `e8680202` is
latched on `e8680201` writes, not a free-running clock register.**

| Byte | Meaning on GL7001A |
| --- | --- |
| 0–3 | `00 00 00 00` in every sample read on this unit (the `0203` write takes Y/M/D at 0–3, but `0202` readback leaves 0–3 zero) |
| 4 | Device local hour (`0–23`, raw binary) |
| 5 | Device local minute (`0–59`, raw binary) |
| 6 | Device local second (`0–59`, raw binary) |
| 7 | Weekday, **Sunday = 0** (`0`=Sun … `5`=Fri … `6`=Sat; `tm_wday`) |

Live evidence from Test C0:
1. Fresh connection at wall `13:14:10.85`, **before any `0201` write on this
   connection**: `e8680202` read `00 00 00 00 0d 0c 2f 05` = `13:12:47`, wd `5`
   — the timestamp from the previous session's last `01 02` poke (~87 s
   earlier), not current time (`13:14:10` wall, ~`13:14:00` device).
2. Wrote `01 02` to `e8680201` (ack at wall `13:14:11.07`); immediate read
   `ts1` returned `00 00 00 00 0d 0e 01 05` = `13:14:01` — updated to current
   device RTC (`13:14:01` vs wall `13:14:11` -> device clock ~10 s behind wall).
3. Slept 6.5 s **without any `0201` write** and read `ts2` at wall `13:14:17.7`:
   still `00 00 00 00 0d 0e 01 05` (`13:14:01`, `delta_sod = 0`).
4. Read `e8680102` status (no `0201` write) and read `ts3`: still
   `13:14:01`. Reading status does not refresh `e8680202` either.

Practical use:
- To read the current device clock, **write `e8680201` (`01 02` or `FF`) first,
  then read `e8680202`** (a short ~0.2–1.0 s settle is fine; `ts1` above was
  already fresh 0.15 s after the `01 02` ACK).
- Between pokes, current device time ≈ latched `(hh:mm:ss)` + elapsed wall time
  since the poke. Never treat a bare `e8680202` read on a new connection as
  current time without poking `e8680201` first.

## 9. Schedule / active program `e8680101` (read/write, 20 bytes)

**Schedule read and edit are SOLVED and validated live on this GL7001A** —
both storage/readback/persistence and real autonomous execution of written
programs with BLE disconnected.

`e8680101` holds the controller's **active 20-byte program record**:

- Read/write 20 bytes, raw binary (never BCD).
- No zone selector is needed (single zone); byte 0 is **duration hours**, not a
  zone number.
- Read works even before the session's first `e8680201` auth write and matches
  post-refresh reads.
- Writing a complete 20-byte record with Write Request (`response=True`)
  replaces the active program. The timer stored every test frame **byte-exactly**
  (no field normalization and no rejection of inconsistent mode-extension
  bytes) and executed a written Weekly program at its programmed time for its
  programmed duration while BLE was disconnected.

### 9.1 Record layout (20 bytes, indices 0–19)

| Byte(s) | Weekly mode (`byte2 != 0`) | Cyclic mode (`byte2 == 0`) | Confidence |
| --- | --- | --- | --- |
| 0 | Duration hours = `duration_minutes // 60` (raw `0–23`) | Same | Observed (execution-tested for `0` and `1`) |
| 1 | Duration minutes = `duration_minutes % 60` (`0–59`) | Same | Observed (execution-tested) |
| 2 | Weekday mask `0x01`–`0x7f` (bit0=Sun … bit6=Sat; bit7 always `0`) | `0x00` — this zero **is** the Cyclic mode marker (there is no `0x80` flag) | Observed |
| 3–4 | Start window 1 `(hour, minute)`, or `ff 00` if disabled | Retained Weekly row 1 / `ff 00` — **not used** for Cyclic start time (C1 fired with all rows `ff 00`) | Offsets Observed; row 1 Weekly execution Observed |
| 5–6 | Start window 2 `(hour, minute)`, or `ff 00` if disabled | Retained Weekly row 2 / `ff 00` — not used for Cyclic start time | Storage Observed; Reference layout |
| 7–8 | Start window 3 `(hour, minute)`, or `ff 00` if disabled | Retained Weekly row 3 / `ff 00` — not used for Cyclic start time | Storage + row 3 Weekly execution Observed |
| 9–10 | Start window 4 `(hour, minute)`, or `ff 00` if disabled | Retained row 4 / `ff 00` — Cyclic start time is taken from **bytes 14–15**, not row 4 (see 9.6) | Storage + Cyclic-with-row4-`ff00` execution Observed; Weekly row 4 execution not separately isolated |
| 11 | `0x00` | Cyclic "Start in" delay in days (`0` = today, `1` = tomorrow, `2` in app trials). Plain integer (no `0x80` bias). **Live counter:** reloads to the interval (`3`) when a run triggers — see 9.6. | Observed live (save + run + reload) |
| 12 | `0x00` | Cyclic interval in **days** when unit is days (`3` live-tested; `4`, `6` in reference app trials; `1–30` in reference planner). `0` when interval unit is hours. | Observed live (`3`) |
| 13 | `0x00` | Cyclic interval in **hours** when unit is hours (`3` stored byte-exactly live; `0` when unit is days) | Storage Observed live; unit label Reference (`day_reference.py`); hours-unit execution **not** tested |
| 14 | `0x00` | Cyclic start **hour** (`0`–`23`, raw binary; `frame[14] == frame[9]` in official app's whole-hour saves, but independently sufficient — C1 fired with row 4 `ff 00`) | Observed live (C1 execution) |
| 15 | `0x00` | Cyclic start **minute** (`0`–`59`, raw binary). `0x00` in official app whole-hour saves; non-zero minute `0x16` (22) executed at `HH:22:00` in Test C1. Bytes 16–19 remain `00`. | Observed live (C1 execution) |
| 16–19 | `00 00 00 00` | `00 00 00 00` | Observed |

Important difference from GL6100:

- GL6100 puts duration at bytes 1–2, mask at byte 4 with `0x80` cyclic bit,
  windows at 5–10 (only 3 confirmed; 11–12 fixed), cyclic start-in at 13
  (`0x80+delay`), cadence at 14 (`0xc0+days`), and **silently rejects**
  inconsistent mode-transition frames.
- GL7001A puts duration at 0–1, mask at 2 (`0x00` = cyclic), **four** `(h,m)`
  windows at 3–10, plain (unbiased) cyclic numbers at 11–15, and **stores
  whatever 20 bytes you write verbatim** — we verified a Weekly record with
  non-zero leftover Cyclic bytes 11/12/14 persisted byte-exactly. Therefore
  **the client must build clean, mode-consistent 20-byte records itself** and
  not rely on the firmware to sanitize or reject bad transitions.

### 9.2 Duration encoding

```text
duration_minutes = frame[0] * 60 + frame[1]   # total_minutes = hours * 60 + minutes
hours, minutes   = divmod(duration_minutes, 60)
frame[0], frame[1] = hours, minutes
```

Examples (raw hex bytes):
- 15 min -> `00 0f`
- 40 min -> `00 28` (0x28 = 40 decimal, **not** BCD 0x40)
- 75 min (1 h 15 m) -> `01 0f`
- 90 min (1 h 30 m) -> `01 1e` (validated live: timer counted down 5400 s from
  scheduled start)
- 95 min (1 h 35 m) -> `01 23` (stored and read back byte-exactly)

One duration applies to all start windows. Reference planner duration range
for its own UI is 1–180 minutes (Weekly) / `00:01`–`23:59` (Cyclic, must be
shorter than interval); on the wire bytes 0–1 are plain `(hours, minutes)`.

### 9.3 Weekday mask and mode (byte 2)

| Bit | Mask | Day (Sunday = 0) |
| ---: | ---: | --- |
| 0 | `0x01` | Sunday |
| 1 | `0x02` | Monday |
| 2 | `0x04` | Tuesday |
| 3 | `0x08` | Wednesday |
| 4 | `0x10` | Thursday |
| 5 | `0x20` | Friday |
| 6 | `0x40` | Saturday |
| 7 | `0x80` | Keep `0` (not a mode flag on GL7001A) |

Examples:
- Every day: `0x7f` (Observed — executed at 13:01 with `0x7f`)
- Sunday, Tuesday, Thursday, Saturday: `0x55` (`00 28 55 07 00 …` stored & verified live)
- Monday–Friday: `0x3e`
- Monday, Wednesday, Friday: `0x2a` (Reference cross-check `mask=42` -> `Mon Wed Fri`)
- Tuesday & Friday: `0x24` (pre-test value on this unit — see 9.10)
- Friday only: `0x20` (Observed — executed autonomously on Friday 13:06)

Bit order is the same as `galcon_mqtt.py`'s `WEEKDAY_SLUGS`
(`sunday, monday, …, saturday`, index = bit number), so the bridge's
`1 << WEEKDAY_SLUGS.index(day)` math works unchanged — only the record byte
position and mode test change (`frame[2] == 0` means Cyclic, not `days & 0x80`).

Avoid `byte2 == 0` with an all-zero Cyclic extension (bytes 11–19 zero) —
untested shape; a valid Cyclic record should carry valid start/interval/delay
fields.

### 9.4 Start windows (bytes 3–10)

For window `n` from 1 through 4:

```text
hour_offset   = 3 + (n - 1) * 2   # offsets 3, 5, 7, 9
minute_offset = hour_offset + 1   # offsets 4, 6, 8, 10
```

| State | Bytes |
| --- | --- |
| Enabled at `HH:MM` | `HH` (`0x00`–`0x17`), `MM` (`0x00`–`0x3b`) raw binary |
| Disabled | `ff 00` (both bytes — do not leave stale minute bytes) |

All four pairs at offsets `3, 5, 7, 9` are real start windows (unlike GL6100,
where bytes 11–12 were fixed/internal): Test A wrote all four enabled at once
(decimal `06:15, 12:30, 18:45, 21:05` = bytes `06 0f 0c 1e 12 2d 15 05`) and the controller
stored and persisted all four byte-exactly across reconnects.

Enabled start rows in Weekly mode do **not** have to be contiguous from row 1:
Test B2a wrote Starts 1, 2, 4 as `ff 00` and Start 3 (`bytes 7–8`) = `0d 06`,
and the timer fired at `13:06` device time on Friday and auto-closed after
2 minutes. `homebridge`'s `weekly_observation` likewise iterates offsets
`(3, 5, 7, 9)` and collects every non-`ff00` pair.

Reference planner rules (good client-side hygiene): 1–4 enabled rows, avoid
overlapping runs (including across midnight and across week wrap), duration
shorter than the gap between starts. The firmware itself did not reject
any 20-byte content we stored (only non-20-byte lengths), so enforce sanity
checks in client code.

### 9.5 Weekly record construction

For Weekly mode:
- `frame[2] = weekday_mask` in `0x01..0x7f` (non-zero).
- Fill each desired window `n` at `3 + 2*(n-1)` with `(hour, minute)`; set all
  unused windows to `ff 00`.
- Set `frame[11:20]` to nine zero bytes (`00` × 9).

Known-good live-verified Weekly frames (all executed or persisted byte-exact):

| Purpose | Hex frame (20 bytes) |
| --- | --- |
| 40 min, Sun/Tue/Thu/Sat, Start 1 07:00 | `00 28 55 07 00 ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00` |
| 90 min, all days, Start 1 `th:tm` (13:01 — executed autonomously) | `01 1e 7f 0d 01 ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00` |
| 95 min, mask `0x55`, 4 starts `06:15, 12:30, 18:45, 21:05` (persisted exact) | `01 23 55 06 0f 0c 1e 12 2d 15 05 00 00 00 00 00 00 00 00 00` |
| 2 min, Friday only (`0x20`), Start 3 (fired 13:06, auto-closed ~13:08) | `00 02 20 ff 00 ff 00 0d 06 ff 00 00 00 00 00 00 00 00 00 00` |

### 9.6 Cyclic mode construction and extension bytes

`frame[2] = 0x00` selects Cyclic mode. The Cyclic **start time-of-day
(bytes 14–15)** and **days-unit interval execution** (plus the live `byte11`
counter reload) were **execution-verified live** on this GL7001A (Test C1,
2027-01-01 13:22). Hours-unit interval execution, `delay >= 1` live execution,
and the midnight day-counter decrement remain untested live (details below).

Live-verified Cyclic fields:

- **Bytes 14–15 = Cyclic start time `(hour, minute)`** (raw binary, `0–23` and
  `0–59`). This is the decisive Cyclic trigger position:
  - In Test C1, `byte14 = 0x0d` (13), `byte15 = 0x16` (22) with **row 4
    `bytes 9–10` disabled (`ff 00`)** (in fact all four rows `3–10` were
    `ff 00`) fired the valve at **13:22:00 device time** to the exact second.
  - In Test B2b, row 4 was `13:12` (`bytes 9–10 = 0d 0c`) but bytes 14–15 were
    `0d 00` (`13:00`, already past at save time `13:09`); the timer did **not**
    fire at 13:12. Bytes 9–10 alone do not drive Cyclic start time.
  - (In official Galcon BT app saves captured by `homebridge`, row 4 at
    `bytes 9–10` duplicated `(hour, 0)` and `byte14 == byte9`, `byte15 == 0`;
    our tests prove bytes 14–15 are the operative time-of-day fields and row
    4 is a retained Weekly slot, not the Cyclic trigger.)
- **Byte 11 = "Start in" delay in days — and a live counter afterwards:**
  - `0` = start today (only fires today if `byte14:byte15` `HH:MM` is still in
    the future on the **device clock**; C1 fired cleanly with `delay=0` saved
    ~3.5 minutes before `13:22`, so there is **no hardware 33-minute minimum
    lead** — the 33-minute margin in `homebridge`'s docs was their
    multi-step UI workflow margin).
  - `1` = tomorrow, `2` = in 2 days (labelled app trials in `day_reference.py`;
    only `0` was live execution-tested here).
  - **At run trigger, firmware reloads byte 11 to the interval count.** In C1
    (saved `byte11 = 0`, `byte12 = 3`), reading `e8680101` 15 s into the run
    (`13:22:15`) already returned `byte11 = 3`, while every other byte was
    unchanged from what we wrote. After the 1-minute run closed at `13:23:00`,
    `byte11` remained `3` at `13:23:15`. This matches `homebridge`'s
    `cycle_counter_observation` shape exactly
    (`[0, 1, 0] + [255, 0]*3 + [hour, 0, 3, 3, 0, hour] + [0]*5` for a
    whole-hour `delay=0 -> 3` post-run record).
  - Daily countdown decrement at midnight is implied by the app's "Start In N"
    label and `homebridge` rollover notes (not observed across a midnight
    boundary by us). Consequence: **never treat `byte11` as a static config
    byte to blindly preserve from a stale read** — always read fresh before a
    read-modify-write, and expect `byte11` on the wire to differ from the
    `start_in_days` you originally wrote once runs have occurred.
- **Byte 12 = interval in days** when unit is days (`3` live execution-tested;
  `4`, `6` in reference app trials; reference planner range 1–30 days). Set
  byte 12 = `0` when using an hours interval.
- **Byte 13 = interval in hours** when unit is hours (`0` when unit is days).
  Storage of `byte12 = 0, byte13 = 3` (`00 0f 00 … 00 00 03 09 00 00…`) was
  verified **byte-exact** across reconnect pre-auth in Test C
  (`cyc-hours-unit-storage`); unit label comes from `homebridge`'s labelled app
  comparison `day_reference.py`. **Hours-unit Cyclic execution was not
  live-tested in this study** — treat hours-unit scheduling as storage-verified
  / Reference until tested with actual run observation.
- **Bytes 3–10**: retained Weekly start rows. They may be `ff 00` (all four
  `ff 00` fired fine in C1) or retained Weekly values (reference app's
  Weekly↔Cyclic switches retained `frame[3:11]` unchanged). They do not set
  the Cyclic time of day.
- **Bytes 16–19**: `00 00 00 00` in all tested records.

Clean Cyclic record builder (client-side):

```text
hours, minutes = divmod(duration_minutes, 60)
frame = bytearray(20)
frame[0], frame[1] = hours, minutes
frame[2] = 0x00                                  # Cyclic mode (NOT 0x80)
for pos in (3, 5, 7, 9):
    frame[pos], frame[pos + 1] = 0xFF, 0x00       # or keep retained Weekly rows
frame[11] = start_in_days                        # 0=today (HH:MM still future!), 1=tomorrow, ...
frame[12] = interval_days if unit == "days" else 0
frame[13] = interval_hours if unit == "hours" else 0
frame[14] = start_hour                           # 0..23
frame[15] = start_minute                         # 0..59
# frame[16:20] already zeros
```

Known-good Cyclic hex frames:

| Purpose | Hex frame (20 bytes) | Verification |
| --- | --- | --- |
| 1 min, today every 3 days, start `13:22`, rows all off | `00 01 00 ff 00 ff 00 ff 00 ff 00 00 03 00 0d 16 00 00 00 00` | **Executed live at 13:22:00 for 60 s, auto-closed; byte11 reloaded `0 -> 3`** (Test C1) |
| 15 min, tomorrow (`delay=1`) every 4 days, start `08:00` | `00 0f 00 ff 00 ff 00 ff 00 08 00 01 04 00 08 00 00 00 00 00` | Stored + persisted byte-exact pre-auth on fresh connection (Test A `cyc4`); execution not tested |
| 15 min, today every **3 hours** (hours unit), start `09:00` | `00 0f 00 ff 00 ff 00 ff 00 09 00 00 00 03 09 00 00 00 00 00` | Stored + persisted byte-exact pre-auth on fresh connection (Test C hours storage); execution not tested |

Reference caveats for Cyclic editors (from `homebridge` field trials plus our
results):
- "A Cyclic save can reset the first run / restart the delay." Even re-saving
  similar Cyclic settings can move the first scheduled run or reset a
  countdown; after a Cyclic save, verify the stored record and, for critical
  schedules, confirm the next run in Galcon BT or by observation.
- The stored `byte11` counter can change while you leave settings alone (run
  trigger reloads it to the interval; rollover changes it over days). Two
  matching reads prove the bytes on the timer agree with each other, **not**
  that a calendar date projection is still what you intended.
- For automated weekly irrigation where predictability matters most, Weekly
  mode has zero live-counter side effects (`bytes 11–19` stay `00` across runs
  — verified in Tests B1 and B2a).

### 9.7 Reading the program

Minimal read (works even before auth on a fresh connection):
1. Connect via `EsphomeBleProxy` (section 11).
2. Read 20 bytes from `e8680101` (`client.read_gatt_char("e8680101-9c4b-11e4-b5f7-0002a5d5c51b")`).

Verified robust read sequence (matches `homebridge-galcon-garden` reader
discipline and avoids cached single samples):
1. Connect.
2. Read `e8680101` twice ~1.3–1.4 s apart; note values.
3. Write `01 02` to `e8680201` (`response=True`), sleep ~1.2 s.
4. Read status `e8680102` and confirm expected idle/unpaused state before
   treating the program read as clean (`58 00 00 00 00` and byte6 `0x00` for
   unlocked non-paused idle).
5. Read `e8680101` twice ~1.3–1.4 s apart; require both equal. Compare with
   pre-refresh reads if you need proof nothing changed during the session.
6. Decode per sections 9.1–9.6 (`byte2 != 0` -> Weekly with that mask;
   `byte2 == 0` -> Cyclic).

Do not infer "disabled program" from a non-matching byte pattern — the device
has one active 20-byte record and always returns 20 bytes. Duration `00 00`
or all-disabled rows behavior was not tested.

### 9.8 Writing / saving a program

Validated live sequence (used for every successful test write on this unit,
mirroring `homebridge-galcon-garden`'s `Transfer.inspect` save sequence):

1. Connect (`await client.connect()` on `EsphomeBleClient`; do not re-run
   service discovery).
2. (Recommended pre-check, from `homebridge` `Transfer.inspect`): read
   `e8680101` twice ~1.4 s apart and require equality; save this as your
   restore baseline if you are doing a temporary edit.
3. Write `01 02` to `e8680201` (`response=True`); sleep **1.2 s**.
4. Read `e8680102` status; require **idle and unlocked/unpaused**
   (`byte0 == 0x58`, bytes 1–4 all `0x00`, byte6 `0x00`). Do not write
   programs during an active run, lock, or Rain Off pause unless you
   explicitly intend to change future runs from that state.
5. Re-read `e8680101` and confirm it still equals the baseline (guards against
   another client/app changing it mid-session; `homebridge` also re-checks
   status idle + program immediately before the write).
6. Within ~6 s of the step-3 `01 02` refresh, write the **full 20-byte** record
   to `e8680101` with **`response=True`** (ATT Write Request, opcode `0x12`).
   Never send partial-length writes — the firmware enforces exact length:
   an accidental 21-byte write to `e8680101` during Test C was rejected with
   ATT GATT error **13 (`Invalid attribute length`)** and left the stored
   program completely unchanged. Always use `response=True` so ATT errors like
   this are reported back to the client.
7. Sleep **1.2 s**.
8. Read `e8680101` twice **1.3–1.4 s apart**; require both equal to the exact
   20 bytes written. (If bytes differ, log byte indices — firmware stores
   verbatim, so a mismatch indicates a transport/write issue or external
   writer, not field normalization.)
9. Read `e8680102` status to confirm expected valve state (program writes while
   idle left valve closed and idle on every test).
10. For strong persistence proof: disconnect, reconnect fresh, read
    `e8680101` **before** any auth write and again after `01 02`. In every test
    both matched the written bytes exactly.

Operational rules for editors/bridges:
- Build complete, mode-consistent records (section 9.5/9.6). Because the GL7001A
  stores extension bytes verbatim instead of rejecting them (opposite of
  GL6100), clearing mode-specific extension bytes on mode switches is the
  **client's** responsibility (Weekly: bytes 11–19 = zeros).
- Do not blindly do a byte-slice patch on a stale buffer for Cyclic byte 11 —
  byte 11 can change on its own after runs/rollover (section 9.6). Read fresh,
  verify mode and intended fields, write once, verify twice. Never auto-retry
  a write whose outcome is uncertain without reading back first (`homebridge`
  follows a strict no-blind-retry rule for program writes).
- Always restore the original captured 20-byte record after testing, or
  confirm with the user what program should remain. Our tests restored
  `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00` and verified
  it pre-auth on fresh connections after every test batch.

### 9.9 Autonomous execution (live proof, no BLE connection needed)

The timer executes its stored program without any BLE connection, session
keepalive, or host involvement:

- **Test B1 (Weekly, 90 min, duration bytes > 59 min):** saved
  `01 1e 7f 0d 01 ff 00 ff 00 ff 00 00…` (90 min, all days `0x7f`, Start 1 =
  `0d 01` = 13:01). Disconnected BLE at wall `12:57:54` and stayed disconnected
  across the start. Reconnected at `13:01:38` (device `ts` = `13:01:27` after
  the first sample's `01 02` refresh): status `59 00 01 1d 21 47 00` — valve
  open, byte1 = `0x00` (scheduled run), remaining `1h 29m 33s` = 5373 s =
  5400 − 27, i.e. started at **13:01:00 device clock** for exactly 90 min.
  Closed explicitly via BLE afterwards.
- **Test B2a (Weekly weekday bit + non-first window + auto-expiry):** saved
  `00 02 20 ff 00 ff 00 0d 06 ff 00 00…` (2 min, Friday mask `0x20`, Starts
  1/2/4 disabled, Start 3 = `0d 06` = 13:06). Disconnected BLE across start.
  Reconnected at device `13:06:16`: status `59 00 00 01 2c 47 00` (remaining
  `1m 44s` = 104 s = 120 − 16 — exact). Disconnected again to await natural
  expiry and reconnected after 13:08: status `58 00 00 00 00 47 00` — closed
  automatically at the end of the 2-minute run, program bytes unchanged.

- **Test C1 (Cyclic, non-zero start minute, row 4 disabled, live counter
  reload, natural auto-close):** saved
  `00 01 00 ff 00 ff 00 ff 00 ff 00 00 03 00 0d 16 00 00 00 00`
  (1-minute duration `00 01`, Cyclic `byte2=0x00`, all four Weekly windows
  `ff 00`, `byte11` delay = `0` today, `byte12` = `3` days interval,
  `byte13` = `0`, **bytes 14–15 = `0d 16` = `13:22`**). Saved at device clock
  ~`13:18:30–13:18:35` (~3.4 min lead). Disconnected BLE at wall `13:18:46`
  across the start and reconnected after start:
  - dev ts `13:22:15`: `59 00 00 00 2d 47 00` — valve open, byte1=`0`
    (scheduled run), remaining `0x2d` = **45 s** = 60 − 15 (started exactly at
    **13:22:00 device time**).
  - dev ts `13:22:19`: `59 00 00 00 29 47 00` (rem 41 s);
    dev ts `13:22:23`: `59 00 00 00 25 47 00` (rem 37 s).
  - Program read **during** run (wall 13:22:36, pair equal):
    `00 01 00 ff 00 ff 00 ff 00 ff 00 03 03 00 0d 16 00 00 00 00` — byte 11
    already reloaded from `0` to `3` (`= byte12`), all other bytes identical
    to written.
  - Continued polling status with `01 02` refresh (BLE stayed connected) until
    valve closed itself: dev ts `13:22:54` rem 6 s (`… 06 47 00`), then at dev
    ts `13:22:59` status already `58 00 00 00 00 47 00` (closed at
    `13:23:00` = 60 s run from `13:22:00`).
  - Program read after completion (pair equal): still byte 11 = `3`, all other
    19 bytes unchanged from what was written.
- **Test B2b (negative control proving bytes 14–15 drive Cyclic, not row 4):**
  `00 02 00 ff 00 ff 00 ff 00 0d 0c 00 03 00 0d 00 00 00 00 00` (row 4
  `13:12` at bytes 9–10, bytes 14–15 = `13:00`, saved at ~`13:09` device time).
  Across `13:12` it never opened (status `58 00 00 00 00 47 00` at dev ts
  `13:12:17`, `13:12:23`, `13:12:28`, `13:12:34`), byte11 stayed `0` — because
  its Cyclic start `13:00` (bytes 14–15) had already passed and `13:12` in row 4
  is not the Cyclic start field.

### 9.10 Pre-test vs owner-described program records (both verified layouts)

Two Weekly records appeared on `e8680101` during this study. **Both decode
cleanly with the layout above** — neither is corrupt or a different format:

1. `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
   - Duration `01 0f` = 1 h 15 min (**75 min**), mask `0x24` = bits 2 and 5 =
     **Tuesday and Friday**, Start 1 `06 1e` = **06:30**, Starts 2–4 disabled.
   - This was the stable record on the timer on **2026-12-05** and on
     **2027-01-01 up to ~11:58** (morning re-validation read and post-test
     "unchanged"). It was saved as `ORIG` for all restore steps.

2. `00 28 55 07 00 ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
   - Duration `00 28` = **40 min**, mask `0x55` = bits 0, 2, 4, 6 =
     **Sunday, Tuesday, Thursday, Saturday**, Start 1 `07 00` = **07:00**,
     Starts 2–4 disabled, extension zeros.
   - **This matches the owner's `TODO.md` description word-for-word** ("water
     every sunday tuesday thursday saturday starting at 07:00 for 40 minutes").
   - It was written to `e8680101` during the **initial schedule
     write/persistence validation (~12:51–12:54 on 2027-01-01, before Test A)**
     and verified stored/persisted then. Test A's baseline read at **12:55:00**
     read `00 28 55 07 00 …` pre-auth (`equal=True`). Test A's hardcoded restore
     constant was the earlier `ORIG` (`01 0f 24 06 1e …`), so Test A's cleanup
     (and subsequent B1/B2/C cleanups) restored `01 0f 24 06 1e …`.

State left on the timer after all experiments (last verified 2027-01-01
14:30:54 on fresh read-only connections, after the Rain Off tests):
- `e8680101` = `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00` (record 1,
  identical pre-poke and post-poke).
- Valve closed and unlocked, no Rain Off (`58 00 00 00 00 47 00` on poked
  status reads — all Rain Off test pauses cancelled back to `byte6 = 0`).
- BLE disconnected cleanly on every session; no test scripts running.

If the owner prefers the `TODO.md` program (record 2: 40 min at 07:00
Sun/Tue/Thu/Sat) to be the active program, writing record 2's hex to `e8680101`
using section 9.8 is all that is required — it is a proven storable frame and
its fields map 1:1 to those exact days/times/duration.

## 10. Other characteristics — unknown / unverified (do not fuzz)

The unknown characteristics/status codes below remain **unidentified**.
Unlike `e8680101` (solved and safe to read and deliberately write full 20-byte
records to), none of the unknown items below have a known write command.
At the bottom is one GL6100 feature — **seasonal adjustment** — that is
**confirmed not to exist on GL7001A at all** (not an unknown opcode).

- **`e8680301`** (handle 40, write + write-no-rsp, no read): never written by
  us. No public reference (`alutov`, `suborb`/`sujeom`, `finassaf`,
  `ronshapiro`, `sr01`, `eladhay`) writes to it. Do not blind-fuzz payloads
  into it.
- **`e8680302`** (handle 42, read/notify, 20 bytes): read as **20 zero bytes**
  in every sample — pre-auth, post-auth, after time sync, PIN write,
  lock/unlock, manual valve runs, and scheduled/Cyclic runs, with notifications
  enabled. Candidate for a query/response slot paired with `e8680301` (or an
  unused slot on this model). No query sequence is known.
- **`e8680402`** (handle 55, read/notify, 6 bytes): always **6 zero bytes** in
  every read. Possibly status/companion to the `e8680401` PIN display
  characteristic in service `04`, but unproven.
- **Seasonal adjustment — confirmed NOT SUPPORTED on GL7001A (owner fact, do
  not probe):** The owner confirmed (2027-01-01) that the **GL7001A does not
  support seasonal adjustment at all** — the feature does not exist in this
  model's firmware or Galcon BT UI. This is a model capability fact, not a
  missing reverse-engineered opcode. Corroborating evidence:
  - `homebridge-galcon-garden` (written specifically for GL7001A) has **zero**
    seasonal-adjustment commands, status fields, or UI concepts in its entire
    codebase (checked `seasonal` / `budget` / `adjustment` terms).
  - GL7001A status `e8680102` is 7 bytes with no seasonal byte (`byte0` flags,
    `byte1` manual flag, `byte2–4` remaining h/m/s, `byte5` battery-% candidate,
    `byte6` lock/Rain Off); program `e8680101` bytes `16–19` stayed `00` through
    every test.
  - On `e8680103` the command selector `byte2` values are `0x00` = valve
    open/close, `0x01` = set lock/Rain Off (`byte6` parameter), `0x02` =
    **release** (`00 00 02 00 00 00 00` = unlock and cancel Rain Off). **GL6100's
    `byte2 = 0x02` seasonal opcode does not carry over**: sending GL6100's 20-byte
    `00 00 02 00 00 00 00 <pct> …` to GL7001A fails length check (and its 7-byte
    prefix `00 00 02 00 00 00 00` on `e8680103` unlocks/cancels Rain Off instead
    of adjusting watering %). **Never test or fuzz seasonal payloads on
    GL7001A.**
- **Status `(byte0, byte1)` pairs beyond idle/manual/scheduled:** `(0x58, 0x00)`
  idle and `(0x59, 0x01)` manual and `(0x59, 0x00)` scheduled-run countdown
  were observed live. `homebridge` notes other modes exist for disabled or
  transitional states; if an unknown `(byte0, byte1)` pair appears, log the
  raw 7 bytes and treat conservatively rather than guessing.

## 11. ESPHome proxy transport particularity

When the GL7001A is reached through an ESPHome Bluetooth proxy
(`esphome_ble.py` `EsphomeBleProxy`), these rules are required for reliable
operation:

1. **Hold the advertisement subscription for the entire session.**
   ESPHome's proxy (`BluetoothProxy::loop` disconnect sweep) tears down BLE
   links when no advertisement subscriber is registered on the API
   connection. `EsphomeBleProxy.start()` subscribes and keeps that subscription
   until `proxy.stop()`. Without it, connects are cancelled within ~1 s and
   `connect()` hangs until timeout. With it, connects took ~2.3–10.2 s on this
   setup (RSSI around `-74 dBm` at the relocated proxy; `-53` to `-63 dBm` when
   closer).
2. **Connect with `await client.connect()` (populates handles), then
   read/write by UUID** (`client.read_gatt_char(uuid_str)`,
   `client.write_gatt_char(uuid_str, payload, response=True)`).
   Do **not** call `proxy.api.bluetooth_gatt_get_services(...)` a second time
   after `client.connect()`: calling it a second time during earlier probing
   caused a BLE disconnect (GATT error 22). `client.connect()` already
   performs service discovery and caches the 14 characteristics.
3. **Always pass `response=True`** for writes in this study (ATT Write Request
   `0x12`), matching `alutov` (`ESP_GATT_WRITE_TYPE_RSP`) and `homebridge`
   (`ATT 0x12` writes). Although `e8680101`/`e8680201` also advertise
   write-without-response capability, Write Request gives an ATT ACK and was
   verified for every write here.
4. **Find device by MAC and address type from discovery.** On this unit
   `proxy.find_device(45.0, mac="B2:90:F2:5C:01:70")` finds
   `GL7001A--CF290B2` with `address_type = 0` (public). Connect using the
   discovered `address_type`.
5. **No "special BT / always-on connection" requirement.** Short-lived
   connect -> transact -> disconnect cycles worked repeatedly (>15 fresh
   connections in one afternoon), and scheduled programs ran and finished
   with BLE fully disconnected. What the transport does need is the held
   ESPHome advertisement subscription while an ESPHome BLE connection is
   open, plus session pokes (`e8680201` `01 02` or `FF`) to wake the sleeping
   timer for fresh status reads.
6. Concurrency: only one BLE central can hold a link to this single-connection
   timer at a time. Close Galcon BT on the phone (or ensure it is not
   connected) during bridge sessions — `homebridge` likewise warns to keep
   other clients disconnected for program reads/writes.

## 12. Mapping to this repo's MQTT bridge (for a rebuild — NOT implemented yet)

No bridge code has been modified in the protocol study (`control_galcon.py`,
`galcon_mqtt.py`, `esphome_ble.py` untouched). When implementing support,
GL7001A needs its own protocol backend (different UUIDs, frame lengths, byte
offsets, mode flag, and transition rules), selected by device model/discovery
rather than reusing `control_galcon.py` record offsets.

Map the single physical zone to **zone 1** (`zone/1/...`, `active_zone = 1`).

### Status, valve, lock, and Rain Off mapping (all verified live by us)

- **Status frame validity guard first:** only decode a frame as real when `(byte0 & 0xf0) == 0x50` (`0x58`/`0x59` plus optional `0x04` low-battery bit). All-zero pre-poke frames (`00 00 00 00 00 00 00`) occur on fresh connections — never decode them as idle (`byte0 & 1 == 0`) or 0% battery; poke `01 02` and re-read instead.
- `status` -> `"idle"` when validated `e8680102` byte0 bit0 is 0 (normal `byte0 == 0x58`), `"running"` when bit0 is set (normal `0x59`).
- `active_zone` -> `1` if open else `0`; `active_zones` -> `"[1]"` if open else `"[]"`.
- `zone/1/state` -> `"ON"` / `"OFF"` from `byte0 & 1` after the validity guard above (do not use `byte1` for open/close — scheduled runs have `byte1 == 0` while open!).
- `zone/1/remaining` -> `byte2*3600 + byte3*60 + byte4` seconds when open, else `0` (verified exact for manual, scheduled, and countdown-to-auto-close runs; allow byte4 `60` boundary carry on first manual default-open sample).
- Manual vs scheduled distinction (new topic or attribute): `byte1 == 1` for manual BLE runs, `byte1 == 0` for scheduled program runs (`0x58` idle). Useful so a bridge can tell a program run from an MQTT/manual open without a new MQTT topic if not desired.
- Lock state (new topic e.g. `device/lock` or attribute): `byte6 == 0xff`. Do **not** confuse Rain Off `byte6` (`1..N`) with lock (`0xff`) or valve-open (`byte0 & 1`).
- `zone/1/set` (`ON`, `OFF`, `OPEN:<min>`):
  - `ON` -> timed open for `zone/1/manual_duration` (topic `zone/1/manual_duration/set` already exists in this bridge — much more deterministic than the hardware's `00 01 …` default open which appeared to be ~75 min). If raw default open is desired it is `00 01 00 00 00 00 00`.
  - `OPEN:<min>` -> `00 03 00 hh mm ss 00` with `hh, rem = divmod(minutes*60, 3600)`, `mm, ss = divmod(rem, 60)` (`divmod(minutes, 60)` when whole minutes). `homebridge` caps manual timed opens at 3 h (`10800` s).
  - `OFF` -> `01 00 00 00 00 00 00`.
  - All to `e8680103` with `response=True` after `e8680201` `01 02` + ~1 s settle; then poll `e8680102` (with `0201` poke + settle) until `byte0 & 1` matches (section 3).
- Lock/unlock commands (new optional `device/lock/set` ON/OFF):
  - Lock: `00 00 01 00 00 00 ff`; unlock: `00 00 02 00 00 00 00`. Verify `byte6` (`0xff` when locked, `0x00` when unlocked — note unlocking also clears Rain Off because both share `byte6`).
- Rain Off (`device/rainoff` and `device/rainoff/set` — **now fully supported and verified live**):
  - Status read: `days = byte6 if 1 <= byte6 <= 0xfe else 0` (treat `byte6 == 0xff` as **lock**, never as 255 rain-off days). Publish `days` to `device/rainoff`. Verified readback values `1` and `3` (`2` Reference from `homebridge`).
  - Set N days (`days >= 1`): write `00 00 01 00 00 00 <days>` (7 bytes) to `e8680103` after `01 02` poke + ~1.2 s settle and idle/unlocked status check; verify by reading `e8680102` after ~1.2 s + poke and confirming `byte6 == days`.
  - Clear (`days == 0`): write **`00 00 02 00 00 00 00`** (7 bytes) to `e8680103` after `01 02` poke + settle; verify `byte6 == 0`. Do **not** reuse `build_rainoff_payload(0)` (that is 20 bytes with `byte2 = 0x01` — wrong length and unverified `days=0` selector for GL7001A).
  - Bounds for `_set_pending_rainoff` in `galcon_mqtt.py`: it currently accepts `0..255` — **must reject `255`** on GL7001A because `00 00 01 00 00 00 ff` is **lock**. Use a conservative cap (e.g. `0..30`, or at minimum `0..254`) until maximum accepted N is probed.
  - Staging flow in current `galcon_mqtt.py` (verified from source): `device/rainoff/set` calls `_set_pending_rainoff` (sets `pending_rainoff_days = value if value != self.rainoff_days else None`, publishes `device/rainoff` to the pending value, and sets `device/program/pending` `ON` while any device setting is pending). `device/program/discard` clears pending device settings and returns. **`device/program/commit`** (distinct from `zone/1/program/commit`, which commits schedule edits!) falls through when `_has_pending_device_settings()` is true, connects BLE, and calls `_commit_pending_device_settings()`, which writes `build_seasonal_payload` to `CHAR_VALVE` (`20900103`) **only if** `pending_seasonal_percent is not None` and `build_rainoff_payload` **only if** `pending_rainoff_days is not None`, then sets `self.rainoff_days = self.pending_rainoff_days` **optimistically without readback verification** and clears pending flags.
  - Recommended GL7001A adaptation of that flow: **preserve the existing `device/rainoff/set` -> `device/program/commit` / `device/program/discard` staging UX** (keeps dashboards/automations unchanged), route GL7001A's `_commit_pending_device_settings` to write the 7-byte `e8680103` set/clear frames above instead of `build_rainoff_payload`, **never write** GL6100 seasonal frames on GL7001A and block seasonal staging entirely (seasonal is unsupported on GL7001A — see below), and after writing verify `byte6` via a poked `e8680102` read before setting `self.rainoff_days` / publishing `device/rainoff` (instead of the current optimistic assignment).
  - Side effect: clear (`00 00 02 00 00 00 00`) is also unlock — clearing Rain Off on a locked timer unlocks it. Lock and Rain Off share status `byte 6`.

### Program / schedule mapping (`e8680101`, verified read + write + execution)

Existing topics this can back for zone 1 (mapped from the 20-byte `e8680101` record):

| MQTT topic / field (existing in `galcon_mqtt.py`) | GL7001A `e8680101` field / rule |
| --- | --- |
| `zone/1/program` (`"weekly"`, `"cyclic"`, `"off"`) | `"cyclic"` iff `record[2] == 0`; `"weekly"` iff `record[2] in 0x01..0x7f`. (`"off"` only if you define a disabled rule — behavior of `duration == 0` or all-rows-`ff 00` was not tested; GL7001A has no separate known enable flag in this record.) |
| `zone/1/program/duration` (minutes) | `record[0] * 60 + record[1]` (`0–59` in byte 1, hours in byte 0). Command `pending/duration/set` -> `divmod(minutes, 60)` into bytes 0–1. Bridge currently allows 0–600 min; validate `hours <= 23` for wire safety. |
| `zone/1/program/pending/day/<slug>` + `/set` (`WEEKDAY_SLUGS` = `sunday…saturday`) | Bit `1 << WEEKDAY_SLUGS.index(slug)` in byte 2 — **identical bit order** (`sunday`=bit0 … `friday`=bit5, proven live by `0x20` Friday run). |
| `days_mask` in `zone/1/program/details` | `record[2]` (`0x00` when Cyclic; `0x01..0x7f` mask when Weekly). |
| `windows` list in `program/details` and `pending/window/<w>/<field>` (`enabled`, `hour`, `minute`) | Window `w` (`1..4`) at offsets `3 + 2*(w-1)` = **3, 5, 7, 9** (not GL6100's `5, 7, 9, 11`); disabled iff pair == `ff 00`. All 4 windows usable in Weekly. |
| `start_hour`, `start_minute` in `program/details` | Populate from first enabled window (or window 1 for compatibility). |
| `start_in_days` / `cadence_days` in `program/details` (Cyclic) | `record[11]` (plain integer — **live counter**, see 9.6) and `record[12]` (interval in days; `record[13]` is hours interval when unit is hours). Note bridge's Cyclic JSON/pending schema currently models `cadence_days` and `start_in_days` only — hours-unit interval (`byte13`) and Cyclic start-minute semantics would need schema extension if supported. |
| `zone/1/program/set` (JSON `{"duration":…, "days"/"weekdays":…, "windows":[…]}`) + `zone/1/program/commit` / `zone/1/program/discard` | Build a **fresh, mode-consistent 20-byte** record (section 9.5 / 9.6), write via section 9.8 sequence only while status is idle/unlocked/unpaused, and confirm by reading twice 1.3 s apart + comparing **all 20 bytes** (`confirmed == requested`, not GL6100's `[:15]` prefix check). |
| `record` in `program/details` | `record.hex()` of the 20-byte `e8680101` value itself. |
| `zone/1/program/next_run` | Compute directly from decoded GL7001A fields and device local clock (`e8680203`/`e8680202` time, Sunday=0 weekday). Weekly next-run is deterministic (mask + enabled windows + duration). For Cyclic, `byte11` is a live counter and saves can reset first run (9.6) — treat Cyclic `next_run` as an estimate and label it as such until verified. |

Client-side record hygiene for GL7001A mode switches (critical — firmware does
not sanitize):
- Switching Weekly → Cyclic: set byte2 = `0x00`; write delay into byte 11,
  days interval into byte 12 (`0` in byte 13 for days unit), hours interval
  into byte 13 (`0` in byte 12 for hours unit), start hour into byte 14 and
  start minute into byte 15 (bytes 14–15 are the live-verified Cyclic start
  time — section 9.6), bytes 16–19 = `00`. Set rows 3–10 to `ff 00` (proven in
  C1) or retain the intended Weekly rows (they do not drive Cyclic start).
- Switching Cyclic → Weekly: set byte2 = non-zero weekday mask and **zero
  bytes 11–19** (`00` × 9). Never leave `0x80` in byte 2 and never carry biased
  `0x80`/`0xc0` GL6100 values into bytes 13–14.

### Things that are unsupported or absent on GL7001A — leave unset / do not emulate

- `device/seasonal`, `device/seasonal/enabled` and `device/seasonal/set`,
  `device/seasonal/enabled/set`: **unsupported on GL7001A — the model has no
  seasonal adjustment feature** (owner-confirmed fact, section 10). Bridge
  rules for a GL7001A backend:
  - **Do not publish** `device/seasonal` or `device/seasonal/enabled` state
    (leaving them unpublished/unavailable is honest; publishing a static `100`
    / `OFF` would imply the hardware supports the setting).
  - **Reject/ignore `device/seasonal/set` and `device/seasonal/enabled/set`**
    with a clear log message ("GL7001A does not support seasonal adjustment")
    and **never set `pending_seasonal_percent`** (keep it `None` permanently).
  - Why blocking `pending_seasonal_percent` matters in `galcon_mqtt.py`'s code:
    `_set_pending_seasonal_percent` (currently allows `0–250` in 10% steps)
    stages `pending_seasonal_percent`, and `_set_pending_seasonal_disabled`
    routes `OFF` into `_set_pending_seasonal_percent(100)`. Any non-`None`
    `pending_seasonal_percent` makes `_has_pending_device_settings()` true ->
    turns `device/program/pending` `ON`, changes `device/program/commit` from
    an early-return no-op into a BLE connect + `_commit_pending_device_settings()`
    call, and sets `self.seasonal_percent` / `seasonal_enabled` + republishes
    fake `device/seasonal` states even if you stub out the BLE write. It also
    shares `_has_pending_device_settings()` with `pending_rainoff_days`, so a
    stuck pending seasonal value would piggyback on Rain Off commits.
    (`device/program/discard` clearing `pending_seasonal_percent` is harmless.)
    In a GL7001A backend, override/short-circuit both seasonal `/set` handlers
    to log-and-return, and make `_commit_pending_device_settings` only handle
    `pending_rainoff_days` (never call `build_seasonal_payload`).
  - Do **not** emulate seasonal adjustment by scaling and overwriting stored
    program duration bytes `0–1` in `e8680101` (that destructively rewrites the
    user's schedule record and is not how a budget multiplier behaves).
- ~~`device/rainoff`~~ — **supported** (see Status/valve/Rain Off mapping above:
  `byte6` read, `00 00 01 00 00 00 <days>` set, `00 00 02 00 00 00 00` clear).
- `device/valve_count` (hardware is fixed 1 zone — can report `1` statically),
  `device/supply_type`, `device/firmware_version`, `device/sensor_wet`,
  `device/master_open`, `device/fertilizer`, `device/ac_present`: not present
  in the 7-byte GL7001A status; leave unset rather than fabricating values
  (exception: `device/valve_count` = `1` is a physical fact).
- `battery/raw`, `battery/input_voltage`, `battery/details`: GL6100's ADC
  millivolt/threshold model does not apply. Use `battery/low` (`ON`/`OFF` from
  `byte0 & 0x04`, Reference `alutov`) — `galcon_mqtt.py` already has a
  `battery/low` topic! `byte5` (`0x47` = 71 here) is a candidate battery
  percentage but stays Hypothesis until compared with the Galcon BT app's
  displayed battery level.
- `device/signal_strength`: GL6100 reads a status byte; on GL7001A use the BLE
  RSSI from discovery/connection metadata (e.g. `-74`/`-75` dBm) or leave unset.

### Session and clock handling inside a GL7001A backend

- Auth/wake: write `01 02` (`response=True`) to `e8680201` before status reads,
  before program writes, and after valve commands before polling status.
  Allow ~1.0–1.2 s settle after poke before reads/writes that must be fresh.
- Time sync: write `e8680203` on connect/periodically (e.g. every session or
  hourly + on reconnect) with **garden local time** (`ZoneInfo` configured
  timezone, not raw container UTC if garden differs) and `tm_wday` (Sunday=0).
  To verify device time via `e8680202`, remember it is latched at `0201` poke
  (section 8). Keep container/host clock synchronized via NTP; device RTC was
  observed ~10–12 s behind host clock and drifts unless synced (untested drift
  rate over days — sync periodically).
- Connection lifetime: both persistent-link and connect-per-transaction work
  on GL7001A. With `esphome_ble.py` `EsphomeBleProxy`, hold the proxy's
  advertisement subscription for the whole life of any open BLE link
  (section 11). Irrigation schedules run autonomously with zero BLE links, so
  bridge disconnects/restarts never interrupt programmed watering.

## 13. Validation log

### 2026-12-05 (original session, this unit)

- Discovery by MAC in ~2.6 s; connect in ~2–8 s; 14 characteristics.
- Auth `FF` and `01 02` both yield sensible status immediately.
- Time-sync frame (section 4, Saturday `… 06`) accepted without error;
  `e8680202` timestamps afterwards showed matching wall time fields.
- Lock payload -> status byte6 `0xFF`; unlock payload -> byte6 `0x00`.
- Default-duration open -> status `59 01 01 0e 3c …` (open + manual, `60` s
  boundary artefact).
- Timed 2-minute open -> remaining counted down `0h1m57s`, `55s`, `53s`, …
- Close -> status polled back to `58 …` (closed, manual cleared).
- PIN `7159` written as raw digits (`07 01 05 09`); readback remained 8 zero
  bytes.
- No notifications received on any subscribed notify characteristic.
- Unit left closed and unlocked.

### 2027-01-01 morning (re-validation from this workspace, pre-schedule-writes)

Environment/proxy:
- ESPHome proxy `10.55.0.81:6053` (`athom-smart-plug-v3-8e0e04`, ESPHome 2026.11.2).
- Device discovered by MAC `B2:90:F2:5C:01:70` as `GL7001A--CF290B2` (public
  addr type 0), RSSI about `-74 dBm`. Connect in ~2.3–10 s; same 14 handles.

Reads before auth poke on a fresh session:
- `e8680101` = `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
  (same stable value as 2026-12-05).
- `e8680102` status = `00 00 00 00 00 00 00` before first auth poke.
- `e8680103` = `00 00 00 00 00 00 00`; `e8680202` = `00 00 00 00 00 00 00 00`
  (very first pre-auth timestamp read of the day; later sessions read
  non-zero timestamps pre-auth — see C0 below).
- `e8680302` = 20 zeros; `e8680401` = 8 zeros; `e8680402` = 6 zeros.

Auth/timestamp:
- After `FF` to `e8680201`: status `58 00 00 00 00 47 00`, timestamp
  `00 00 00 00 0b 38 1c 05`.
- After `01 02` to `e8680201`: status stayed `58 00 00 00 00 47 00`, timestamp
  advanced to `00 00 00 00 0b 38 1e 05` and later `0b 39 12 05`, `0b 3a 01 05`.
- Hour/min/sec (`0b 38 1c` = 11:56:28 local/UTC container hour) and byte7 `05`
  on Friday 2027-01-01 (`tm_wday` Sunday=0 -> Friday=5).

Valve/lock exercise (main water valve reported off by owner):
- Timed open 1 minute (`00 03 00 00 01 00 00`): status counted down from
  `59 01 00 00 39 …` (57 s) down through `37`, `35`, …; close
  (`01 00 00 00 00 00 00`) -> polled closed `58 00 00 00 00 47 00`.
- Lock -> byte6 `ff`; unlock -> byte6 `00`. Post unlock `e8680103` read back
  `00 00 02 00 00 00 00` (last command payload).
- No notifications received. Unit left closed and unlocked.

### 2027-01-01 12:51–12:56 (schedule write, layout, persistence — first write validation)

Pre-test original program captured (twice equal, and unchanged pre-auth on a
fresh connection):
`01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`.

Initial validation write (`00 28 55 07 00 ff 00 ff 00 ff 00 00…` = 40 min,
mask `0x55` Sun/Tue/Thu/Sat, Start 1 `07:00`): stored exact, readback pair
equal, persisted across disconnect + fresh connect both before auth and after
`01 02`; status stayed `58 00 00 00 00 47 00`.

Test A (field semantics, 4 start windows, Cyclic storage, dirty-extension
behavior — every frame written with the section 9.8 sequence and restored
afterwards; all matched `written` byte-for-byte both immediately and after
fresh-connection pre-auth read):

- `w_multi` = `01 23 55 06 0f 0c 1e 12 2d 15 05 00 00 00 00 00 00 00 00 00`
  (95 min, mask `0x55`, 4 windows `06:15, 12:30, 18:45, 21:05`): persisted
  byte-exact pre-auth on fresh connection. Proves byte0=hours/byte1=minutes
  above 60 min stores cleanly and all 4 `(h,m)` pairs at 3,5,7,9 are real slots.
- `cyc4` = `00 0f 00 ff 00 ff 00 ff 00 08 00 01 04 00 08 00 00 00 00 00`
  (Cyclic 15 min, delay 1, every 4 days, row 4 `08:00`, byte14 `08`): stored
  and persisted byte-exact.
- `dirty_w` = `cyc4` with only byte2 changed to `0x55` (leaving byte11=`01`,
  byte12=`04`, byte14=`08` non-zero in Weekly mode): stored and persisted
  **byte-exact** (`exact=True`, `eq_clean_weekly=False`). Proves firmware does
  **not** zero or reject mode-inconsistent extension bytes — opposite of
  GL6100's silent rejection.
- `cyc_s1` = `00 0f 00 09 1e ff 00 ff 00 ff 00 00 03 00 09 00 00 00 00 00`
  (Cyclic 15 min with row 1 bytes `09 1e` = 09:30, Start 4 `ff 00`, byte11=0,
  byte12=3, byte14=9): stored and persisted **byte-exact** (storage only —
  see Test C/B2b for what actually triggers Cyclic execution).
- End of Test A: restored original `01 0f 24 06 1e …` and verified.

### 2027-01-01 12:57–13:13 (live autonomous schedule execution — Tests B1 and B2)

All runs done with main water valve off at the supply; BLE disconnected across
start boundaries so the timer ran purely on its own.

Test B1 (Weekly 90 min `01 1e`, all days `0x7f`, Start 1 `0d 01` = 13:01):
- Pre-save device ts at wall 12:57:48: `00 00 00 00 0c 39 24 05` (12:57:36).
- Saved 12:57:48–12:57:52 (`exact=True`); pre-disconnect status
  `58 00 00 00 00 47 00`, ts `00 00 00 00 0c 39 2a 05` (12:57:42).
- BLE disconnected 12:57:54 to 13:01:18 (~3 min 24 s across start).
- Reconnected; `01 02` + status/ts samples (wall clock / dev ts / status):
  - wall 13:01:38, ts `… 0d 01 1b` (`13:01:27`): `59 00 01 1d 21 47 00` (rem 5373 s = 1h29m33s)
  - wall 13:01:44, ts `… 0d 01 20` (`13:01:32`): `59 00 01 1d 1c 47 00` (rem 5368 s)
  - wall 13:01:49, ts `… 0d 01 26` (`13:01:38`): `59 00 01 1d 16 47 00` (rem 5362 s)
  - wall 13:01:55, ts `… 0d 01 2b` (`13:01:43`): `59 00 01 1d 11 47 00` (rem 5357 s)
  - wall 13:02:00, ts `… 0d 01 31` (`13:01:49`): `59 00 01 1d 0b 47 00` (rem 5351 s)
  - wall 13:02:06, ts `… 0d 01 36` (`13:01:54`): `59 00 01 1d 06 47 00` (rem 5346 s)
- Proved: byte0=hours/byte1=minutes (`01 1e` = 90 min -> 5400 s exact at
  13:01:00 start), Start 1 offsets 3–4, mask `0x7f`, scheduled runs report
  byte1=`0x00` (vs manual `0x01`), device clock weekday byte7 `05` = Friday,
  and schedules run without BLE.
- Closed valve explicitly (`01 00 00 00 00 00 00`) at 13:02:06 -> post-close
  status at 13:02:10 `58 00 00 00 00 47 00`. Restored `ORIG` at 13:02:15
  (`exact=True`).

Test B2a (Weekly 2 min `00 02`, Friday mask `0x20`, Start 3 at bytes 7–8 `0d 06`
= 13:06, Starts 1/2/4 `ff 00`):
- Saved 13:03:02–13:03:07 (`00 02 20 ff 00 ff 00 0d 06 ff 00 00 00 00 00 00 00 00 00 00`, `exact=True`);
  BLE disconnected 13:03:07 across start.
- Samples after reconnect (`01 02` before each; wall / dev ts / status):
  - wall 13:06:28, ts `0d 06 10` (13:06:16): `59 00 00 01 2c 47 00` (open, scheduled, rem 104 s = 120 − 16)
  - wall 13:06:33, ts `0d 06 16` (13:06:22): `59 00 00 01 26 47 00` (rem 98 s)
  - wall 13:06:39, ts `0d 06 1c` (13:06:28): `59 00 00 01 20 47 00` (rem 92 s)
  - wall 13:06:45, ts `0d 06 21` (13:06:33): `59 00 00 01 1b 47 00` (rem 87 s)
- Disconnected at wall 13:06:46 (rem ~85 s) to test natural expiry without BLE;
  reconnected at wall 13:08:45 (ts `00 00 00 00 0d 08 21 05` = 13:08:33):
  status `58 00 00 00 00 47 00` (closed idle — auto-close worked). Program after
  run unchanged (Weekly byte11 stayed `0`).
- Proved: bit5 `0x20` = Friday on this unit, weekday byte7 `05` = Friday
  (Sunday=0 calendar), Start 3 (`bytes 7–8`) executes, non-contiguous window
  selection works, 2-minute duration works, and runs auto-close autonomously.

Test B2b (Cyclic with Start 4 `(13:12)` at bytes 9–10 but bytes 14–15 = `0d 00`
(`13:00`), byte11=0, byte12=3, 2 min):
- Frame: `00 02 00 ff 00 ff 00 ff 00 0d 0c 00 03 00 0d 00 00 00 00 00` —
  saved 13:09:00–13:09:05, `exact=True`.
- Disconnected across 13:12; status `58 00 00 00 00 47 00` (closed idle) at dev
  ts `0d 0c 11` (13:12:17), `0d 0c 17` (13:12:23), `0d 0c 1c` (13:12:28),
  `0d 0c 22` (13:12:34). Stored program unchanged at 13:12:45 (`byte11` still `0`).
- Reason (later proven by C1): Cyclic start time comes from bytes 14–15
  (`13:00`, already past at 13:09 save), not row 4's `13:12`.
- Original `ORIG` restored 13:12:51–13:12:55 (`exact=True`); verified pre-auth
  on fresh connection at 13:13:03 (`match_orig=True`); final status
  `58 00 00 00 00 47 00`.

### 2027-01-01 13:14–13:24 (Test C — clock snapshot semantics, raw advertisement, Cyclic resolution, ATT length)

Raw advertisement captured (`B2:90:F2:5C:01:70`, addr_type=0, RSSI `-75 dBm`):
- `02 01 06 12 09 47 4c 37 30 30 31 41 2d 2d 43 46 32 39 30 42 32 00 05 12 06 00 50 00 02 0a 08`
- Decoded AD structures:
  - `0x01` Flags = `06`
  - `0x09` Complete Local Name = `GL7001A--CF290B2` + trailing `00`
  - `0x12` Slave Connection Interval Range = `06 00 50 00` (7.5–100 ms)
  - `0x0a` Tx Power Level = `08` (+8 dBm)
- No 128-bit service UUID AD structure in advertisement data.

C0 — `e8680202` snapshot semantics (13:14:10–13:14:18):
- Fresh connection pre-auth (wall 13:14:10.85): `ts = 00 00 00 00 0d 0c 2f 05`
  (`13:12:47`, wd 5 — stale timestamp from prior session's last `01 02` poke),
  `status = 58 00 00 00 00 47 00` (cached valid status, not zeros).
- Write `01 02` to `e8680201` (ack at wall 13:14:11.07): immediate read `ts1`
  = `00 00 00 00 0d 0e 01 05` (`13:14:01`, ~10 s behind wall clock).
- After 6.5 s sleep with NO `0201` write (wall 13:14:17.72): `ts2` still
  `00 00 00 00 0d 0e 01 05` (`delta_sod = 0`).
- After `e8680102` status read (`58 00 00 00 00 47 00`, no `0201` write):
  `ts3` still `00 00 00 00 0d 0e 01 05`.
- Conclusion: `e8680202` latches device RTC at `0201` writes; between pokes it
  is static. Device clock offset vs container clock stayed ~-10 s (`dev-wall`
  `-10.0` to `-10.8` s across 13:14–13:18).

Wrong-length write enforcement (`e8680101`, handle 14):
- First Test C attempt accidentally built a **21-byte** array and wrote it to
  `e8680101` with `response=True` after idle check passed. Controller rejected
  with ATT error **13**:
  `BluetoothGATTAPIError: Bluetooth GATT Error address=B2:90:F2:5C:01:70 handle=14 error=13 description=Invalid attribute length`.
- Script's `finally` closed valve (already closed, `58 00 00 00 00 47 00`) and
  disconnected cleanly. Verified at 13:18:29 on a fresh connection pre-auth:
  stored program was still untouched `ORIG` (`match_orig=True`).

C1 — Cyclic start `(byte14, byte15)`, row 4 `ff 00`, `delay=0`, live byte11 counter, natural expiry:
- Frame (20 bytes):
  `00 01 00 ff 00 ff 00 ff 00 ff 00 00 03 00 0d 16 00 00 00 00`
  - duration `00 01` = 1 min; mode byte2 = `00` (Cyclic); rows 1–4 all `ff 00`;
    byte11 delay = `0`; byte12 days interval = `3`; byte13 = `0`;
    byte14 = `0x0d` (13), byte15 = `0x16` (22) -> Cyclic start `13:22`.
- Saved at wall 13:18:40–13:18:45 (`exact=True`); after second `01 02` poke
  `ts` bytes read `0d 12 23` (hex for decimal 13, 18, 35 -> **13:18:35** device
  time; bytes are raw binary, so minute `0x12` = 18 and second `0x23` = 35).
  Target `13:22:00` was 203.8 s (~3.4 min) ahead of estimated device clock
  after save (confirms device clock `13:18:36` + 203.8 s ≈ `13:22:00`).
- BLE disconnected 13:18:46 across start; reconnected after start:
  - dev ts `13:22:15` (`wd=5`): `59 00 00 00 2d 47 00` (open, `b1=0`, rem **45 s** = 60−15)
  - dev ts `13:22:19`: `59 00 00 00 29 47 00` (rem 41 s)
  - dev ts `13:22:23`: `59 00 00 00 25 47 00` (rem 37 s)
- Program pair read during run (wall 13:22:36, `equal=True`):
  `00 01 00 ff 00 ff 00 ff 00 ff 00 03 03 00 0d 16 00 00 00 00` -> byte11 =
  `03` (reloaded `0 -> 3` at run trigger!), all other bytes unchanged.
- Close polls with `01 02` refresh: rem 34 s at dev `13:22:26`, 28 s at
  `13:22:32`, 23 s at `13:22:37`, 18 s at `13:22:42`, 12 s at `13:22:48`,
  6 s at `13:22:54`, then closed `58 00 00 00 00 47 00` at dev `13:22:59`
  (closed at `13:23:00`).
- Post-completion program pair (wall 13:23:15, `equal=True`): still
  `… 03 03 00 0d 16 00…` (byte11 stays `3`).
- Proved: bytes 14–15 `(hour, minute)` is the Cyclic start time-of-day (row 4
  `ff 00` irrelevant to Cyclic trigger), non-zero minute works, `delay=0`
  works with ~3.4 min lead, 1-minute Cyclic run runs 60 s and auto-closes,
  `byte11` reloads `0 -> interval` on run trigger.

C — Cyclic hours-interval storage (`cyc-hours-unit-storage`):
- Frame: `00 0f 00 ff 00 ff 00 ff 00 09 00 00 00 03 09 00 00 00 00 00`
  (`byte12=0`, `byte13=3` hours, `byte11=0`, `byte14=9`).
- Stored exact (`exact=True` at 13:23:37) and matched on a **fresh connection
  pre-auth** at 13:23:51 (`match=True`). Execution of hours-unit interval not
  tested (restored original before any start window).

Final restore and end state (13:23:59–13:24:15):
- Restored `ORIG` = `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
  at 13:23:59–13:24:03 (`exact=True`); status `58 00 00 00 00 47 00`.
- Disconnected, connected fresh: **pre-auth** `prog` read at 13:24:15 matched
  `ORIG` (`match_orig=True`); post-`01 02` status `58 00 00 00 00 47 00`
  (closed, unlocked, no Rain Off indicator). BLE disconnected cleanly.

### 2027-01-01 14:22–14:24 (Rain Off set, read, and cancel — live verified)

Script `/tmp/gl-research/test_rainoff.py` (log `/tmp/gl-research/test_rainoff.log`).
Only `e8680201` (`01 02` poke) and `e8680103` (7-byte Write Request,
`response=True`) were written. `e8680101` was **only read**, never written;
`e8680301` was never touched. Each write used preflight poke + ~1.2 s settle +
status check, and post-write status checks at ~+1.2 s and ~+2.7 s (with a second
`01 02` refresh). Valve-open safety abort guard armed throughout (never tripped).

- Preconditions (14:22:18–14:22:20): `prog` = `ORIG` (`match_orig=True`),
  initial `ctrl` readback `00 00 00 00 00 00 00`, initial status after poke
  `58 00 00 00 00 47 00` (`byte6 = 0`).
- Set 1 day (`00 00 01 00 00 00 01` to `e8680103`, written ~14:22:22):
  - +1.2 s status: `58 00 00 00 00 47 01`; `ctrl` readback: `00 00 01 00 00 00 01`.
  - Recheck (+~4 s after write, fresh `01 02` poke): `58 00 00 00 00 47 01`.
  - Disconnected 14:22:28; connected on a **fresh BLE connection** at 14:22:34:
    pre-poke `status` read = `58 00 00 00 00 47 01`, post-poke `status` =
    `58 00 00 00 00 47 01`, `prog` = `ORIG` (`prog_match_orig=True`). Valve
    stayed closed the whole time (`byte0 = 0x58`).
- Cancel #1 via `00 00 02 00 00 00 00` (written inside pre-set3 clean-idle
  step, confirmed 14:22:56): `byte6` transitioned `1 -> 0`, status after poke
  `58 00 00 00 00 47 00` (`byte6 = 0`).
- Set 3 days (`00 00 01 00 00 00 03` to `e8680103`, written ~14:22:56):
  - +1.2 s status `58 00 00 00 00 47 03` (`byte6 = 3`); `ctrl` readback
    `00 00 01 00 00 00 03`; recheck status `58 00 00 00 00 47 03`.
  - Proves status `byte6` carries the numeric day count N (not just a 1/2 flag).
- Cancel #2 with `00 00 02 00 00 00 00` (14:23:09): preflight for the explicit
  cancel test saw `byte6 = 3` and called the script's clean-idle helper, which
  sent `00 00 02 00 00 00 00` -> confirmed `58 00 00 00 00 47 00` at 14:23:09
  (**transitioned `byte6` `3 -> 0`**). Then `write_ctrl` ran its explicit
  `cancel_b2_02_zero` write of `00 00 02 00 00 00 00` at 14:23:09 (now issued
  while `byte6` was already `0`):
  - After explicit write: +1.2 s status `58 00 00 00 00 47 00`, `ctrl` readback
    `00 00 02 00 00 00 00`; recheck status `58 00 00 00 00 47 00` — confirmed
    idempotent when not paused.
- Full set/cancel cycle #2 (14:23:16–14:23:36):
  - Set `00 00 01 00 00 00 01` written 14:23:16 -> `58 00 00 00 00 47 01` at
    14:23:19 and 14:23:22 (`byte6 = 1`).
  - Cancel `00 00 02 00 00 00 00`: preflight clean-idle helper sent it ->
    `58 00 00 00 00 47 00` at 14:23:30 (**transitioned `byte6` `1 -> 0`**), then
    the explicit `roundtrip2 cancel` write of `00 00 02 00 00 00 00` at 14:23:30
    (while already `0`) -> `58 00 00 00 00 47 00` at 14:23:33 and 14:23:36
    (idempotent). `roundtrip2` summary `ok=True`.
- `cancel_b2_01_zero` (`00 00 01 00 00 00 00`) was queued in the script's cancel
  list only if `00 00 02 00 00 00 00` failed; it succeeded every time, so
  `00 00 01 00 00 00 00` was **never sent**.
- Final state verified on a fresh connection at 14:23:51:
  - pre-poke status `58 00 00 00 00 47 00`, post-poke status
    `58 00 00 00 00 47 00` (valve closed, unlocked, no Rain Off).
  - `prog` = `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
    (`match_orig=True`).
  - `e8680103` readback `00 00 02 00 00 00 00` (last command written).
  - BLE disconnected cleanly; proxy stopped; no Rain Off left on the timer.

Total `00 00 02 00 00 00 00` writes to `e8680103` in this session: **5**, of
which **3** transitioned an active Rain Off (`1 -> 0` confirmed 14:22:56,
`3 -> 0` confirmed 14:23:09, `1 -> 0` confirmed 14:23:30) and **2** were
idempotent writes when `byte6` was already `0` (14:23:09 and 14:23:30,
confirmed at 14:23:12/14:23:15 and 14:23:33/14:23:36).

### 2027-01-01 14:30–14:31 (post-Rain-Off read-only persistence & pre-poke cache variability check)

Two short **read-only** sessions (only GATT reads plus `01 02` Write Requests to
`e8680201`; no `e8680101`/`e8680103`/`e8680203` writes, no notifications relied on):

1. Fresh process/connection (~6 min 19 s after 14:23:52 disconnect):
   - Pre-poke (wall ~14:30:11): `prog` = `01 0f 24 06 1e ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00`
     (`ORIG` intact!), `status` = `00 00 00 00 00 00 00` (**all zeros**),
     `ctrl` readback = `00 00 00 00 00 00 00` (**all zeros** — even though the
     last command written at 14:23:30 had read back `00 00 02 00 00 00 00`).
   - `01 02` poke 1 (+1.2 s): `status` = `58 00 00 00 00 47 00`, `ts` =
     `00 00 00 00 0e 1e 01 05` (`0x0e`=14, `0x1e`=30 -> **14:30:01**, wd `5`).
   - `01 02` poke 2 (+1.2 s): `status` = `58 00 00 00 00 47 00`, `ts` =
     `00 00 00 00 0e 1e 03 05` (**14:30:03**, wd `5`) — each `0201` write latches
     a new snapshot (~10.5 s behind wall clock). Post-poke `prog` == pre-poke
     `prog` (`True`). Disconnected cleanly ~14:30:15.
2. Second fresh process/connection (~38 s after previous disconnect, ~39 s
   after its last `01 02` poke):
   - Pre-poke (completed by wall 14:30:53, `prog` read first, then `status`,
     `ctrl`, `ts`): `prog` = `ORIG` exact, **`status` = `00 00 00 00 00 00 00`,
     `ctrl` = `00 00 00 00 00 00 00`, `ts` = `00 00 00 00 00 00 00 00` — all
     zeros**, even though only ~39 s had elapsed since the previous session's
     last poke (and far less than the ~73 s gap at 13:14:10 where pre-poke
     `ts`/`status` WERE non-zero cached values).
   - After one `01 02` poke + 1.2 s settle: `status` = `58 00 00 00 00 47 00`,
     `ts` = `00 00 00 00 0e 1e 2b 05` (`0x2b` = **43** decimal — raw binary, not
     BCD `0x43` — so **14:30:43**, wd `5`; latched at poke ack ~14:30:53.2 wall
     -> device clock ~10.2 s behind wall, matching the consistent -10..-12 s
     offset). Disconnected cleanly at 14:30:54.
- Conclusions:
  - GL7001A stays closed, unlocked, Rain Off `0`, and `ORIG` program stored
    autonomously after all test sessions; Rain Off does not reappear and does
    not corrupt the program.
  - Pre-poke `e8680102`, `e8680103`, and `e8680202` register values on a new
    BLE connection are **not deterministically cached**: all three read
    `00…00` both after >6 min idle AND ~39 s after a prior poke, whereas in
    other fresh connections they returned the last poke's cached values.
    Program `e8680101` was never affected by this and always read exact
    pre-poke. Bridge rule: **poke `01 02` first, require `(byte0 & 0xf0) ==
    0x50` on status, and never act on pre-poke status/clock/command-register
    reads.**


## 14. Safety notes for anyone extending this

- **Seasonal adjustment does not exist on GL7001A.** Never send GL6100's
  seasonal frame (`00 00 02 …` on `20900103`) or hunt for a GL7001A seasonal
  opcode. On `e8680103`, `00 00 02 00 00 00 00` (the first 7 bytes of
  GL6100's seasonal frame!) is **unlock / cancel Rain Off**.
- **Do not blind-fuzz `e8680301`** or send GL6100 `2090…` payloads to GL7001A
  characteristics. `e8680101` is the known 20-byte program record; when writing
  it deliberately, always write a complete, valid, mode-consistent 20-byte
  frame and verify by double readback.
- Keep Galcon BT on phones disconnected during BLE sessions/program writes.
- Never write schedules while a valve run is active, while locked, or during
  an active Rain Off pause unless you explicitly intend to change future
  watering from that state.
- Lock (`00 00 01 00 00 00 ff`) left in effect shows as status `byte6 == 0xff`
  and can block normal operation — always unlock (`00 00 02 00 00 00 00`) in a
  `finally` path after any lock test and verify `byte6 == 0x00`.
- Rain Off and lock share `byte6`: `00 00 01 00 00 00 ff` is **lock**, while
  `00 00 01 00 00 00 <N>` with small `N` (`1`, `3` tested) is Rain Off. Never
  send `N = 255` (`0xff`) as a rain-off day count, and never decode status
  `byte6 == 0xff` as 255 days off. Cancelling Rain Off (`00 00 02 00 00 00 00`)
  is the same command as unlock and therefore also unlocks the timer. Clean
  up test Rain Off pauses in `finally` (`00 00 02 00 00 00 00`) and verify
  `byte6 == 0x00` on a fresh connection.
- Never trust pre-poke `e8680102` status, `e8680202` clock, or `e8680103`
  command-register reads on a fresh BLE connection (they can return either
  stale cached bytes or all zeros). Always write `01 02` to `e8680201`
  first, wait ~1.2 s, and require `(byte0 & 0xf0) == 0x50` on `e8680102` —
  never decode `00 00 00 00 00 00 00` as "valve closed with 0% battery".
- After any valve command, poll `e8680102` (with `e8680201` refresh and settle)
  until the expected state is confirmed; do not trust a single read or
  `e8680103` readback.
- Cyclic specifics (verified live): Cyclic time-of-day is bytes **14–15**
  `(hour, minute)`; for `delay = 0` ("today") that `HH:MM` must still be in the
  future on the **device clock** (sync `e8680203` and verify via poked
  `e8680202`). `byte11` ("Start in" delay) is a **live counter** that reloads
  to the interval count at run trigger — read fresh before editing and do not
  assume a previously saved `0` stays `0`. Cyclic saves can also reset the
  first run (Reference `homebridge`). Hours-unit intervals (`byte13`) are only
  storage-verified, not execution-verified — prefer days-unit intervals or
  Weekly mode for unattended watering unless you verify hours-unit behavior.
- Always capture and be prepared to restore the exact pre-edit 20-byte program
  record.

## Sources and credits

Protocol facts and cross-checks were adapted (in this document's own words)
from public reverse-engineering projects, and then tested/adjusted against
this live GL7001A unit as logged in section 13:

- **eladhay/homebridge-galcon-garden** (MIT License, Copyright (c) 2026 Elad
  Hayun) — <https://github.com/eladhay/homebridge-galcon-garden>
  Explicitly targets the **GL7001A**. Source of the GL7001A program record
  layout, `REFRESH = 01 02` session refresh, verified program write sequence
  (`schedule/weekly_change.py` `Transfer.inspect`, `schedule/program_change.py`
  `record()`), weekday-bit calibration (`diagnostics/schedule_evidence.py`,
  `calendar_reader.py`), Cyclic field labels (`diagnostics/day_reference.py`),
  field observations on Rain Off app display/skip/midnight-clear behavior and
  status byte 6 (`0x01`/`0x02`), its `e8680103` cancellation-register
  observation (`00 00 02 00 00 00 00` after Cancel Rain Off — which pointed to
  `00 00 02 00 00 00 00` as a release frame, verified live here; our Rain Off
  set `00 00 01 00 00 00 <N>` and cancel tests on `e8680103` were designed and
  run by us on this unit), live Cyclic "Start In" counter (`byte11` -> 3 after
  run), and the need to sync/verify next runs on the timer
  (`docs/PROGRAM.md`, `docs/RELEASE.md`). Note its published editor
  conservatively exposes only a narrow subset of single-start whole-hour
  shapes it individually re-verified; that caution is specific to its
  uncertified UI flows, not a limit of the 20-byte record (we validated
  arbitrary full-record writes, 4 start windows, >=60 min durations, and
  non-Start-1/non-Start-4 storage directly). Its private GL7001A Rain Off test
  sender was not published; we did not use or reconstruct it — our Rain Off
  write frames were derived from the `e8680103` lock/unlock selector layout
  and confirmed by live test.

- **alutov/ESP32-R4sGate-for-Redmond** (MIT License, Copyright (c) 2021 Andrey
  Lutov) — <https://github.com/alutov/ESP32-R4sGate-for-Redmond>
  GL9001A support (`DEV_TYP 73`, `e868` family) in `main/r4sGate.h` and
  `main/r4sGate.c`: UUID map (`GLREMOTE_*`), `0xFF` auth pattern, `mkSync`
  `e8680203` time frame (`tm_year/100+19`, `tm_year%100`, month, day, h, m, s,
  `tm_wday` default), `mgl90sw` / `mgl90lk` / `mgl90st` 7-byte valve/lock/status
  sequences, low-battery bit `byte0 & 0x04`, status high nibble `0x90` (9001
  family difference vs GL7001A `0x50`).

- **suborb/GalconController** (GNU GPL v3) —
  <https://github.com/suborb/GalconController>
  Galcon 9001BT Python script and README: `01 02` login, valve open/close
  payloads, status byte 1 manual-vs-program flag ("set if the valve has been
  opened manually (rather than by an irrigation program)"), PIN raw-digit
  encoding. Also forked/cited via `Sujeom/galcon-11000BT-controller` (same
  `e868` profile family on 11000BT).

- **ronshapiro/galcon-home-assistant** — <https://github.com/ronshapiro/galcon-home-assistant>
  (public repo, no license file stated — protocol facts cross-checked only, no
  code copied): `e868` `login` (`0401` PIN digits + `0201` `01 02`), timed open
  `00 03 00 hours minutes 00 00`, close `01 00…`, advertisement 128-bit service
  UUID `e8680100-…` discovery check, `byte0 & 1` open and bytes 2–4 remaining.

- **finassaf/galcon_9001bt_ha** — <https://github.com/finassaf/galcon_9001bt_ha>
  (public repo, no license file stated — facts cross-checked only):
  `WAKE_PAYLOAD = 01 02` with 1.0 s settle before status reads and before
  command verify, re-wake before post-command status read to avoid stale
  cached status, `0103` readback of last command (`manual(60)`), retry/poll
  behavior. Its README claims no BLE schedule on 9001BT — on GL7001A we proved
  `e8680101` is a real executable schedule.

- **sr01/gl9001-esphome** — <https://github.com/sr01/gl9001-esphome>
  (public repo, no license file stated — facts cross-checked only): ESPHome
  `ble_client` node using `01 02` heartbeat to `e8680201`, `00 03` open and
  `01 00` close, `value[0] & 1` open decode.

- **ItayKravitz/galcon-6100bt-esphome** — <https://github.com/ItayKravitz/galcon-6100bt-esphome>
  Used only to cross-check the GL6100 `2090…` side of the comparison table.

- **nightime7/py-galcon-bt-control** (upstream of this repo) —
  <https://github.com/nightime7/py-galcon-bt-control> (this repo's `upstream`
  remote; `origin` is `elad-eyal/py-galcon-bt-control`). GL6100 `2090…`
  protocol reference (`GL6100_BLUETOOTH_PROTOCOL.md`, `control_galcon.py`,
  `galcon_mqtt.py`), including GL6100's 20-byte rain-off frame
  `00 00 01 00 00 00 <days> 00…` on `20900103` and status byte 12 — compared
  against, never sent to, GL7001A.

Also cross-checked against this repository's earlier research notes
(`research/auth_galcon.py` — 9001BT `e8680401` PIN raw digit bytes) and the
GL6100 baseline `GL6100_BLUETOOTH_PROTOCOL.md` / `control_galcon.py` / `galcon_mqtt.py`.
Where the GL7001A differs from the GL9001A/9001BT references (status high
nibble `0x50` vs `0x90`, schedule support on `e8680101`, layout offsets and
mode flag, and Rain Off sharing `byte6` and the `byte2=0x01`/`0x02` selector
family with lock/unlock rather than using status byte 12), those differences
are explicitly documented above.
