from fastapi import APIRouter, Request
from backend.services.network_manager import NetworkManagerService
from backend.schemas.network import (
    WifiScanResponse,
    WifiConnectRequest,
    WifiConnectResponse,
    NetworkStatusResponse,
    NetworkDiagnosticsResponse,
    WifiDisconnectResponse,
)

router = APIRouter(prefix="/api/network", tags=["Network"])

@router.get("/status", response_model=NetworkStatusResponse)
def network_status():
    return NetworkManagerService.get_network_status()

@router.get("/diagnostics", response_model=NetworkDiagnosticsResponse)
def network_diagnostics():
    return NetworkManagerService.get_network_diagnostics()

@router.get("/wifi", response_model=WifiScanResponse)
def scan_wifi():
    return NetworkManagerService.list_wifi_networks()

@router.post("/wifi/connect", response_model=WifiConnectResponse)
def connect_wifi(req: WifiConnectRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    return NetworkManagerService.connect_wifi(req.ssid, req.password, pin=req.pin, client_ip=client_ip)

@router.post("/wifi/disconnect", response_model=WifiDisconnectResponse)
def disconnect_wifi():
    return NetworkManagerService.disconnect_wifi()
