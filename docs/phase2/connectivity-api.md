# HemoPi Phase 2 — Connectivity API Specification

All responses strictly omit Wi-Fi passwords, pairing PINs, and patient PII.

## Endpoints

### `GET /api/health`
Existing device & sensor readiness check (`api`, `acquisition_ready`, `reason`, `sensors`).

### `GET /api/device/info`
Lightweight discovery verification endpoint returning device identity:
```json
{
  "device_id": "HemoPi-001",
  "device_name": "HemoPi Portable Analyzer",
  "hostname": "hemopi.local",
  "api_version": "2.0.0",
  "service": "hemopi"
}
```

### `GET /api/network/status`
Backwards-compatible status object powered by `NetworkStateManager`:
- `status`: authoritative `NetworkConnectionState` value
- `interface`: active interface name (e.g. `eth0`, `wlan0`, or `null`)
- `mode`: `ethernet`, `hospital_wifi`, `ap_fallback`, or `offline` (plus legacy `connection_state`, `ssid`, `hotspot_active`, `pairing_required`)
- `ip_address`: active IPv4 address or `""` / `"127.0.0.1"` when offline
- `gateway`: gateway IPv4 if reported by adapter, else `null`
- `backend_reachable`: boolean
- `ap_available`: boolean
- `last_connected`: ISO-8601 UTC timestamp or `null`
- `reconnect_attempts`: integer counter

### `GET /api/network/diagnostics`
Honest live adapter snapshot (never fabricates healthy values):
- `status`, `active_interface`, `ethernet_up`, `wifi_connected`, `ap_active`, `ap_enabled`, `ip_address`, `gateway`, `reconnect_attempts`, `last_error`, `timestamp`

### Existing Wi-Fi Control Endpoints
- `GET /api/network/wifi` — scan available SSIDs (no credentials).
- `POST /api/network/wifi/connect` — connect with PIN verification when `HEMOPI_REQUIRE_PIN` enabled (default `1`). Password masked in all logs/errors.
- `POST /api/network/wifi/disconnect` — disconnect station Wi-Fi.
