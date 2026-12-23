from pydantic import BaseModel, Field
from typing import List, Optional

class WifiNetworkInfo(BaseModel):
    ssid: str
    signal_strength: int = Field(..., ge=0, le=100)
    secured: bool

class WifiScanResponse(BaseModel):
    status: str
    code: str = "SUCCESS"
    networks: List[WifiNetworkInfo]

class WifiConnectRequest(BaseModel):
    ssid: str
    password: str
    pin: Optional[str] = None  # Device setup PIN for authorization
    hidden: bool = False  # Support hidden SSIDs where OS allows

class WifiConnectResponse(BaseModel):
    status: str
    code: str
    connection_state: str
    message: Optional[str] = None
    ip_address: Optional[str] = None
    target_ssid: Optional[str] = None

class NetworkStatusResponse(BaseModel):
    hostname: str
    ip_address: str
    connection_state: str
    mode: Optional[str] = "STATION"  # STATION or HOTSPOT (legacy compat)
    ssid: Optional[str] = None
    hotspot_active: bool = False
    pairing_required: bool = False
    # Phase 2 authoritative NetworkStateManager fields (internet strictly optional)
    status: Optional[str] = None
    interface: Optional[str] = None
    gateway: Optional[str] = None
    wifi_link_connected: bool = False
    ip_assigned: bool = False
    backend_reachable: bool = True
    internet_available: Optional[bool] = None
    ap_available: bool = False
    last_connected: Optional[str] = None
    reconnect_attempts: int = 0


class NetworkDiagnosticsResponse(BaseModel):
    status: str
    active_interface: Optional[str] = None
    mode: str
    ethernet_up: bool
    wifi_connected: bool
    ip_assigned: bool = False
    internet_available: Optional[bool] = None
    ap_active: bool
    ap_enabled: bool
    ip_address: Optional[str] = None
    gateway: Optional[str] = None
    reconnect_attempts: int
    backoff_seconds: float
    last_error: Optional[str] = None
    timestamp: str


class SetupApStatusResponse(BaseModel):
    ap_enabled: bool
    ap_active: bool
    ap_ip: Optional[str] = None
    ssid_prefix: str = "HemoPi-Setup-"
    security: str = "WPA2-PSK"


class DeviceInfoResponse(BaseModel):
    device_id: str
    device_name: str
    hostname: str
    api_version: str
    service: str = "hemopi"

class WifiDisconnectResponse(BaseModel):
    status: str
    code: str
    message: Optional[str] = None
