"""Centralized HemoPi Network State Manager (Phase 2).

Single source of truth for Ethernet, Hospital Wi-Fi, and AP fallback state.
All OS/nmcli interactions go through NetworkAdapter so the complete state
machine is deterministically testable without modifying host networking.
"""

from __future__ import annotations

import logging
import subprocess
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


class NetworkConnectionState(str, Enum):
    INITIALIZING = "INITIALIZING"
    DISCONNECTED = "DISCONNECTED"
    WIFI_CONNECTING = "WIFI_CONNECTING"
    WIFI_CONNECTED = "WIFI_CONNECTED"
    ETHERNET_CONNECTED = "ETHERNET_CONNECTED"
    AP_STARTING = "AP_STARTING"
    AP_ACTIVE = "AP_ACTIVE"
    RECONNECTING = "RECONNECTING"
    DEGRADED = "DEGRADED"
    ERROR = "ERROR"


@dataclass(frozen=True)
class InterfaceSnapshot:
    ethernet_up: bool = False
    ethernet_iface: str = "eth0"
    ethernet_ip: Optional[str] = None
    ethernet_gateway: Optional[str] = None
    wifi_connected: bool = False
    wifi_iface: str = "wlan0"
    wifi_ssid: Optional[str] = None
    wifi_ip: Optional[str] = None
    wifi_gateway: Optional[str] = None
    ap_active: bool = False
    ap_ip: Optional[str] = None
    # Informational only: internet is NEVER required for local HemoPi operation.
    internet_available: Optional[bool] = None


def _is_valid_ipv4(ip: Optional[str]) -> bool:
    if not ip:
        return False
    ip = ip.strip()
    return bool(ip) and not ip.startswith("127.") and not ip.startswith("169.254.")


class NetworkAdapter(ABC):
    """Abstract adapter for OS network probing and transitions."""

    @abstractmethod
    def probe(self) -> InterfaceSnapshot:
        """Return current network interface snapshot without leaking credentials."""

    @abstractmethod
    def connect_wifi(self, ssid: str, password: str, hidden: bool = False) -> tuple[bool, Optional[str]]:
        """Attempt Wi-Fi connection (home, hospital, office, hotspot, etc.). Returns (success, error_code)."""

    @abstractmethod
    def start_ap(self) -> tuple[bool, Optional[str]]:
        """Activate WPA2-PSK protected setup/recovery AP. Returns (success, error_code)."""

    @abstractmethod
    def stop_ap(self) -> bool:
        """Deactivate setup/recovery AP so Ethernet/Wi-Fi can take over."""


class NmcliNetworkAdapter(NetworkAdapter):
    """Production Raspberry Pi adapter backed by NetworkManager (nmcli)."""

    def __init__(
        self,
        wlan_iface: str = "wlan0",
        eth_iface: str = "eth0",
        hotspot_con_name: str = "HemoPi-Setup-Hotspot",
    ) -> None:
        self.wlan_iface = wlan_iface
        self.eth_iface = eth_iface
        self.hotspot_con_name = hotspot_con_name

    def _run(self, args: list[str], timeout: int = 5) -> Optional[subprocess.CompletedProcess]:
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        except Exception as exc:
            logger.debug("nmcli command failed (%s): %s", args[0] if args else "", exc)
            return None

    def _get_iface_ip_and_gw(self, iface: str) -> tuple[Optional[str], Optional[str]]:
        ip_res = self._run(["nmcli", "-g", "IP4.ADDRESS", "device", "show", iface], timeout=3)
        ip = None
        if ip_res and ip_res.returncode == 0 and ip_res.stdout.strip():
            raw = ip_res.stdout.strip().splitlines()[0].split("/")[0].strip()
            if _is_valid_ipv4(raw):
                ip = raw
        gw_res = self._run(["nmcli", "-g", "IP4.GATEWAY", "device", "show", iface], timeout=3)
        gw = None
        if gw_res and gw_res.returncode == 0 and gw_res.stdout.strip():
            raw_gw = gw_res.stdout.strip().splitlines()[0].strip()
            if _is_valid_ipv4(raw_gw):
                gw = raw_gw
        return ip, gw

    def probe(self) -> InterfaceSnapshot:
        eth_up = False
        wifi_up = False
        ap_up = False
        res = self._run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "device"], timeout=3)
        if res and res.returncode == 0:
            for line in res.stdout.strip().splitlines():
                parts = line.split(":")
                if len(parts) < 4:
                    continue
                dev, _dtype, state, con_name = parts[0], parts[1], parts[2].lower(), parts[3]
                if dev == self.eth_iface and state == "connected":
                    eth_up = True
                elif dev == self.wlan_iface and state == "connected":
                    if self.hotspot_con_name in con_name:
                        ap_up = True
                    else:
                        wifi_up = True

        eth_ip, eth_gw = self._get_iface_ip_and_gw(self.eth_iface) if eth_up else (None, None)
        wifi_ip, wifi_gw = self._get_iface_ip_and_gw(self.wlan_iface) if wifi_up else (None, None)
        ap_ip, _ = self._get_iface_ip_and_gw(self.wlan_iface) if ap_up else (None, None)

        ssid = None
        if wifi_up:
            ssid_res = self._run(["nmcli", "-t", "-f", "ACTIVE,SSID", "device", "wifi"], timeout=3)
            if ssid_res and ssid_res.returncode == 0:
                for line in ssid_res.stdout.strip().splitlines():
                    if line.startswith("yes:"):
                        val = line.split(":", 1)[1].strip()
                        if val and val != "--":
                            ssid = val
                        break

        return InterfaceSnapshot(
            ethernet_up=eth_up and _is_valid_ipv4(eth_ip),
            ethernet_iface=self.eth_iface,
            ethernet_ip=eth_ip,
            ethernet_gateway=eth_gw,
            wifi_connected=wifi_up and _is_valid_ipv4(wifi_ip),
            wifi_iface=self.wlan_iface,
            wifi_ssid=ssid,
            wifi_ip=wifi_ip,
            wifi_gateway=wifi_gw,
            ap_active=ap_up,
            ap_ip=ap_ip,
        )

    def connect_wifi(self, ssid: str, password: str, hidden: bool = False) -> tuple[bool, Optional[str]]:
        safe_ssid = ssid.strip()
        if not safe_ssid:
            return False, "INVALID_SSID"
        cmd = ["nmcli", "device", "wifi", "connect", safe_ssid, "password", password]
        if hidden:
            cmd.extend(["hidden", "yes"])
        res = self._run(cmd, timeout=18)
        if res is None:
            return False, "NMCLI_UNAVAILABLE"
        if res.returncode == 0:
            return True, None
        err_text = (res.stderr or res.stdout or "").lower()
        if any(w in err_text for w in ("secrets", "authentication", "password", "bad key", "psk")):
            return False, "INVALID_CREDENTIALS"
        if "timeout" in err_text:
            return False, "CONNECTION_TIMEOUT"
        if any(w in err_text for w in ("not found", "no network")):
            return False, "SSID_NOT_FOUND"
        return False, "CONNECTION_FAILED"

    def start_ap(self) -> tuple[bool, Optional[str]]:
        res = self._run(["nmcli", "connection", "up", self.hotspot_con_name], timeout=20)
        if res is None:
            return False, "NMCLI_UNAVAILABLE"
        if res.returncode == 0:
            return True, None
        return False, "AP_START_FAILED"

    def stop_ap(self) -> bool:
        res = self._run(["nmcli", "connection", "down", self.hotspot_con_name], timeout=10)
        return bool(res and res.returncode == 0)


class NetworkStateManager:
    """Authoritative, thread-safe network state machine with backoff & hysteresis."""

    def __init__(
        self,
        adapter: NetworkAdapter,
        ap_fallback_enabled: bool = False,
        ap_failure_threshold: int = 3,
        max_reconnect_attempts: int = 5,
        base_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 60.0,
        ap_max_cycles: int = 3,
        recovery_hold_seconds: float = 120.0,
    ) -> None:
        self.adapter = adapter
        self.ap_fallback_enabled = ap_fallback_enabled
        self.ap_failure_threshold = ap_failure_threshold
        self.max_reconnect_attempts = max_reconnect_attempts
        self.base_backoff_seconds = base_backoff_seconds
        self.max_backoff_seconds = max_backoff_seconds
        self.ap_max_cycles = ap_max_cycles
        self.recovery_hold_seconds = recovery_hold_seconds

        self._lock = threading.Lock()
        self.state = NetworkConnectionState.INITIALIZING
        self.active_interface: Optional[str] = None
        self.mode: str = "offline"
        self.ip_address: Optional[str] = None
        self.gateway: Optional[str] = None
        self.ssid: Optional[str] = None
        self.last_connected: Optional[str] = None
        self.last_error: Optional[str] = None
        self.reconnect_attempts: int = 0
        self.consecutive_failures: int = 0
        self.ap_cycle_count: int = 0
        self.hold_until: Optional[float] = None
        self._last_snapshot = InterfaceSnapshot()

    def _backoff_seconds(self) -> float:
        exp = max(0, self.reconnect_attempts - 1)
        return min(self.base_backoff_seconds * (2 ** exp), self.max_backoff_seconds)

    def _mark_connected(self, state: NetworkConnectionState, iface: str, mode: str, ip: Optional[str], gw: Optional[str], ssid: Optional[str] = None) -> None:
        self.state = state
        self.active_interface = iface
        self.mode = mode
        self.ip_address = ip
        self.gateway = gw
        self.ssid = ssid
        self.last_connected = datetime.now(timezone.utc).isoformat()
        self.last_error = None
        self.reconnect_attempts = 0
        self.consecutive_failures = 0
        self.hold_until = None

    def refresh(
        self,
        now: float = 0.0,
        configured_ssid: Optional[str] = None,
        configured_password: Optional[str] = None,
        backend_reachable: bool = True,
    ) -> dict:
        """Probe adapter once and advance the deterministic state machine."""
        with self._lock:
            try:
                snap = self.adapter.probe()
            except Exception as exc:
                self.state = NetworkConnectionState.ERROR
                self.last_error = f"PROBE_FAILED: {exc}"
                self.consecutive_failures += 1
                return self._build_status(backend_reachable=backend_reachable)

            self._last_snapshot = snap

            # Priority 1: Ethernet with valid IPv4
            if snap.ethernet_up and _is_valid_ipv4(snap.ethernet_ip):
                if snap.ap_active:
                    self.adapter.stop_ap()
                self._mark_connected(
                    NetworkConnectionState.ETHERNET_CONNECTED,
                    snap.ethernet_iface,
                    "ethernet",
                    snap.ethernet_ip,
                    snap.ethernet_gateway,
                )
                return self._build_status(backend_reachable=backend_reachable)

            # Priority 2: Configured Wi-Fi network (home, hospital, office, hotspot, etc.) with valid IPv4
            if snap.wifi_connected and _is_valid_ipv4(snap.wifi_ip):
                if snap.ap_active:
                    self.adapter.stop_ap()
                self._mark_connected(
                    NetworkConnectionState.WIFI_CONNECTED,
                    snap.wifi_iface,
                    "wifi",
                    snap.wifi_ip,
                    snap.wifi_gateway,
                    ssid=snap.wifi_ssid,
                )
                return self._build_status(backend_reachable=backend_reachable)

            # Priority 3: AP fallback already active
            if snap.ap_active:
                self.state = NetworkConnectionState.AP_ACTIVE
                self.active_interface = snap.wifi_iface
                self.mode = "ap_fallback"
                self.ip_address = snap.ap_ip
                self.gateway = None
                self.ssid = None
                return self._build_status(backend_reachable=backend_reachable)

            # Otherwise primary links unavailable
            self.active_interface = None
            self.ip_address = None
            self.gateway = None
            self.ssid = None
            self.mode = "offline"
            self.consecutive_failures += 1

            # Check anti-flap hold
            if self.hold_until is not None and now < self.hold_until:
                self.state = NetworkConnectionState.DEGRADED
                return self._build_status(backend_reachable=backend_reachable)
            if self.hold_until is not None and now >= self.hold_until:
                self.hold_until = None
                self.ap_cycle_count = 0

            # Attempt bounded Wi-Fi reconnection if credentials configured
            if configured_ssid and configured_password and self.reconnect_attempts < self.max_reconnect_attempts:
                self.reconnect_attempts += 1
                self.state = NetworkConnectionState.RECONNECTING
                ok, err = self.adapter.connect_wifi(configured_ssid, configured_password)
                if ok:
                    resnap = self.adapter.probe()
                    self._last_snapshot = resnap
                    if resnap.wifi_connected and _is_valid_ipv4(resnap.wifi_ip):
                        self._mark_connected(
                            NetworkConnectionState.WIFI_CONNECTED,
                            resnap.wifi_iface,
                            "wifi",
                            resnap.wifi_ip,
                            resnap.wifi_gateway,
                            ssid=resnap.wifi_ssid or configured_ssid,
                        )
                        return self._build_status(backend_reachable=backend_reachable)
                self.last_error = err or "WIFI_RECONNECT_FAILED"

            # Check AP fallback hysteresis
            if self.ap_fallback_enabled and self.consecutive_failures >= self.ap_failure_threshold:
                if self.ap_cycle_count >= self.ap_max_cycles:
                    self.state = NetworkConnectionState.DEGRADED
                    self.hold_until = now + self.recovery_hold_seconds
                    self.last_error = "AP_RECOVERY_HOLD"
                    return self._build_status(backend_reachable=backend_reachable)

                self.state = NetworkConnectionState.AP_STARTING
                ok, err = self.adapter.start_ap()
                if ok:
                    self.ap_cycle_count += 1
                    resnap = self.adapter.probe()
                    self._last_snapshot = resnap
                    self.state = NetworkConnectionState.AP_ACTIVE
                    self.active_interface = resnap.wifi_iface
                    self.mode = "ap_fallback"
                    self.ip_address = resnap.ap_ip
                    self.last_error = None
                else:
                    self.state = NetworkConnectionState.ERROR
                    self.last_error = err or "AP_START_FAILED"
                return self._build_status(backend_reachable=backend_reachable)

            self.state = (
                NetworkConnectionState.DEGRADED
                if self.consecutive_failures < self.ap_failure_threshold
                else NetworkConnectionState.DISCONNECTED
            )
            return self._build_status(backend_reachable=backend_reachable)

    def provision_wifi(
        self,
        ssid: str,
        password: str,
        hidden: bool = False,
        backend_reachable: bool = True,
    ) -> dict:
        """Provision any compatible Wi-Fi network without losing setup AP recovery path.

        If association succeeds but no valid IPv4 DHCP lease is obtained, or if
        authentication fails, attempts to keep/restore AP fallback when enabled.
        """
        with self._lock:
            safe_ssid = ssid.strip()
            if not safe_ssid:
                self.last_error = "INVALID_SSID"
                return self._build_status(backend_reachable=backend_reachable)

            self.state = NetworkConnectionState.WIFI_CONNECTING
            ok, err = self.adapter.connect_wifi(safe_ssid, password, hidden=hidden)
            if ok:
                snap = self.adapter.probe()
                self._last_snapshot = snap
                if snap.wifi_connected and _is_valid_ipv4(snap.wifi_ip):
                    if snap.ap_active:
                        self.adapter.stop_ap()
                    self._mark_connected(
                        NetworkConnectionState.WIFI_CONNECTED,
                        snap.wifi_iface,
                        "wifi",
                        snap.wifi_ip,
                        snap.wifi_gateway,
                        ssid=snap.wifi_ssid or safe_ssid,
                    )
                    return self._build_status(backend_reachable=backend_reachable)
                self.last_error = "DHCP_LEASE_MISSING"
            else:
                self.last_error = err or "CONNECTION_FAILED"

            # Provisioning failed — retain/restore recoverable setup AP if enabled
            if self.ap_fallback_enabled:
                ap_ok, ap_err = self.adapter.start_ap()
                if ap_ok:
                    ap_snap = self.adapter.probe()
                    self._last_snapshot = ap_snap
                    self.state = NetworkConnectionState.AP_ACTIVE
                    self.active_interface = ap_snap.wifi_iface
                    self.mode = "ap_fallback"
                    self.ip_address = ap_snap.ap_ip
                else:
                    self.state = NetworkConnectionState.ERROR
                    self.last_error = f"{self.last_error}; {ap_err or 'AP_RESTORE_FAILED'}"
            else:
                self.state = NetworkConnectionState.DISCONNECTED
            return self._build_status(backend_reachable=backend_reachable)

    def _build_status(self, backend_reachable: bool = True) -> dict:
        snap = self._last_snapshot
        wifi_link = snap.wifi_connected
        ip_assigned = _is_valid_ipv4(self.ip_address)
        return {
            "status": self.state.value,
            "interface": self.active_interface,
            "mode": self.mode,
            "ip_address": self.ip_address,
            "gateway": self.gateway,
            "ssid": self.ssid,
            "wifi_link_connected": wifi_link,
            "ip_assigned": ip_assigned,
            "backend_reachable": backend_reachable,
            "internet_available": snap.internet_available,
            "ap_available": self.ap_fallback_enabled,
            "ap_active": self.state == NetworkConnectionState.AP_ACTIVE,
            "last_connected": self.last_connected,
            "reconnect_attempts": self.reconnect_attempts,
            "last_error": self.last_error,
        }

    def get_diagnostics(self) -> dict:
        with self._lock:
            snap = self._last_snapshot
            return {
                "status": self.state.value,
                "active_interface": self.active_interface,
                "mode": self.mode,
                "ethernet_up": snap.ethernet_up,
                "wifi_connected": snap.wifi_connected,
                "ip_assigned": _is_valid_ipv4(self.ip_address),
                "internet_available": snap.internet_available,
                "ap_active": snap.ap_active,
                "ap_enabled": self.ap_fallback_enabled,
                "ip_address": self.ip_address,
                "gateway": self.gateway,
                "reconnect_attempts": self.reconnect_attempts,
                "backoff_seconds": self._backoff_seconds() if self.reconnect_attempts > 0 else 0.0,
                "last_error": self.last_error,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
