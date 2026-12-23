# HemoPi Phase 2 — Implementation Plan & Local-Only Migration

## Milestones
1. **M2-001** — Audit existing network modules, Flutter discovery, watchdog, and Google Drive references; create `docs/phase2/*`.
2. **M2-002–M2-005** — Implement `backend/services/network_state.py` (`NetworkAdapter`, `SimulatedNetworkAdapter`, `NmcliNetworkAdapter`, `NetworkStateManager`) with Ethernet priority, hospital Wi-Fi reconnect backoff, and WPA2-PSK AP fallback hysteresis.
3. **M2-006 / M2-009** — Refine `NetworkManagerService` (PIN enabled by default, fail-closed, no hardcoded PIN), add `GET /api/network/diagnostics` and `GET /api/device/info`, preserve existing routes.
4. **M2-004 (Watchdog)** — Harden `tools/hemopi_network_watchdog.py` with Ethernet link check before AP fallback and WPA2-PSK security when creating AP profile.
5. **M2-007 / M2-008 / M2-010** — Refine Flutter `DeviceService` discovery/validation & `DeviceInfo` status mapping cleanly without redesigning measurement screens.
6. **M2-011** — Completely remove Google Drive integration (`cloud/google_drive.py`, `config/`, `device/controller.py`, `main.py`, `requirements.txt`, tests).
7. **M2-012** — Add deterministic tests covering all 20 required scenarios (no real host network calls).
8. **M2-013** — Final review and Phase 4 physical validation handoff.

## Out of Scope (Deferred)
- Real Raspberry Pi deployment, `nmcli` switching, `hostapd` / AP RF tests, Avahi multicast, hospital VLAN testing → **Phase 4**.
- ML model training & inference → **Phase 3**.
