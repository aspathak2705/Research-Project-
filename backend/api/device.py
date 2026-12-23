from fastapi import APIRouter
from backend.services.device_service import DeviceBackendService
from backend.services.network_manager import NetworkManagerService
from backend.schemas.device import DeviceStatusResponse
from backend.schemas.network import DeviceInfoResponse

router = APIRouter(prefix="/api/device", tags=["Device"])

@router.get("/status", response_model=DeviceStatusResponse)
def get_device_status():
    return DeviceBackendService.get_device_status()

@router.get("/info", response_model=DeviceInfoResponse)
def get_device_info():
    return {
        "device_id": "HemoPi-001",
        "device_name": "HemoPi Portable Analyzer",
        "hostname": NetworkManagerService.get_hostname(),
        "api_version": "2.0.0",
        "service": "hemopi",
    }
