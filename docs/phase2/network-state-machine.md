# HemoPi Phase 2 — Network State Machine

## Authoritative States (`NetworkConnectionState`)
- `INITIALIZING` — Manager created; initial interface probe pending.
- `DISCONNECTED` — No valid Ethernet, Wi-Fi station, or AP interface active.
- `WIFI_CONNECTING` — Station Wi-Fi association / DHCP in progress.
- `WIFI_CONNECTED` — `wlan0` connected with valid non-link-local IPv4.
- `ETHERNET_CONNECTED` — `eth0` connected with valid non-link-local IPv4 (takes priority over Wi-Fi).
- `AP_STARTING` — Fallback AP activation in progress.
- `AP_ACTIVE` — WPA2-PSK fallback AP running (`192.168.4.1`).
- `RECONNECTING` — Bounded exponential-backoff retry after temporary loss.
- `DEGRADED` — Interface up or link degraded, awaiting grace period before fallback.
- `ERROR` — Adapter failure or AP startup error (backoff before next attempt).

## Priority & Transition Rules
1. `ETHERNET_CONNECTED` overrides Wi-Fi and triggers clean return from AP if active.
2. `WIFI_CONNECTED` overrides AP fallback and resets reconnection/failure counters.
3. Temporary primary loss moves to `DEGRADED` / `RECONNECTING` with bounded retries and exponential backoff before triggering AP fallback (`ap_failure_threshold`).
4. AP fallback activates only when `ap_fallback_enabled=True` and primary links remain down past threshold; never flaps on single transient drops.
5. `ap_max_cycles` + recovery hold prevent rapid Wi-Fi ↔ AP oscillation.
6. Active sensor acquisition is never cancelled by interface transitions.
