"""Galcon GL6100 / 6100BT DC4 protocol helpers.

Pure protocol constants, frame builders, and frame decoders for the GL6100
(20-byte frames over the `20900100-bdee-493a-aa74-a8137c9d43f0` service).

This module has no BLE transport dependency. Async BLE functions that need a
connected client (read_schedule, write_schedule, wake_controller, …) remain in
`control_galcon.py` and import the constants/builders from here.
"""

from __future__ import annotations

NAME_HINT = "gl6100"

SERVICE_UUID = "20900100-bdee-493a-aa74-a8137c9d43f0"
CHAR_COMMAND = "20900101-bdee-493a-aa74-a8137c9d43f0"
CHAR_STATUS = "20900102-bdee-493a-aa74-a8137c9d43f0"
CHAR_VALVE = "20900103-bdee-493a-aa74-a8137c9d43f0"
CHAR_PIN = "20900105-bdee-493a-aa74-a8137c9d43f0"
CHAR_POLL = "20900106-bdee-493a-aa74-a8137c9d43f0"

STATUS_POLL = bytes([0x02, 0x00])

SEASONAL_DISABLED_PERCENT = 100
DEFAULT_SEASONAL_PERCENT = 110

# Reported from official-app analysis. The raw LE16 field is live-verified;
# the threshold boundaries and 18 V branch still need hardware confirmation.
BATTERY_LOW_THRESHOLD_9V = 2500
BATTERY_LOW_THRESHOLD_18V = 2947

# After closing one member of a pair, the surviving zone can briefly use this
# compact single-zone form with its countdown in bytes 5-6.
TRANSITIONAL_ZONE_CODES = {0x0F: 1, 0x1F: 2, 0x2F: 3, 0x3F: 4}

DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
WEEKDAY_SLUGS = tuple(name.lower() for name in DAY_NAMES)

VALVE_COUNT = 4


def pin_to_bytes(pin: str) -> bytes:
    """PIN 1234 -> b'\\x01\\x02\\x03\\x04' (raw digit bytes)."""
    return bytes(int(c) for c in pin)


def build_open_payload(zone: int, minutes: int) -> bytes:
    """Valve-open frame (20 bytes). byte1 = 0x80 | zone; bytes 3-5 = h/m/s."""
    hours, remaining_minutes = divmod(minutes, 60)
    frame = bytearray(20)
    frame[0] = 0x00
    frame[1] = 0x80 | zone
    frame[3] = hours
    frame[4] = remaining_minutes
    return bytes(frame)


def build_close_payload(zone: int) -> bytes:
    """Valve-close frame (20 bytes). byte0 = zone."""
    frame = bytearray(20)
    frame[0] = zone
    return bytes(frame)


def build_seasonal_payload(percent: int) -> bytes:
    """Device-wide seasonal adjustment frame (20 bytes). byte2=0x02, byte7=pct."""
    frame = bytearray(20)
    frame[2] = 0x02
    frame[7] = percent & 0xFF
    return bytes(frame)


def decode_seasonal_percent(status: bytes) -> int | None:
    """Return the device-wide seasonal percentage from a status frame."""
    if len(status) < 17:
        return None
    percent = status[16]
    return percent if 0 <= percent <= 250 else None


def decode_battery_status(status: bytes):
    """Return (raw_level, input_volts, threshold, is_low) from a status frame."""
    if len(status) < 12:
        return None
    level = int.from_bytes(status[10:12], "little")
    input_volts = 18 if status[1] & 0x40 else 9
    threshold = BATTERY_LOW_THRESHOLD_18V if input_volts == 18 else BATTERY_LOW_THRESHOLD_9V
    return level, input_volts, threshold, level <= threshold


def decode_device_status_details(status: bytes):
    """Decode controller-wide diagnostic fields from a 20-byte status frame."""
    if len(status) < 17:
        return None
    flags = status[9]
    rainoff_days = max(0, int.from_bytes(status[12:13], "little", signed=True))
    valve_counts = (0, 1, 2, 4, 6, 9, 12, 12)
    return {
        "sensor_wet": bool(flags & 0x01),
        "master_open": bool(flags & 0x02),
        "fertilizer": bool(flags & 0x04),
        "ac_present": bool(flags & 0x08),
        "rainoff_days": rainoff_days,
        "valve_count": valve_counts[status[13] & 0x07],
        "supply_type": "DC" if status[13] & 0x08 else "AC",
        "firmware_version": status[14],
        "signal_strength": status[15] - 256 if status[15] >= 128 else status[15],
    }


def build_rainoff_payload(days: int) -> bytes:
    """Device-wide Rain Off frame (20 bytes). byte2=0x01, byte6=days (0=clear)."""
    frame = bytearray(20)
    frame[2] = 0x01
    frame[6] = days & 0xFF
    return bytes(frame)


def decode_active_zones(value: bytes):
    """Return [(zone, remaining_seconds)] for a GL6100 status frame, or None."""
    if not value or len(value) < 7:
        return None
    status_byte = value[0]
    if status_byte == 0xFF:
        return []
    if status_byte & 0xF0 == 0xF0 and status_byte & 0x0F < 4:
        zone = (status_byte & 0x0F) + 1
        return [(zone, value[2] * 60 + value[3])]
    if status_byte in TRANSITIONAL_ZONE_CODES:
        zone = TRANSITIONAL_ZONE_CODES[status_byte]
        return [(zone, value[5] * 60 + value[6])]
    first_index, second_index = status_byte >> 4, status_byte & 0x0F
    if first_index == second_index and 0 < first_index < 4:
        return [(first_index + 1, max(value[2] * 60 + value[3], value[5] * 60 + value[6]))]
    if first_index < 4 and second_index < 4 and first_index != second_index:
        return [(first_index + 1, value[2] * 60 + value[3]), (second_index + 1, value[5] * 60 + value[6])]
    return None


def modify_schedule(
    record: bytes,
    duration_minutes=None,
    hour=None,
    minute=None,
    days_mask=None,
    cadence_days=None,
    start_in_days=None,
):
    """Return a modified copy of a 20-byte GL6100 schedule record."""
    out = bytearray(record)
    if duration_minutes is not None:
        out[1] = (duration_minutes // 60) & 0xFF
        out[2] = (duration_minutes % 60) & 0xFF
    if days_mask is not None:
        out[4] = days_mask & 0xFF
        if not (days_mask & 0x80):
            # Entering/staying WEEKLY: clear cyclic remnants, or the device
            # rejects the write outright.
            out[11] = 0xFF
            out[12] = 0x00
            out[13] = 0x80
            out[14] = 0x00
    if hour is not None:
        out[5] = hour & 0xFF
    if minute is not None:
        out[6] = minute & 0xFF
    if start_in_days is not None:
        out[13] = (0x80 + start_in_days) & 0xFF
    if cadence_days is not None:
        out[14] = (0xC0 + cadence_days) & 0xFF
    return bytes(out)
