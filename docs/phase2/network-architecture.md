# HemoPi Phase 2 — Network Architecture (Local-First)

## Design Principles
- **Local-first only:** All patient, session, CSV, and diagnostic data stays on local device storage. Google Drive / cloud storage is permanently removed.
- **Zero-CLI staff workflow:** Hospital staff connect using the Flutter app without knowing IP addresses, routers, or Linux commands.
- **Deterministic connectivity priority:**
  1. **Ethernet (`eth0`)** — highest priority wired link when carrier + valid IPv4 exist.
  2. **Configured Wi-Fi (`wlan0` station, `mode: "wifi"`)** — works with any compatible Wi-Fi network (home, hospital, office, personal mobile hotspot). No hardcoded SSIDs, subnets, or credentials.
  3. **HemoPi Setup/Recovery AP (`HemoPi-Setup-<MAC4>`)** — WPA2-PSK protected onboarding/recovery AP when no usable configured link exists. Never auto-destroyed before new Wi-Fi provisioning succeeds with a valid IPv4 lease.
  4. **Manual IP entry** — troubleshooting/recovery fallback inside the Flutter app.
- **Internet independence:** Local patient management, sensor acquisition, session storage, and Flutter-to-HemoPi API communication never require internet access. `wifi_link_connected`, `ip_assigned`, `backend_reachable`, and `internet_available` are tracked separately; missing internet never triggers AP fallback.
- **Mobile hotspot note:** Dynamic DHCP subnets and hotspot restarts are supported automatically. Some phones enforce **client isolation** (blocking peer-to-peer LAN traffic between connected clients); in that case the app reports HemoPi unreachable and advises disabling isolation or using the setup AP / Ethernet.
- **Single source of truth:** `NetworkStateManager` (`backend/services/network_state.py`) owns connectivity state behind an injectable `NetworkAdapter` abstraction (`NmcliNetworkAdapter` on Raspberry Pi, `SimulatedNetworkAdapter` in sandbox tests).

## Multi-Phone & Authorization Model
- Stateless HTTP API: every authorized phone connects independently; one phone disconnecting never interrupts another phone or active sensor acquisition.
- Setup/network-change operations require the device setup PIN (`HEMOPI_REQUIRE_PIN=1` default) with constant-time comparison (`hmac.compare_digest`) and sliding-window rate limiting.
- Hardcoded fallback PINs are prohibited; PIN generation/load fails closed on error.
- Active sensor acquisition runs independently of any single phone's Wi-Fi session. Reconnecting clients fetch persisted state from `GET /api/sessions/{session_id}` without creating duplicate records.

## Physical Verification Boundary
Real `nmcli`, `hostapd`/shared-mode AP, Avahi mDNS, Ethernet link detection, and hospital VLAN/firewall validation are deferred to **Phase 4** on the Raspberry Pi.
