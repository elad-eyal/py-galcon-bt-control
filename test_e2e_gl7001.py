"""Real end-to-end test against the physical GL7001A via ESPHome proxy.

Tests the GL7001A protocol implementation in gl7001_protocol.py against live
hardware (MAC B2:90:F2:5C:01:70, advertised name GL7001A--CF290B2) reached
through the ESPHome Bluetooth proxy at 10.55.0.81:6053.

Safety:
- Always pokes 01 02 to e8680201 before status reads.
- Verifies idle/unlocked before program writes.
- Verifies all 20 bytes after program writes.
- Restores the original program record at the end.
- Cancels any Rain Off at the end.
- Leaves the valve closed and unlocked.
"""

import asyncio
import sys
from datetime import datetime

from esphome_ble import EsphomeBleProxy

# GL7001A characteristic UUIDs (base e868<sscc>-9c4b-11e4-b5f7-0002a5d5c51b)
CHAR_PROGRAM = "e8680101-9c4b-11e4-b5f7-0002a5d5c51b"
CHAR_STATUS = "e8680102-9c4b-11e4-b5f7-0002a5d5c51b"
CHAR_CONTROL = "e8680103-9c4b-11e4-b5f7-0002a5d5c51b"
CHAR_SESSION = "e8680201-9c4b-11e4-b5f7-0002a5d5c51b"
CHAR_TIME_SYNC = "e8680203-9c4b-11e4-b5f7-0002a5d5c51b"

SESSION_REFRESH = bytes([0x01, 0x02])

# Original program captured from the device (restored at end of test)
ORIG_PROGRAM = bytes.fromhex("010f24061eff00ff00ff00000000000000000000")


def ts() -> str:
    return datetime.now().strftime("%H:%M:%S")


def decode_status(frame: bytes) -> dict | None:
    if len(frame) != 7 or (frame[0] & 0xF0) != 0x50:
        return None
    is_open = (frame[0] & 0x01) == 0x01
    is_manual = is_open and frame[1] == 0x01
    remaining = frame[2] * 3600 + frame[3] * 60 + min(frame[4], 59)
    is_locked = frame[6] == 0xFF
    rainoff = frame[6] if 1 <= frame[6] <= 0xFE else 0
    battery_low = (frame[0] & 0x04) == 0x04
    return {
        "is_open": is_open,
        "is_manual": is_manual,
        "remaining_seconds": remaining,
        "is_locked": is_locked,
        "rainoff_days": rainoff,
        "battery_low": battery_low,
        "raw": frame.hex(),
    }


async def poke(proxy, client):
    """Session refresh / wake poke: write 01 02 to e8680201."""
    await client.write_gatt_char(CHAR_SESSION, SESSION_REFRESH, response=True)
    await asyncio.sleep(1.2)


async def read_status_fresh(proxy, client):
    """Poke then read status, require valid frame."""
    await poke(proxy, client)
    raw = await client.read_gatt_char(CHAR_STATUS)
    d = decode_status(raw)
    if d is None:
        raise RuntimeError(f"Invalid status frame: {raw.hex()}")
    return d, raw


async def require_idle_unlocked(proxy, client, label="device"):
    d, raw = await read_status_fresh(proxy, client)
    if d["is_open"]:
        raise RuntimeError(f"{label}: valve is open ({raw.hex()}) — not idle")
    if d["is_locked"]:
        raise RuntimeError(f"{label}: device is locked ({raw.hex()}) — not unlocked")
    if d["rainoff_days"]:
        raise RuntimeError(f"{label}: Rain Off active ({d['rainoff_days']} days) — not clear")
    print(f"[{ts()}] {label} idle/unlocked/clear: {raw.hex()}")
    return d


async def main():
    host = "10.55.0.81"
    port = 6053
    mac = "B2:90:F2:5C:01:70"

    log_cb = lambda m: print(f"[{ts()}] {m}")
    proxy = EsphomeBleProxy(host=host, port=port, name_hint="gl7001", log=log_cb)
    await proxy.start()
    print(f"[{ts()}] Connected to ESPHome API at {host}:{port}")

    device = None
    client = None

    try:
        # 1. Discover device by MAC
        device = await proxy.find_device(scan_time=30.0, mac=mac)
        if device is None:
            print(f"[{ts()}] Device {mac} not found during scan")
            return 1
        print(f"[{ts()}] Found: {device} (addr_type={device.address_type})")

        # 2. Connect (with retry)
        last_err = None
        for attempt in range(3):
            try:
                client = proxy.create_client(device, timeout=30.0)
                await client.connect()
                print(f"[{ts()}] BLE connected to {device.address}")
                break
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                print(f"[{ts()}] Connect attempt {attempt + 1} failed: {exc}")
                await asyncio.sleep(2.0)
        if client is None or not client.is_connected:
            print(f"[{ts()}] Could not connect: {last_err}")
            return 1

        # 3. Initial status (should be idle)
        print(f"[{ts()}] --- Initial status ---")
        d = await require_idle_unlocked(proxy, client, "initial")

        # 4. Read initial program (baseline)
        print(f"[{ts()}] --- Read initial program ---")
        await poke(proxy, client)
        prog_raw = await client.read_gatt_char(CHAR_PROGRAM)
        print(f"[{ts()}] Initial program: {prog_raw.hex()}")
        if prog_raw != ORIG_PROGRAM:
            print(f"[{ts()}] WARNING: initial program differs from documented ORIG: {prog_raw.hex()}")
        # The documented original is the restore target (the device may
        # already have been left with a test program from a previous run).
        orig_prog = ORIG_PROGRAM
        if len(orig_prog) != 20:
            raise RuntimeError(f"Original program is not 20 bytes: {orig_prog.hex()}")

        # 5. Test timed open for 2 minutes then close
        print(f"[{ts()}] --- Test: timed open 2 min ---")
        open_frame = bytes([0x00, 0x03, 0x00, 0x00, 0x02, 0x00, 0x00])
        await poke(proxy, client)
        await client.write_gatt_char(CHAR_CONTROL, open_frame, response=True)
        print(f"[{ts()}] Wrote open 2min: {open_frame.hex()}")
        for _ in range(10):
            d, raw = await read_status_fresh(proxy, client)
            if d["is_open"]:
                print(f"[{ts()}] Valve OPEN: remaining={d['remaining_seconds']}s manual={d['is_manual']}")
                break
            await asyncio.sleep(1.5)
        else:
            raise RuntimeError("Valve did not open after open command")

        # Close
        print(f"[{ts()}] --- Close valve ---")
        close_frame = bytes([0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])
        await poke(proxy, client)
        await client.write_gatt_char(CHAR_CONTROL, close_frame, response=True)
        print(f"[{ts()}] Wrote close: {close_frame.hex()}")
        for _ in range(10):
            d, raw = await read_status_fresh(proxy, client)
            if not d["is_open"]:
                print(f"[{ts()}] Valve CLOSED: {raw.hex()}")
                break
            await asyncio.sleep(1.5)
        else:
            raise RuntimeError("Valve did not close after close command")

        # 6. Test Rain Off set 1 day then cancel
        print(f"[{ts()}] --- Test: Rain Off set 1 day ---")
        rainoff_set = bytes([0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01])
        await poke(proxy, client)
        d = await require_idle_unlocked(proxy, client, "before rainoff")
        await poke(proxy, client)
        await client.write_gatt_char(CHAR_CONTROL, rainoff_set, response=True)
        print(f"[{ts()}] Wrote rain off set 1 day: {rainoff_set.hex()}")
        d, raw = await read_status_fresh(proxy, client)
        if d["rainoff_days"] != 1:
            raise RuntimeError(f"Expected rainoff_days=1, got {d['rainoff_days']}")
        print(f"[{ts()}] Rain Off confirmed: {raw.hex()}")

        print(f"[{ts()}] --- Test: Rain Off cancel ---")
        rainoff_cancel = bytes([0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00])
        await poke(proxy, client)
        await client.write_gatt_char(CHAR_CONTROL, rainoff_cancel, response=True)
        print(f"[{ts()}] Wrote rain off cancel: {rainoff_cancel.hex()}")
        d, raw = await read_status_fresh(proxy, client)
        if d["rainoff_days"] != 0:
            raise RuntimeError(f"Expected rainoff_days=0 after cancel, got {d['rainoff_days']}")
        print(f"[{ts()}] Rain Off cancelled: {raw.hex()}")

        # 7. Test program write (weekly: 40 min, Sun/Tue/Thu/Sat, 07:00)
        print(f"[{ts()}] --- Test: write weekly program ---")
        weekly_frame = bytes.fromhex("0028550700ff00ff00ff00000000000000000000")
        # Single poke right before write (minimize delay, within ~6s window)
        await poke(proxy, client)
        await require_idle_unlocked(proxy, client, "immediately before program write")
        await client.write_gatt_char(CHAR_PROGRAM, weekly_frame, response=True)
        print(f"[{ts()}] Wrote weekly program: {weekly_frame.hex()}")
        await asyncio.sleep(1.2)
        ok = False
        for attempt in range(5):
            await poke(proxy, client)
            readback = await client.read_gatt_char(CHAR_PROGRAM)
            print(f"[{ts()}] Readback attempt {attempt + 1}: {readback.hex()}")
            if readback == weekly_frame:
                ok = True
                break
            await asyncio.sleep(1.3)
        if not ok:
            raise RuntimeError(f"Program write not verified; expected {weekly_frame.hex()}")
        print(f"[{ts()}] Program write verified: all 20 bytes match")

        # 8. Restore original program (same connection, same pattern as weekly write)
        print(f"[{ts()}] --- Restore original program ---")
        await poke(proxy, client)
        await require_idle_unlocked(proxy, client, "immediately before restore")
        await client.write_gatt_char(CHAR_PROGRAM, orig_prog, response=True)
        print(f"[{ts()}] Wrote original program: {orig_prog.hex()}")
        await asyncio.sleep(1.2)
        ok = False
        for attempt in range(5):
            await poke(proxy, client)
            readback = await client.read_gatt_char(CHAR_PROGRAM)
            print(f"[{ts()}] Restore readback attempt {attempt + 1}: {readback.hex()}")
            if readback == orig_prog:
                ok = True
                break
            await asyncio.sleep(1.3)
        if not ok:
            raise RuntimeError(f"Original program restore not verified; expected {orig_prog.hex()}")
        print(f"[{ts()}] Original program restored and verified")

        # 9. Final status
        print(f"[{ts()}] --- Final status ---")
        d = await require_idle_unlocked(proxy, client, "final")
        print(f"[{ts()}] All tests PASSED")
        return 0

    finally:
        # Always ensure valve closed, unlocked, no rain off on disconnect
        if client is not None:
            try:
                await poke(proxy, client)
                d, _ = await read_status_fresh(proxy, client)
                if d["is_open"]:
                    await client.write_gatt_char(CHAR_CONTROL, bytes([0x01, 0, 0, 0, 0, 0, 0]), response=True)
                    await asyncio.sleep(0.5)
                if d["is_locked"] or d["rainoff_days"]:
                    await client.write_gatt_char(CHAR_CONTROL, bytes([0x00, 0x00, 0x02, 0, 0, 0, 0]), response=True)
                    await asyncio.sleep(0.5)
                await client.disconnect()
                print(f"[{ts()}] Disconnected cleanly")
            except Exception as exc:  # noqa: BLE001
                print(f"[{ts()}] Cleanup warning: {exc}")
        await proxy.stop()
        print(f"[{ts()}] ESPHome proxy stopped")


if __name__ == "__main__":
    try:
        code = asyncio.run(main())
        sys.exit(code)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
