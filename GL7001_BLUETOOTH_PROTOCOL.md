# Galcon GL7001A Bluetooth Protocol Reference

This document describes the reverse-engineered BLE protocol used by the Galcon
GL7001A single-zone Bluetooth irrigation controller. It is based on live
controller testing and public reverse-engineering references for the same
`e868...` vendor profile family.

This is not an official Galcon specification. Values may differ across hardware
or firmware revisions.

## Confidence Labels

| Label | Meaning |
|---|---|
| Confirmed | Observed on a live GL7001A or consistently confirmed across live tests and public GL7001A references. |
| Observed | Seen on a live GL7001A, but not isolated across enough cases to prove every edge case. |
| Reference | Reported by public implementations of the same profile family; not re-tested on this unit. |
| Unknown | No reliable meaning has been established. Preserve the value when writing. |

## Transport

| Property | Value |
|---|---|
| BLE vendor profile | `e868xxxx-9c4b-11e4-b5f7-0002a5d5c51b` |
| Primary services | `e8680100`, `e8680200`, `e8680300`, `e8680400` |
| ATT write style | Write Request (`response=True`) for control/session/program writes |
| Advertisement name | `GL7001A--` prefix (example: `GL7001A--CF290B2`, NUL-padded in AD payload) |
| Advertisement address type | Public (`0`) observed on tested unit; use the discovered address type |
| Pairing | No BLE pairing/PIN exchange required for the tested control/session flow |

Discovery notes:

- The advertised local name is a reliable discovery hint (`GL7001A` prefix).
- The tested unit did not advertise the vendor 128-bit service UUID in its
  advertisement payload; do not require a service-UUID advertisement filter.
- Discovery by MAC address is recommended when the address is known.

## GATT Characteristics

UUIDs use the base `e868<sscc>-9c4b-11e4-b5f7-0002a5d5c51b`.

| Characteristic | Properties | Length | Purpose | Confidence |
|---|---|---:|---|---|
| `00002a00` | Read/Write | 6 | Device name (`Galcon`) | Observed |
| `00002a01` | Read/Write | 2 | Appearance (`00 00`) | Observed |
| `00002a04` | Read | 8 | PPCP (`ff ff ff ff 00 00 ff ff`) | Observed |
| `e8680101` | Read, Write, Write Without Response | 20 | Active program record | Confirmed |
| `e8680102` | Read, Notify | 7 | Runtime status | Confirmed |
| `e8680103` | Read, Write, Write Without Response | 7 | Valve / lock / Rain Off command register | Confirmed |
| `e8680201` | Write, Write Without Response | variable (1-2 bytes used) | Session refresh / wake poke | Confirmed |
| `e8680202` | Read, Notify | 8 | Device-clock snapshot (latched on `e8680201` write) | Confirmed |
| `e8680203` | Write, Write Without Response | 8 | Date/time sync | Confirmed |
| `e8680301` | Write, Write Without Response | unknown | Unknown | Unknown |
| `e8680302` | Read, Notify | 20 | Unknown; observed as 20 zero bytes | Observed |
| `e8680401` | Read, Write, Write Without Response | 8 read / 4 write | PIN display command | Observed |
| `e8680402` | Read, Notify | 6 | Unknown; observed as 6 zero bytes | Observed |

Do not write to unknown characteristics (`e8680301`, `e8680302`, `e8680402`)
without a verified purpose.

## Session And Wake Sequence

The controller is sleepy. Reads and writes should be performed inside an
explicit session.

Safe session sequence:

1. Connect and discover characteristics by UUID.
2. Write `01 02` to `e8680201` (`response=True`).
3. Wait about 1.0 to 1.2 seconds for the controller to settle.
4. Optionally sync date/time by writing 8 bytes to `e8680203`.
5. Read status (`e8680102`) and/or program (`e8680101`).
6. Write command/program frames as needed.
7. After a command, write `01 02` to `e8680201` again before polling status;
   wait ~1.0 second, then read `e8680102`.
8. Poll status until the expected state is observed (status may lag a command
   by a few seconds).
9. Disconnect.

Notes:

- `01 02` is the recommended session-refresh payload (used before status reads
  and before program saves). `ff` was also observed to wake status reads.
- On a fresh connection before the first `e8680201` write, status (`e8680102`),
  clock (`e8680202`), and command readback (`e8680103`) may be stale cached
  values or all zeros. The program record (`e8680101`) was readable before the
  first poke in observed sessions, but using the same poked session for all
  reads is safer.
- A status frame is valid only when `(byte0 & 0xf0) == 0x50` (`0x58`/`0x59`,
  optionally with the low-battery bit set). If a frame is all zeros or has an
  unexpected high nibble, poke `e8680201` and re-read.
- `e8680102`/`0202`/`0302`/`0402` advertise notify, but no unsolicited
  notifications were observed in testing. Use active reads/polls.
## Date/Time Sync (`e8680203`)

Write 8 raw binary bytes (not BCD, not ASCII):

| Byte | Value | Example (2026-12-05 18:32:02 Sat) |
|---:|---|---:|
| 0 | Century (`year / 100`) | `0x14` (20) |
| 1 | Year within century (`year % 100`) | `0x1a` (26) |
| 2 | Month, 1-12 | `0x0c` (12) |
| 3 | Day, 1-31 | `0x05` (5) |
| 4 | Hour, 0-23 | `0x12` (18) |
| 5 | Minute, 0-59 | `0x20` (32) |
| 6 | Second, 0-59 | `0x02` (2) |
| 7 | Weekday, Sunday = 0 (`0`=Sun ... `6`=Sat) | `0x06` (Saturday) |

The device clock is local time with no timezone field. Sync using the garden's
local timezone.

## Device Clock Readback (`e8680202`)

`e8680202` returns an 8-byte clock snapshot.

| Byte | Meaning |
|---:|---|
| 0-3 | Observed as `00 00 00 00` |
| 4 | Hour (0-23) |
| 5 | Minute (0-59) |
| 6 | Second (0-59) |
| 7 | Weekday, Sunday = 0 |

Important: this value is latched when `e8680201` is written. Reading `e8680202`
without a fresh `e8680201` poke may return a stale previous snapshot (or zeros
on some fresh connections). To read current device time, write `01 02` to
`e8680201`, wait briefly, then read `e8680202`.

## Runtime Status (`e8680102`)

Read a 7-byte status frame after a session poke.

| Byte | Bit/value | Meaning | Confidence |
|---:|---|---|---|
| 0 | bit 0 | Valve state: `0` = closed, `1` = open | Confirmed |
| 0 | bit 2 (`0x04`) | Low battery flag | Reference |
| 0 | high nibble | `0x50` for valid GL7001A status frames (`0x58` closed, `0x59` open) | Confirmed |
| 1 | `0x00` / `0x01` | Run source flag: `0x01` = manual BLE run, `0x00` = scheduled run or idle | Observed |
| 2 | `0-23` | Remaining hours | Confirmed |
| 3 | `0-59` | Remaining minutes | Confirmed |
| 4 | `0-59` (`60` possible boundary artefact on default open) | Remaining seconds | Confirmed |
| 5 | `0-100` candidate | Battery percent candidate (`0x47` = 71 observed) | Observed/Hypothesis |
| 6 | `0x00` | Normal (not locked, no Rain Off) | Confirmed |
| 6 | `0x01`-`0xfe` | Rain Off active, value is days remaining | Confirmed |
| 6 | `0xff` | Locked | Confirmed |

Example frames:

| Frame | Meaning |
|---|---|
| `58 00 00 00 00 47 00` | Closed, idle, unlocked, no Rain Off |
| `59 01 00 01 39 47 00` | Open manual run, 00:01:57 remaining |
| `59 00 01 1d 21 47 00` | Open scheduled run, 01:29:33 remaining |
| `58 00 00 00 00 47 01` | Closed, Rain Off 1 day active |
| `58 00 00 00 00 47 03` | Closed, Rain Off 3 days active |
| `58 00 00 00 00 47 ff` | Closed, locked |

Decoding rules:

```text
valid = (status[0] & 0xF0) == 0x50
is_open = valid and ((status[0] & 0x01) == 0x01)
is_manual = is_open and status[1] == 0x01
remaining_seconds = status[2] * 3600 + status[3] * 60 + min(status[4], 59)
is_locked = valid and status[6] == 0xFF
rainoff_days = status[6] if valid and 1 <= status[6] <= 0xFE else 0
battery_low = valid and ((status[0] & 0x04) == 0x04)
```

Do not treat `byte6 == 0xff` as 255 rain-off days. Do not decode all-zero
frames as idle/0% battery.

## Valve / Lock / Rain Off Commands (`e8680103`)

Write 7-byte frames to `e8680103` with `response=True` after a session poke.

| Byte | Meaning |
|---:|---|
| 0 | `0x01` close valve; otherwise `0x00` |
| 1 | Open mode: `0x01` default open, `0x03` timed open; otherwise `0x00` |
| 2 | Selector: `0x00` valve open/close, `0x01` lock/Rain Off set, `0x02` release (unlock/cancel Rain Off) |
| 3 | Duration hours (timed open) |
| 4 | Duration minutes (timed open) |
| 5 | Duration seconds (timed open) |
| 6 | Parameter for selector `0x01`: `0xff` = lock, `1..254` = Rain Off days; `0x00` for release/valve commands |

Confirmed command frames:

| Operation | Frame |
|---|---|
| Open, default duration | `00 01 00 00 00 00 00` |
| Open, timed 2 minutes | `00 03 00 00 02 00 00` |
| Close | `01 00 00 00 00 00 00` |
| Lock | `00 00 01 00 00 00 ff` |
| Unlock | `00 00 02 00 00 00 00` |
| Set Rain Off 1 day | `00 00 01 00 00 00 01` |
| Set Rain Off 3 days | `00 00 01 00 00 00 03` |
| Cancel Rain Off | `00 00 02 00 00 00 00` |

Command notes:

- Timed open is preferred for deterministic durations. The default-open command
  was observed to start a ~75-minute countdown.
- For timed open, set `byte1 = 0x03` and place duration in bytes 3-5.
- Readback of `e8680103` returns the last command written (a command-register
  echo), not live valve state. Use `e8680102` for state.
- Rain Off and lock share status byte 6. Cancel Rain Off and unlock use the
  same release frame (`00 00 02 00 00 00 00`).
- Do not send `0xff` as Rain Off days; `0xff` means lock.
## Active Program Record (`e8680101`)

`e8680101` stores one active 20-byte irrigation program record. The GL7001A is a
single-zone device; there is no zone selector and byte 0 is duration hours (not
a zone number).

Read/write rules:

- Read/write the full 20-byte record.
- Use Write Request (`response=True`) for writes.
- The controller stores program bytes verbatim; the client must construct a
  mode-consistent record.
- Program writes should be done while the valve is idle/unlocked/not in Rain Off.
- Verify by reading `e8680101` twice after writing and comparing all 20 bytes.

### Record Layout

| Byte(s) | Weekly mode (`byte2 != 0x00`) | Cyclic mode (`byte2 == 0x00`) |
|---:|---|---|
| 0 | Duration hours (`0-23`) | Same |
| 1 | Duration minutes (`0-59`) | Same |
| 2 | Weekday bitmask (`0x01`-`0x7F`, bit7 clear) | `0x00` (Cyclic mode marker) |
| 3-4 | Start 1 hour/minute, or `ff 00` disabled | Retained/unused for Cyclic trigger; may be `ff 00` |
| 5-6 | Start 2 hour/minute, or `ff 00` disabled | Retained/unused for Cyclic trigger; may be `ff 00` |
| 7-8 | Start 3 hour/minute, or `ff 00` disabled | Retained/unused for Cyclic trigger; may be `ff 00` |
| 9-10 | Start 4 hour/minute, or `ff 00` disabled | Retained/unused for Cyclic trigger; may be `ff 00` |
| 11 | `0x00` | Start-in days delay (`0` = today when time is still future) |
| 12 | `0x00` | Interval days (`0` when interval unit is hours) |
| 13 | `0x00` | Interval hours (`0` when interval unit is days) |
| 14 | `0x00` | Cyclic start hour |
| 15 | `0x00` | Cyclic start minute |
| 16-19 | `0x00` | `0x00` |

Duration encoding:

```text
frame[0] = total_minutes / 60
frame[1] = total_minutes % 60
total_minutes = frame[0] * 60 + frame[1]
```

### Weekly Mode

- `byte2` is a Sunday-first weekday bitmask:
  - bit 0 = Sunday (`0x01`)
  - bit 1 = Monday (`0x02`)
  - bit 2 = Tuesday (`0x04`)
  - bit 3 = Wednesday (`0x08`)
  - bit 4 = Thursday (`0x10`)
  - bit 5 = Friday (`0x20`)
  - bit 6 = Saturday (`0x40`)
  - bit 7 = keep clear
- Up to 4 start windows are available at bytes 3-10. Each window is
  `(hour, minute)` or `ff 00` when disabled.
- Bytes 11-19 should be zero in a clean Weekly record.

Example (40 min, Sun/Tue/Thu/Sat, 07:00, other windows disabled):

```text
00 28 55 07 00 ff 00 ff 00 ff 00 00 00 00 00 00 00 00 00 00
```

### Cyclic Mode

- `byte2 == 0x00` selects Cyclic mode.
- Cyclic start time is bytes 14-15 (`hour`, `minute`).
- Bytes 3-10 are retained/unused for Cyclic triggering and may be left as
  `ff 00 ff 00 ff 00 ff 00`.
- `byte11` is the start-in-days delay. It is a live counter: after a run
  triggers it is observed to reload to the configured interval value.
- `byte12` is the interval in days when using day intervals; `byte13` is the
  interval in hours when using hour intervals.

Clean Cyclic record (day interval):

```text
frame[0..1] = duration hours/minutes
frame[2]    = 0x00
frame[3..10]= ff 00 ff 00 ff 00 ff 00  (or retained values)
frame[11]   = start_in_days
frame[12]   = interval_days
frame[13]   = 0x00
frame[14]   = start_hour
frame[15]   = start_minute
frame[16..19] = 00 00 00 00
```

Example (1 min, every 3 days, start 13:22, start today when future):

```text
00 01 00 ff 00 ff 00 ff 00 ff 00 00 03 00 0d 16 00 00 00 00
```

Mode-switch hygiene:

- Weekly -> Cyclic: set byte 2 to `0x00` and set bytes 11-15 explicitly; keep
  bytes 16-19 zero.
- Cyclic -> Weekly: set byte 2 to a non-zero weekday mask and clear bytes
  11-19 to zero.

## Program Save Sequence

1. Connect and write `01 02` to `e8680201`; wait ~1.2 s.
2. Read `e8680102` and require an idle, unlocked, non-Rain-Off state: valid
   high nibble `0x50`, valve bit clear, bytes 1-4 zero, and byte 6 `0x00`.
   Byte 5 is battery data and is not part of the idle condition.
3. Optionally read `e8680101` twice to capture a stable baseline.
4. Write the full 20-byte record to `e8680101` with `response=True`.
5. Wait ~1.2 s.
6. Read `e8680101` twice ~1.3 s apart and require both reads to equal the
   written bytes.
7. Read `e8680102` to confirm the valve is still idle.

Do not send partial program records. A wrong-length write can be rejected by ATT
(`Invalid attribute length`) and should be treated as an error.
## PIN Display (`e8680401`)

The controller can display a 4-digit PIN on its screen.

- Write 4 raw digit bytes, one byte per decimal digit.
- Example: PIN `7159` -> `07 01 05 09`.
- This is not ASCII and not a packed BCD/integer PIN.
- Readback was observed as 8 zero bytes.

This PIN display operation is not required for normal BLE control/session flow
on the tested unit.

## Model Notes

- The GL7001A is a single-zone controller. Control and program frames do not
  contain a zone number.
- Status byte 6 carries lock/Rain Off state (`0x00` normal, `1..254` Rain Off
  days remaining, `0xff` locked).

## Unknown / Unverified

- `e8680301` (write-only) purpose.
- `e8680302` (20-byte read/notify) purpose; observed as all zeros.
- `e8680402` (6-byte read/notify) purpose; observed as all zeros.
- Meaning of every possible `(status byte0, byte1)` combination beyond observed
  idle/manual-run/scheduled-run states.
- Battery percentage scaling for `status byte5` (value tracks as a plausible
  percent but was not calibrated against an official display).
- Maximum accepted Rain Off day value.
