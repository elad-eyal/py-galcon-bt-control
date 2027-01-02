"""Unit tests for the GL6100 and GL7001 pure protocol modules."""

import unittest

from gl6100_protocol import (
    build_close_payload,
    build_open_payload,
    build_rainoff_payload,
    build_seasonal_payload,
    decode_active_zones,
    decode_battery_status,
    decode_device_status_details,
    decode_seasonal_percent,
    modify_schedule,
)
from gl7001_protocol import (
    build_close,
    build_cyclic_program,
    build_open_timed_minutes,
    build_rainoff_cancel,
    build_rainoff_set,
    build_time_sync,
    build_weekly_program,
    decode_program,
    decode_status,
    is_valid_status,
)


class TestGl6100Protocol(unittest.TestCase):
    def test_build_open_payload(self):
        # 5 minutes -> 0h 5m
        frame = build_open_payload(1, 5)
        self.assertEqual(len(frame), 20)
        self.assertEqual(frame[0], 0x00)
        self.assertEqual(frame[1], 0x81)
        self.assertEqual(frame[3], 0)
        self.assertEqual(frame[4], 5)
        # 110 minutes -> 1h 50m
        frame = build_open_payload(3, 110)
        self.assertEqual(frame[1], 0x83)
        self.assertEqual(frame[3], 1)
        self.assertEqual(frame[4], 50)

    def test_build_close_payload(self):
        frame = build_close_payload(2)
        self.assertEqual(len(frame), 20)
        self.assertEqual(frame[0], 2)
        self.assertEqual(frame[1:], bytes(19))

    def test_build_seasonal_payload(self):
        frame = build_seasonal_payload(110)
        self.assertEqual(len(frame), 20)
        self.assertEqual(frame[2], 0x02)
        self.assertEqual(frame[7], 110)

    def test_build_rainoff_payload(self):
        frame = build_rainoff_payload(3)
        self.assertEqual(frame[2], 0x01)
        self.assertEqual(frame[6], 3)
        frame = build_rainoff_payload(0)
        self.assertEqual(frame[6], 0)

    def test_decode_active_zones(self):
        self.assertEqual(decode_active_zones(bytes([0xFF]) + bytes(19)), [])
        self.assertIsNone(decode_active_zones(bytes(20)))
        # single active zone 2, 3m 7s remaining -> bytes[2]=3, bytes[3]=7
        frame = bytearray(20)
        frame[0] = 0xF1
        frame[2] = 3
        frame[3] = 7
        self.assertEqual(decode_active_zones(bytes(frame)), [(2, 3 * 60 + 7)])

    def test_decode_seasonal_percent(self):
        frame = bytes(17)
        frame = bytearray(frame)
        frame[16] = 110
        self.assertEqual(decode_seasonal_percent(bytes(frame)), 110)
        frame[16] = 255
        self.assertIsNone(decode_seasonal_percent(bytes(frame)))

    def test_modify_schedule_duration(self):
        record = bytes(20)
        record = bytearray(record)
        record[4] = 0x01  # Sunday weekly
        new = modify_schedule(bytes(record), duration_minutes=90)
        self.assertEqual(new[1], 1)
        self.assertEqual(new[2], 30)

    def test_modify_schedule_weekly_clears_cyclic(self):
        record = bytearray(20)
        record[4] = 0x80  # cyclic
        record[11] = 0x11
        record[13] = 0x90
        record[14] = 0xCA
        new = modify_schedule(bytes(record), days_mask=0x01)
        self.assertEqual(new[11], 0xFF)
        self.assertEqual(new[12], 0x00)
        self.assertEqual(new[13], 0x80)
        self.assertEqual(new[14], 0x00)

    def test_decode_battery_status(self):
        frame = bytearray(12)
        frame[1] = 0x00  # 9V class
        frame[10] = 0x00
        frame[11] = 0x09  # 2304 -> low (<= 2500)
        level, volts, threshold, is_low = decode_battery_status(bytes(frame))
        self.assertEqual(level, 2304)
        self.assertEqual(volts, 9)
        self.assertTrue(is_low)

    def test_decode_device_status_details(self):
        frame = bytearray(17)
        frame[9] = 0x0F  # all flags
        frame[12] = 5
        frame[13] = 0x01  # valve_count index 1 -> 1, no AC bit -> AC
        details = decode_device_status_details(bytes(frame))
        self.assertTrue(details["sensor_wet"])
        self.assertTrue(details["master_open"])
        self.assertTrue(details["fertilizer"])
        self.assertTrue(details["ac_present"])
        self.assertEqual(details["rainoff_days"], 5)
        self.assertEqual(details["valve_count"], 1)
        self.assertEqual(details["supply_type"], "AC")


class TestGl7001Protocol(unittest.TestCase):
    def test_is_valid_status(self):
        self.assertTrue(is_valid_status(bytes([0x58, 0, 0, 0, 0, 0, 0])))
        self.assertFalse(is_valid_status(bytes(7)))
        self.assertFalse(is_valid_status(bytes([0x40, 0, 0, 0, 0, 0, 0])))
        self.assertFalse(is_valid_status(bytes([0x58, 0, 0, 0, 0, 0])))

    def test_decode_status_idle(self):
        frame = bytes([0x58, 0x00, 0x00, 0x00, 0x00, 0x47, 0x00])
        decoded = decode_status(frame)
        self.assertIsNotNone(decoded)
        self.assertFalse(decoded["is_open"])
        self.assertFalse(decoded["is_locked"])
        self.assertEqual(decoded["remaining_seconds"], 0)
        self.assertEqual(decoded["rainoff_days"], 0)
        self.assertFalse(decoded["battery_low"])

    def test_decode_status_open_manual(self):
        # 0x59 open, manual (byte1=1), 00:01:57 remaining
        frame = bytes([0x59, 0x01, 0x00, 0x01, 0x39, 0x47, 0x00])
        decoded = decode_status(frame)
        self.assertTrue(decoded["is_open"])
        self.assertTrue(decoded["is_manual"])
        self.assertEqual(decoded["remaining_seconds"], 1 * 60 + 57)
        self.assertFalse(decoded["is_locked"])

    def test_decode_status_rainoff_and_lock(self):
        frame = bytes([0x58, 0x00, 0x00, 0x00, 0x00, 0x47, 0x03])
        decoded = decode_status(frame)
        self.assertEqual(decoded["rainoff_days"], 3)
        frame = bytes([0x58, 0x00, 0x00, 0x00, 0x00, 0x47, 0xFF])
        decoded = decode_status(frame)
        self.assertTrue(decoded["is_locked"])
        self.assertEqual(decoded["rainoff_days"], 0)

    def test_decode_status_low_battery(self):
        frame = bytes([0x5C, 0x00, 0x00, 0x00, 0x00, 0x47, 0x00])  # bit 0x04 set
        decoded = decode_status(frame)
        self.assertTrue(decoded["battery_low"])

    def test_build_open_timed_minutes(self):
        frame = build_open_timed_minutes(2)
        self.assertEqual(frame, bytes([0x00, 0x03, 0x00, 0x00, 0x02, 0x00, 0x00]))
        frame = build_open_timed_minutes(65)  # 65 minutes = 1h 5m 0s
        self.assertEqual(frame[3], 1)
        self.assertEqual(frame[4], 5)
        self.assertEqual(frame[5], 0)

    def test_build_close(self):
        self.assertEqual(build_close(), bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00]))

    def test_build_lock_unlock(self):
        from gl7001_protocol import build_lock, build_unlock

        self.assertEqual(build_lock(), bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0xFF]))
        self.assertEqual(build_unlock(), bytes([0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00]))

    def test_build_rainoff_set_cancel(self):
        self.assertEqual(build_rainoff_set(3), bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x03]))
        self.assertEqual(build_rainoff_cancel(), bytes([0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00]))
        with self.assertRaises(ValueError):
            build_rainoff_set(0)
        with self.assertRaises(ValueError):
            build_rainoff_set(0xFF)

    def test_build_time_sync(self):
        from datetime import datetime

        dt = datetime(2026, 12, 5, 18, 32, 2)  # Saturday
        frame = build_time_sync(dt)
        # Saturday: weekday()=5 -> (5+1)%7 = 6
        self.assertEqual(list(frame), [0x14, 0x1A, 0x0C, 0x05, 0x12, 0x20, 0x02, 0x06])

    def test_build_weekly_program(self):
        # 40 min, Sun/Tue/Thu/Sat, 07:00 window 1
        mask = 0x01 | 0x04 | 0x10 | 0x40
        frame = build_weekly_program(40, mask, [(7, 0), None, None, None])
        self.assertEqual(len(frame), 20)
        self.assertEqual(frame[0], 0)
        self.assertEqual(frame[1], 40)
        self.assertEqual(frame[2], mask)
        self.assertEqual(frame[3], 7)
        self.assertEqual(frame[4], 0)
        self.assertEqual(frame[5], 0xFF)

    def test_build_cyclic_program(self):
        frame = build_cyclic_program(1, 0, interval_days=3, start_hour=13, start_minute=22)
        self.assertEqual(frame[0], 0)
        self.assertEqual(frame[1], 1)
        self.assertEqual(frame[2], 0x00)
        self.assertEqual(frame[11], 0)
        self.assertEqual(frame[12], 3)
        self.assertEqual(frame[14], 13)
        self.assertEqual(frame[15], 22)

    def test_decode_program_weekly(self):
        # 40 min, mask 0x55 (Sun/Tue/Thu/Sat), 07:00
        mask = 0x01 | 0x04 | 0x10 | 0x40
        record = build_weekly_program(40, mask, [(7, 0), None, None, None])
        decoded = decode_program(record)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["mode"], "weekly")
        self.assertEqual(decoded["duration_minutes"], 40)
        self.assertEqual(decoded["days_mask"], mask)
        self.assertEqual(decoded["windows"][0], {"hour": 7, "minute": 0})
        self.assertIsNone(decoded["windows"][1])

    def test_decode_program_cyclic(self):
        record = build_cyclic_program(1, 0, interval_days=3, start_hour=13, start_minute=22)
        decoded = decode_program(record)
        self.assertEqual(decoded["mode"], "cyclic")
        self.assertEqual(decoded["duration_minutes"], 1)
        self.assertEqual(decoded["interval_days"], 3)
        self.assertEqual(decoded["start_hour"], 13)
        self.assertEqual(decoded["start_minute"], 22)

    def test_decode_program_invalid(self):
        self.assertIsNone(decode_program(bytes(10)))
        # mode_byte (record[2]) 0xFF is neither cyclic (0x00) nor weekly (0x01..0x7F)
        self.assertIsNone(decode_program(bytes([0x00, 0x00, 0xFF]) + bytes(17)))


if __name__ == "__main__":
    unittest.main()
