"""Galcon GL7001A protocol helpers.

Pure protocol constants, frame builders, and frame decoders for the GL7001A
single-zone controller (7-byte frames over the `e868xxxx-9c4b-11e4-b5f7-0002a5d5c51b`
vendor profile).

This module has no BLE transport dependency. See `GL7001_BLUETOOTH_PROTOCOL.md`
for the full protocol reference.
"""

from __future__ import annotations

NAME_HINT = "gl7001"

# Vendor UUID base: e868<sscc>-9c4b-11e4-b5f7-0002a5d5c51b
CHAR_PROGRAM = "e8680101-9c4b-11e4-b5f7-0002a5d5c51b"  # 20-byte active program record
CHAR_STATUS = "e8680102-9c4b-11e4-b5f7-0002a5d5c51b"  # 7-byte runtime status
CHAR_CONTROL = "e8680103-9c4b-11e4-b5f7-0002a5d5c51b"  # 7-byte valve/lock/rain-off command
CHAR_SESSION = "e8680201-9c4b-11e4-b5f7-0002a5d5c51b"  # session refresh / wake poke
CHAR_CLOCK = "e8680202-9c4b-11e4-b5f7-0002a5d5c51b"  # 8-byte device-clock snapshot
CHAR_TIME_SYNC = "e8680203-9c4b-11e4-b5f7-0002a5d5c51b"  # 8-byte date/time sync
CHAR_PIN_DISPLAY = "e8680401-9c4b-11e4-b5f7-0002a5d5c51b"  # 4-digit PIN display

SESSION_REFRESH = bytes([0x01, 0x02])

# Seasonal adjustment is not supported by GL7001 hardware; the app exposes it
# as always 100%, read-only.
SEASONAL_ALWAYS_PERCENT = 100
SEASONAL_ALWAYS_ENABLED = False

DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
WEEKDAY_SLUGS = tuple(name.lower() for name in DAY_NAMES)

VALVE_COUNT = 1


# ---------------------------------------------------------------------------
# Status decode
# ---------------------------------------------------------------------------


def is_valid_status(frame: bytes) -> bool:
    """A GL7001 status frame is valid only when high nibble is 0x50 (len 7)."""
    return len(frame) == 7 and (frame[0] & 0xF0) == 0x50


def decode_status(frame: bytes) -> dict | None:
    """Decode a 7-byte GL7001 status frame into a normalized dict.

    Returns None for invalid / all-zero / pre-poke frames.
    """
    if not is_valid_status(frame):
        return None
    is_open = (frame[0] & 0x01) == 0x01
    is_manual = is_open and frame[1] == 0x01
    remaining_seconds = frame[2] * 3600 + frame[3] * 60 + min(frame[4], 59)
    is_locked = frame[6] == 0xFF
    rainoff_days = frame[6] if 1 <= frame[6] <= 0xFE else 0
    battery_low = (frame[0] & 0x04) == 0x04
    battery_percent_candidate = frame[5]
    return {
        "is_open": is_open,
        "is_manual": is_manual,
        "remaining_seconds": remaining_seconds if is_open else 0,
        "is_locked": is_locked,
        "rainoff_days": rainoff_days,
        "battery_low": battery_low,
        "battery_percent_candidate": battery_percent_candidate,
        "raw": frame.hex(),
    }


# ---------------------------------------------------------------------------
# Valve / lock / rain-off command builders (7 bytes)
# ---------------------------------------------------------------------------


def build_open_default() -> bytes:
    """Open with default duration."""
    return bytes([0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00])


def build_open_timed(seconds_total: int) -> bytes:
    """Timed open: byte1=0x03, duration in bytes 3-5 (h/m/s)."""
    hours, rem = divmod(seconds_total, 3600)
    minutes, seconds = divmod(rem, 60)
    return bytes([0x00, 0x03, 0x00, hours & 0xFF, minutes & 0xFF, seconds & 0xFF, 0x00])


def build_open_timed_minutes(minutes: int) -> bytes:
    """Timed open from whole minutes."""
    return build_open_timed(minutes * 60)


def build_close() -> bytes:
    return bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])


def build_lock() -> bytes:
    return bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0xFF])


def build_unlock() -> bytes:
    return bytes([0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00])


def build_rainoff_set(days: int) -> bytes:
    """Set rain off for N days (1..254). Never pass 0xFF (that is lock)."""
    if not 1 <= days <= 0xFE:
        raise ValueError("rain off days must be 1..254 (0xFF is lock)")
    return bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, days & 0xFF])


def build_rainoff_cancel() -> bytes:
    """Cancel rain off / unlock (release frame)."""
    return bytes([0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00])


# ---------------------------------------------------------------------------
# Date/time sync (8 raw binary bytes, weekday Sunday=0)
# ---------------------------------------------------------------------------


def build_time_sync(dt) -> bytes:
    """Build 8-byte time-sync frame from a datetime (local time)."""
    return bytes(
        [
            (dt.year // 100) & 0xFF,
            dt.year % 100,
            dt.month,
            dt.day,
            dt.hour,
            dt.minute,
            dt.second,
            (dt.weekday() + 1) % 7,  # Monday=0..Sunday=6 -> Sunday=0..Saturday=6
        ]
    )


# ---------------------------------------------------------------------------
# Active program record (20 bytes)
# ---------------------------------------------------------------------------


def _duration_bytes(total_minutes: int):
    hours, minutes = divmod(total_minutes, 60)
    return hours & 0xFF, minutes & 0xFF


def build_weekly_program(
    total_minutes: int,
    weekday_mask: int,
    windows: list[tuple[int, int] | None] | None = None,
) -> bytes:
    """Build a clean Weekly 20-byte program record.

    weekday_mask: Sunday-first bitmask (bit0=Sunday ... bit6=Saturday), bit7 clear.
    windows: list of up to 4 (hour, minute) or None for disabled, at offsets 3,5,7,9.
    """
    if not 1 <= weekday_mask <= 0x7F:
        raise ValueError("weekday_mask must be 0x01..0x7F")
    frame = bytearray(20)
    h, m = _duration_bytes(total_minutes)
    frame[0], frame[1] = h, m
    frame[2] = weekday_mask & 0x7F
    wins = windows or [None, None, None, None]
    for i, w in enumerate(wins[:4]):
        pos = 3 + 2 * i
        if w is None:
            frame[pos] = 0xFF
            frame[pos + 1] = 0x00
        else:
            frame[pos] = w[0] & 0xFF
            frame[pos + 1] = w[1] & 0xFF
    # bytes 11-19 stay zero for a clean Weekly record
    return bytes(frame)


def build_cyclic_program(
    total_minutes: int,
    start_in_days: int,
    interval_days: int | None = None,
    interval_hours: int | None = None,
    start_hour: int = 0,
    start_minute: int = 0,
) -> bytes:
    """Build a clean Cyclic 20-byte program record.

    byte2 == 0x00 marks Cyclic mode. Cyclic start time is bytes 14-15.
    Provide either interval_days (byte12) or interval_hours (byte13), not both.
    """
    frame = bytearray(20)
    h, m = _duration_bytes(total_minutes)
    frame[0], frame[1] = h, m
    frame[2] = 0x00  # Cyclic mode marker
    # bytes 3-10 retained/unused for Cyclic trigger -> ff 00 x4
    for pos in (3, 5, 7, 9):
        frame[pos] = 0xFF
        frame[pos + 1] = 0x00
    frame[11] = start_in_days & 0xFF
    if interval_days is not None:
        frame[12] = interval_days & 0xFF
        frame[13] = 0x00
    elif interval_hours is not None:
        frame[12] = 0x00
        frame[13] = interval_hours & 0xFF
    else:
        frame[12] = 0x00
        frame[13] = 0x00
    frame[14] = start_hour & 0xFF
    frame[15] = start_minute & 0xFF
    # bytes 16-19 stay zero
    return bytes(frame)


def decode_program(record: bytes) -> dict | None:
    """Decode a 20-byte GL7001 program record into a dict."""
    if len(record) != 20:
        return None
    total_minutes = record[0] * 60 + record[1]
    mode_byte = record[2]
    windows = []
    for pos in (3, 5, 7, 9):
        h, m = record[pos], record[pos + 1]
        if h == 0xFF:
            windows.append(None)
        else:
            windows.append({"hour": h, "minute": m})
    if mode_byte == 0x00:
        mode = "cyclic"
        days_mask = 0
        start_in_days = record[11]
        interval_days = record[12]
        interval_hours = record[13]
        start_hour = record[14]
        start_minute = record[15]
    elif 1 <= mode_byte <= 0x7F:
        mode = "weekly"
        days_mask = mode_byte & 0x7F
        start_in_days = 0
        interval_days = 0
        interval_hours = 0
        start_hour = 0
        start_minute = 0
    else:
        return None
    return {
        "mode": mode,
        "duration_minutes": total_minutes,
        "days_mask": days_mask,
        "windows": windows,
        "start_in_days": start_in_days,
        "interval_days": interval_days,
        "interval_hours": interval_hours,
        "start_hour": start_hour,
        "start_minute": start_minute,
        "raw": record.hex(),
    }
