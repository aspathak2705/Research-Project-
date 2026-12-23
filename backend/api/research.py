"""FastAPI routes for Phase 3 research pipeline, lab entry, pairing, registry, and pilot inference."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from backend.config import DATA_DIR
from backend.ml import RESEARCH_DISCLAIMER
from backend.ml.inference import InferenceService
from backend.ml.laboratory import LaboratoryService
from backend.ml.pairing import pair_session_with_lab
from backend.ml.pipeline_service import ResearchPipelineService
from backend.ml.training import ModelRegistry
from backend.services.network_manager import NetworkManagerService

router = APIRouter(prefix="/api/research", tags=["Research ML"])

RESEARCH_DIR = Path(DATA_DIR) / "research"
_PIPELINE = ResearchPipelineService(RESEARCH_DIR)
_LAB_SERVICE = LaboratoryService(RESEARCH_DIR / "laboratory" / "records.json")
_REGISTRY = ModelRegistry(RESEARCH_DIR / "models" / "registry.json")
_INFERENCE = InferenceService(_REGISTRY, RESEARCH_DIR / "predictions" / "history.json")


def require_authenticated_staff(
    request: Request,
    x_hemopi_pin: Optional[str] = Header(default=None, alias="X-HemoPi-PIN"),
    x_staff_id: Optional[str] = Header(default=None, alias="X-Staff-Id"),
) -> str:
    """Authenticate lab write/verify/correct/pair actions via device PIN + staff ID header.

    Uses existing constant-time PIN verification with rate limiting (fails closed).
    Note: Per-user RBAC & TLS/HTTPS remain mandatory Phase 4 prerequisites before
    collecting real patient data over hospital/clinic Wi-Fi.
    """
    client_ip = request.client.host if request.client else "unknown"
    if not x_hemopi_pin or not NetworkManagerService.verify_pin(x_hemopi_pin, client_ip=client_ip):
        raise HTTPException(status_code=401, detail="AUTHENTICATION_REQUIRED")
    if not x_staff_id or not x_staff_id.strip():
        raise HTTPException(status_code=403, detail="STAFF_ID_HEADER_REQUIRED")
    return x_staff_id.strip()


class LabResultCreateRequest(BaseModel):
    anonymised_patient_id: str
    actual_hgb: Optional[float] = None
    actual_rbc: Optional[float] = None
    actual_mch: Optional[float] = None
    hb_unit: str = "g/dL"
    rbc_unit: str = "x10^12/L"
    mch_unit: str = "pg"
    collected_at: str
    lab_source: str
    recorded_by: Optional[str] = None  # Overridden by authenticated X-Staff-Id header
    reference_id: Optional[str] = None
    notes: Optional[str] = None


class LabCorrectRequest(BaseModel):
    reason: str
    actual_hgb: Optional[float] = None
    actual_rbc: Optional[float] = None
    actual_mch: Optional[float] = None


class PairLabRequest(BaseModel):
    lab_record_id: str


@router.get("/models/status")
def get_models_status():
    status = _REGISTRY.status_summary()
    status["disclaimer"] = RESEARCH_DISCLAIMER
    return status


@router.get("/dataset/status")
def get_dataset_status():
    try:
        lab_records = _LAB_SERVICE.list_records()
        return _PIPELINE.get_dataset_snapshot(lab_records)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"STORAGE_ERROR: {exc}")


@router.post("/sessions/{session_id}/process")
def process_research_session(session_id: str):
    try:
        return _PIPELINE.process_session(session_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="RAW_SENSOR_DATA_NOT_FOUND")
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"PROCESSING_STORAGE_ERROR: {exc}")


@router.get("/sessions/{session_id}/features")
def get_research_session_features(session_id: str):
    try:
        data = _PIPELINE.get_session_features(session_id)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"STORAGE_ERROR: {exc}")
    if data is None:
        raise HTTPException(status_code=404, detail="PROCESSED_FEATURES_NOT_FOUND")
    return data


@router.get("/sessions/{session_id}/prediction")
def get_session_prediction(session_id: str):
    history = _INFERENCE.get_history(research_session_id=session_id)
    if history:
        return history[-1]
    feat_data = _PIPELINE.get_session_features(session_id)
    features = feat_data["windows"][0]["features"] if (feat_data and feat_data.get("windows")) else None
    return _INFERENCE.predict(research_session_id=session_id, features=features)


@router.post("/sessions/{session_id}/laboratory-results")
def submit_laboratory_result(
    session_id: str,
    req: LabResultCreateRequest,
    staff_id: str = Depends(require_authenticated_staff),
):
    rec, errors = _LAB_SERVICE.create_record(
        research_session_id=session_id,
        anonymised_patient_id=req.anonymised_patient_id,
        actual_hgb=req.actual_hgb,
        actual_rbc=req.actual_rbc,
        actual_mch=req.actual_mch,
        hb_unit=req.hb_unit,
        rbc_unit=req.rbc_unit,
        mch_unit=req.mch_unit,
        collected_at=req.collected_at,
        lab_source=req.lab_source,
        recorded_by=staff_id,  # Trusted header identity, never client body self-attribution
        reference_id=req.reference_id,
        notes=req.notes,
    )
    if errors:
        raise HTTPException(status_code=400, detail={"errors": errors})
    return rec


@router.get("/sessions/{session_id}/laboratory-results")
def list_session_laboratory_results(session_id: str):
    return {"session_id": session_id, "records": _LAB_SERVICE.list_records(research_session_id=session_id)}


@router.post("/laboratory-results/{record_id}/verify")
def verify_laboratory_result(
    record_id: str,
    staff_id: str = Depends(require_authenticated_staff),
):
    rec = _LAB_SERVICE.verify_record(record_id, verified_by=staff_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Laboratory record not found")
    return rec


@router.post("/laboratory-results/{record_id}/correct")
def correct_laboratory_result(
    record_id: str,
    req: LabCorrectRequest,
    staff_id: str = Depends(require_authenticated_staff),
):
    if not req.reason or not req.reason.strip():
        raise HTTPException(status_code=400, detail="CORRECTION_REASON_REQUIRED")
    rec = _LAB_SERVICE.correct_record(
        record_id,
        corrected_by=staff_id,
        reason=req.reason.strip(),
        actual_hgb=req.actual_hgb,
        actual_rbc=req.actual_rbc,
        actual_mch=req.actual_mch,
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Laboratory record not found")
    return rec


@router.post("/sessions/{session_id}/pair-laboratory")
def pair_session_laboratory(
    session_id: str,
    req: PairLabRequest,
    staff_id: str = Depends(require_authenticated_staff),
):
    session_meta = _PIPELINE.get_session_meta(session_id)
    if session_meta is None:
        raise HTTPException(status_code=404, detail="PROCESSED_SESSION_NOT_FOUND")
    labs = _LAB_SERVICE.list_records(research_session_id=session_id)
    lab_rec = next((r for r in labs if r.get("record_id") == req.lab_record_id), None)
    if lab_rec is None:
        raise HTTPException(status_code=404, detail="LABORATORY_RECORD_NOT_FOUND")

    raw_interval = os.getenv("HEMOPI_PAIRING_MAX_INTERVAL_HOURS", "").strip()
    max_interval: Optional[float] = None
    if raw_interval:
        try:
            max_interval = float(raw_interval)
        except ValueError:
            max_interval = None

    pairing = pair_session_with_lab(
        session_meta={
            "research_session_id": session_id,
            "anonymised_patient_id": session_meta.get("anonymised_patient_id"),
            "timestamp": session_meta.get("timestamp"),
            "provenance": session_meta.get("provenance"),
            "features_valid": session_meta.get("features_valid", False),
        },
        lab_record=lab_rec,
        max_interval_hours=max_interval,
    )
    pairing["paired_by"] = staff_id
    saved, err = _PIPELINE.save_pairing(pairing)
    if err:
        raise HTTPException(status_code=409, detail={"error": err, "existing": saved})
    return saved
