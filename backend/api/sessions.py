from fastapi import APIRouter, HTTPException
from backend.services.session_service import SessionBackendService
from backend.schemas.session import SessionCreateRequest, SessionResponse, SessionListResponse

router = APIRouter(prefix="/api/sessions", tags=["Sessions"])

@router.get("", response_model=SessionListResponse)
def list_sessions():
    sessions = SessionBackendService.get_all_sessions()
    return {
        "status": "ok",
        "sessions": sessions
    }

def _error_status_code(error_msg: str) -> int:
    if error_msg.startswith("INVALID_PATIENT_ID"):
        return 400
    if error_msg.startswith("ACQUISITION_BUSY"):
        return 423
    if error_msg.startswith(("HARDWARE_ERROR", "SENSORS_NOT_DETECTED")):
        return 503
    if error_msg.startswith("PERSISTENCE_FAILED"):
        return 500
    if error_msg.startswith(("ACQUISITION_NOT_READY", "SIGNAL_QUALITY_ERROR")):
        return 409
    return 500


@router.post("", response_model=SessionResponse)
def create_session(req: SessionCreateRequest):
    session, error_msg = SessionBackendService.create_session(
        patient_id=req.patient_id,
        demo_mode=req.demo_mode,
    )
    if error_msg:
        raise HTTPException(status_code=_error_status_code(error_msg), detail=error_msg)
    return session

@router.get("/{session_id}", response_model=SessionResponse)
def get_session(session_id: str):
    session = SessionBackendService.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session record not found")
    return session
