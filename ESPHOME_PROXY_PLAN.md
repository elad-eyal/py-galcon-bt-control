# Plan: Run `galcon_mqtt.py` through the remote ESPHome Bluetooth Proxy

## Recon findings

- `10.55.0.81:6053` is reachable and speaks the ESPHome Native API.
  - ESPHome `2026.11.2`
  - API encryption disabled
  - Bluetooth proxy feature flags: `255` (active connections supported)
  - Proxy BLE MAC: `14:63:93:8E:0E:06`
- The Galcon is visible through the proxy:
  - Advertised name: `GL6100--E0FE79`
  - Proxy-reported address: `39:37:45:46:30:45`
  - Address type: `0`
  - RSSI in the test: about `-92 dBm`
- MQTT:
  - `mqtt:1883` works from this environment.
- A GATT connect attempt during recon timed out. The device was advertising weakly, so validation should be done with the Galcon awake/near the proxy. The bridge must handle this with clear retries and errors.

## Recommended approach

Add an optional ESPHome Native API BLE backend directly on top of `aioesphomeapi`, keeping the existing Windows/local `bleak` path as the default.

Do **not** rewrite the Galcon protocol logic. Existing functions such as `read_schedule()`, `write_schedule()`, `write_char()`, and `read_status()` only need an object with the small `BleakClient`-like interface already used by `galcon_mqtt.py`.

I recommend the direct `aioesphomeapi` adapter rather than `bleak-esphome` because:
- `galcon_mqtt.py` only needs connect, disconnect, read, write, and notify.
- It avoids relying on `habluetooth`/`bleak` monkeypatching in a standalone script.
- It keeps the existing local Bluetooth behavior untouched.
- It avoids requiring a local BLE adapter in the dev container.

## Files to add or change

### 1. `requirements.txt`

Add the ESPHome API client, preferably with a Python-version marker so the existing local-only path remains usable on older Python:

```text
aioesphomeapi>=46.33.0; python_version >= "3.11"
```

Note: `aioesphomeapi` currently requires Python 3.11+. Update the README’s “Python 3.10 or newer” statement to explain that the ESPHome proxy backend needs 3.11+.

### 2. New file: `esphome_ble.py`

Create a self-contained backend module with:

- `EsphomeBleDevice`
  - `address`: human-readable MAC string
  - `address_int`: integer address used by `aioesphomeapi`
  - `address_type`
  - `name`
  - `rssi`
  - `__str__()` for logging

- `EsphomeBleProxy`
  - Created with host, port, optional `noise_psk`/password, and scan name hint.
  - `async start()`:
    - Create `aioesphomeapi.APIClient` inside the running event loop.
    - Connect with `await api.connect(login=True)`.
    - Read `device_info()` and store `bluetooth_proxy_feature_flags_compat()`.
    - Optionally use `aioesphomeapi.ReconnectLogic` with `zeroconf_wake=False` to reconnect the API if the proxy reboots or the TCP connection drops.
  - `async stop()`
  - `async find_device(scan_time, mac=None)`:
    - Ensure the API is connected.
    - Subscribe to raw advertisements with `bluetooth_scanner_le_raw_advertisements`.
    - Request active scanning with `api.bluetooth_scanner_set_mode(BluetoothScannerMode.ACTIVE)`.
      - This method is synchronous in current `aioesphomeapi`; do not `await` it.
    - Parse raw advertisement data for AD type `0x09`/`0x08` local name.
    - Match `GL6100` case-insensitively, or match the configured MAC.
    - Restore the previous scanner mode in `finally`.
    - Return an `EsphomeBleDevice`, or `None` on timeout.
  - `create_client(device, timeout, disconnected_callback)`:
    - Return an `EsphomeBleClient`.

- `EsphomeBleClient`
  - Mimics the subset of `bleak.BleakClient` used by the repo:
    - `async connect()`
    - `async disconnect()`
    - `is_connected` property
    - `async read_gatt_char(uuid)`
    - `async write_gatt_char(uuid, payload, response=...)`
    - `async start_notify(uuid, callback)`
    - `async stop_notify(uuid)`
  - On `connect()`:
    - Call `api.bluetooth_device_connect(...)` with the proxy’s feature flags and discovered `address_type`.
    - Wait for the connection result.
    - Call `api.bluetooth_gatt_get_services(address_int)`.
    - Build mappings from normalized UUID to GATT handle.
    - Store the connection callback/unsubscribe handle.
  - On `read_gatt_char()` / `write_gatt_char()`:
    - Resolve UUID to handle and call `api.bluetooth_gatt_read()` / `bluetooth_gatt_write()`.
    - Return/accept `bytes` exactly like bleak.
  - On `start_notify()`:
    - Call `api.bluetooth_gatt_start_notify()` and adapt the callback signature from `(handle, data)` to `(uuid, data)`.
  - On link loss:
    - Mark disconnected.
    - Invoke the supplied `disconnected_callback`.
  - On `disconnect()`:
    - Stop notifications, call `bluetooth_device_disconnect()`, and release connection resources.

- Helper functions:
  - MAC string ↔ integer conversion, including both common byte orders.
  - UUID normalization.
  - Raw AD payload parser for the device name.

Useful `aioesphomeapi` APIs found during recon:

```python
await api.bluetooth_device_connect(
    address_int,
    state_callback,
    timeout=...,
    feature_flags=...,
    address_type=...,
)
await api.bluetooth_gatt_get_services(address_int)
await api.bluetooth_gatt_read(address_int, handle)
await api.bluetooth_gatt_write(address_int, handle, data, response)
await api.bluetooth_gatt_start_notify(address_int, handle, callback)
api.bluetooth_scanner_set_mode(BluetoothScannerMode.ACTIVE)  # sync call
api.subscribe_bluetooth_le_raw_advertisements(callback)
```

### 3. New or refactored BLE backend selection in `galcon_mqtt.py`

Add a small backend abstraction so the bridge does not branch in every method:

- `LocalBleBackend`
  - `find_device()` calls the existing `control_galcon.find_device()`.
  - `create_client()` builds the existing `BleakClient` with `services=[SERVICE_UUID]` and the Windows options currently used.
  - `start()` / `stop()` are no-ops.

- `EsphomeBleBackend`
  - Wraps `EsphomeBleProxy` from `esphome_ble.py`.

Then modify `GalconMqttBridge`:

- Add `self.ble_backend` in `__init__`.
- At the start of `start()`, call `await self.ble_backend.start()`.
- In `_connect_ble()`:
  - Replace direct `find_device()` with `await self.ble_backend.find_device(...)`.
  - Replace direct `BleakClient(...)` construction with `self.ble_backend.create_client(...)`.
  - Keep the existing retry and `start_notify()` logic.
- In `stop()`, call `await self.ble_backend.stop()`.
- Keep `_status_json()` unchanged because both client implementations expose `is_connected`.
- Log the selected backend at startup.

### 4. New CLI/config settings in `galcon_mqtt.py`

Add arguments and config keys:

| Key | Default | Meaning |
|---|---|---|
| `ble_backend` | `local` | `local` or `esphome` |
| `esphome_host` | empty | Proxy IP/hostname, e.g. `10.55.0.81` |
| `esphome_port` | `6053` | ESPHome Native API port |
| `esphome_noise_psk` | empty | Optional API encryption key |
| `esphome_password` | empty | Optional legacy API password |
| `ble_address_type` | `auto` | `auto`, `public`, or `random` |
| `esphome_scan_mode` | `active` | Scanner mode while discovering |

Add these names to the existing config-merge tuple in `main()`.

When `ble_backend=esphome`:
- Require `esphome_host`.
- Use the configured `mac` if present; otherwise discover by advertised `GL6100` name.
- Do not touch the local `bleak` scanner.
- Raise a clear startup error if `aioesphomeapi` is unavailable.

### 5. `galcon_mqtt.example.json`

Add optional keys without changing existing defaults:

```json
{
  "ble_backend": "local",
  "esphome_host": "",
  "esphome_port": 6053,
  "esphome_noise_psk": "",
  "esphome_password": "",
  "ble_address_type": "auto",
  "esphome_scan_mode": "active"
}
```

For this dev environment, the working local config should be an untracked `galcon_mqtt.json` (already gitignored):

```json
{
  "ble_backend": "esphome",
  "esphome_host": "10.55.0.81",
  "esphome_port": 6053,
  "mqtt_host": "mqtt",
  "mqtt_port": 1883,
  "prefix": "galcon_gl6100",
  "mac": "",
  "scan_time": 60,
  "ble_connect_timeout": 60,
  "poll_interval": 30,
  "keep_connected": true,
  "http_host": "127.0.0.1",
  "http_port": 8765
}
```

Do not commit the real MAC/credentials.

### 6. `galcon_mqtt_tray.py`

At minimum, add the new CLI arguments and defaults to `build_args()` so the tray can pass through the new config keys without crashing.

Full tray configuration UI fields for the ESPHome proxy are optional for this goal. If adding them:
- Add `ble_backend`, `esphome_host`, `esphome_port`, and `esphome_noise_psk` to the configuration dialog.
- Keep `local` as the default so existing Windows behavior is unchanged.

### 7. `README.md`

Add a section: **Using an ESPHome Bluetooth Proxy**

Document:

- The bridge can run on Linux or in a container with no local Bluetooth adapter.
- Required proxy firmware: ESPHome with `bluetooth_proxy:` and Native API enabled.
- Config example for `ble_backend=esphome`.
- Optional API encryption configuration.
- Discovery is by advertised `GL6100` name; `mac` is optional.
- The dev-container command using `mqtt` and port `1883`.
- Note the `1833` discrepancy if relevant.
- Update the Python requirement to mention 3.11+ for the ESPHome backend.

### 8. `setup_msi.py`

If the ESPHome backend should be included in the Windows MSI build:

- Add `"aioesphomeapi"` to `build_exe_options["packages"]`.
- Add `"esphome_ble"` to `includes` if it is imported dynamically.
- Keep the local backend as the default, so existing Windows users do not need a proxy.

### 9. Optional: `research/probe_esphome_galcon.py`

Add a standalone diagnostic script that:

1. Connects to `10.55.0.81:6053`.
2. Enables active scanning.
3. Prints advertisements and identifies `GL6100...`.
4. Connects to the Galcon through the proxy.
5. Reads and prints the Galcon GATT service/characteristic map.
6. Writes `02 00` to `20900106` and reads `20900102`.

This is useful because the current recon scan found the device but the GATT connection timed out; this script isolates whether the issue is proxy reachability, device wake state, or GATT connectivity.

### 10. `CHANGELOG.md`

Add an entry for the new optional ESPHome Bluetooth Proxy backend.

## Runtime flow after implementation

1. `galcon_mqtt.py` loads `galcon_mqtt.json` and CLI overrides.
2. It starts MQTT and the selected BLE backend.
3. On startup refresh or an MQTT command:
   - If no Galcon device is known, the ESPHome backend scans through the proxy.
   - It creates an `EsphomeBleClient` for the discovered address.
   - The client connects, discovers the vendor GATT service, maps UUIDs to handles, and starts status notifications.
4. Existing Galcon protocol functions run unchanged against the shim client.
5. Existing disconnect/idle behavior remains:
   - `keep_connected=false`: disconnect after commands unless `idle_grace` keeps the link alive.
   - `keep_connected=true`: maintain the proxy BLE link.

## Verification plan

1. Install dependencies:
   ```bash
   uv pip install --system -r requirements.txt
   ```
   (when running inside devcontainer, for example $USER is vscode - you may need sudo to run uv pip install successfully)

2. Compile-check:
   ```bash
   python -m py_compile galcon_mqtt.py esphome_ble.py
   ```
   
3. Run the optional probe:
   ```bash
   python research/probe_esphome_galcon.py --host 10.55.0.81
   ```
   Confirm the Galcon address, address type, and a successful GATT read.
4. Start the bridge:
   ```bash
   python galcon_mqtt.py \
     --ble-backend esphome \
     --esphome-host 10.55.0.81 \
     --esphome-port 6053 \
     --mqtt-host mqtt \
     --mqtt-port 1883 \
     --poll-interval 30 \
     --keep-connected \
     --http-port 8765
   ```
5. Verify MQTT:
   ```bash
   docker compose exec mqtt mosquitto_sub -h localhost -t 'galcon_gl6100/#' -v
   ```
   or use a small `paho-mqtt` subscriber from the app container.
6. Verify HTTP:
   ```bash
   curl http://127.0.0.1:8765/api/status
   ```
7. Publish a refresh:
   ```bash
   mosquitto_pub -h mqtt -t galcon_gl6100/refresh -m refresh
   ```
8. Only after status/program reads work, test a valve command if safe.

## Risks and open issues

- **Weak BLE signal:** the Galcon was seen at about `-92 dBm` and the connect attempt timed out. Place the proxy closer or wake the controller before retrying. The bridge should log this clearly.
- **Address type:** discovery reports address type `0`; if direct connection with a configured MAC fails, try `ble_address_type: random` or let discovery supply the type.
- **API reconnects:** a proxy reboot or TCP drop must not permanently break the bridge. Use `ReconnectLogic` or a simple “reconnect on next operation” guard.
- **Connection slots:** ESPHome proxies have a limited number of active BLE connections. Always call `bluetooth_device_disconnect()` on errors and timeouts.
- **Python version:** `aioesphomeapi` requires Python 3.11+. The dev container uses 3.13, so this is fine; Windows source users on 3.10 need to stay on the local backend.
- **MQTT port:** the environment currently exposes MQTT on `1883`, not `1833`. Use `1883` unless the compose file is changed.

## Out of scope for this change

- Rewriting the Galcon BLE protocol or scheduling logic.
- Adding ESPHome proxy support to `galcon_gui.py` or `control_galcon.py` CLI.
- BLE pairing or enrollment changes; the bridge uses the existing application-level Galcon protocol.
- Flashing or configuring the ESPHome proxy itself.
