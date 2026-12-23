"""FastAPI routes for Phase 3 research pipeline, lab entry, pairing, registry, and pilot inference."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.api.auth import get_current_staff
from backend.config import DATA_DIR
from backend.ml import RESEARCH_DISCLAIMER
from backend.ml.inference import InferenceService
from backend.ml.laboratory import LaboratoryService
from backend.ml.pairing import pair_session_with_lab
from backend.ml.pilot_estimator import PilotEstimationEngine
from backend.ml.pipeline_service import ResearchPipelineService
from backend.ml.training import ModelRegistry
from backend.services.auth_service import AuthenticatedStaff, StaffRole

router = APIRouter(prefix="/api/research", tags=["Research ML"])

RESEARCH_DIR = Path(DATA_DIR) / "research"
_PIPELINE = ResearchPipelineService(RESEARCH_DIR)
_LAB_SERVICE = LaboratoryService(RESEARCH_DIR / "laboratory" / "records.json")
_REGISTRY = ModelRegistry(RESEARCH_DIR / "models" / "registry.json")
_INFERENCE = InferenceService(_REGISTRY, RESEARCH_DIR / "predictions" / "history.json")
_PILOT = PilotEstimationEngine(RESEARCH_DIR / "pilot" / "estimates.json")


def _require_role(staff: AuthenticatedStaff, allowed: set[StaffRole]) -> AuthenticatedStaff:
    if staff.role not in allowed:
        raise HTTPException(status_code=403, detail="INSUFFICIENT_ROLE")
    return staff


def require_research_staff(staff: AuthenticatedStaff = Depends(get_current_staff)) -> AuthenticatedStaff:
    """Any authenticated admin, research_staff, or lab_verifier."""
    return _require_role(staff, {StaffRole.ADMIN, StaffRole.RESEARCH_STAFF, StaffRole.LAB_VERIFIER})


def require_lab_verifier(staff: AuthenticatedStaff = Depends(get_current_staff)) -> AuthenticatedStaff:
    """Only independently authorized lab_verifier or admin may verify or correct lab records."""
    return _require_role(staff, {StaffRole.ADMIN, StaffRole.LAB_VERIFIER})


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
    staff: AuthenticatedStaff = Depends(require_research_staff),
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
        recorded_by=staff.staff_id,  # Server-derived from verified bearer token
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
    staff: AuthenticatedStaff = Depends(require_lab_verifier),
):
    existing = next((r for r in _LAB_SERVICE.list_records() if r.get("record_id") == record_id), None)
    if existing is None:
        raise HTTPException(status_code=404, detail="Laboratory record not found")
    # Enforce independent verification (no self-verification by submitter unless admin)
    if existing.get("recorded_by") == staff.staff_id and staff.role != StaffRole.ADMIN:
        raise HTTPException(status_code=403, detail="SELF_VERIFICATION_FORBIDDEN")
    rec = _LAB_SERVICE.verify_record(record_id, verified_by=staff.staff_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Laboratory record not found")
    return rec


@router.post("/laboratory-results/{record_id}/correct")
def correct_laboratory_result(
    record_id: str,
    req: LabCorrectRequest,
    staff: AuthenticatedStaff = Depends(require_lab_verifier),
):
    if not req.reason or not req.reason.strip():
        raise HTTPException(status_code=400, detail="CORRECTION_REASON_REQUIRED")
    rec = _LAB_SERVICE.correct_record(
        record_id,
        corrected_by=staff.staff_id,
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
    staff: AuthenticatedStaff = Depends(require_research_staff),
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
    pairing["paired_by"] = staff.staff_id
    saved, err = _PIPELINE.save_pairing(pairing)
    if err:
        raise HTTPException(status_code=409, detail={"error": err, "existing": saved})
    return saved


# --- Pathway A: Independent Pilot Estimation Engine Endpoints ---

@router.get("/pilot/status")
def get_pilot_status():
    return _PILOT.get_status()


@router.get("/pilot/dataset-analysis")
def get_pilot_dataset_analysis():
    summary_path = Path(__file__).resolve().parents[2] / "docs" / "pilot" / "comparison_dataset_summary.json"
    if not summary_path.exists():
        raise HTTPException(status_code=404, detail="COMPARISON_SUMMARY_NOT_FOUND")
    import json
    return json.loads(summary_path.read_text(encoding="utf-8"))


@router.post("/sessions/{session_id}/pilot-estimate")
def run_pilot_estimate(
    session_id: str,
    staff: AuthenticatedStaff = Depends(require_research_staff),
):
    feat_data = _PIPELINE.get_session_features(session_id)
    if feat_data is None:
        return _PILOT.estimate(
            research_session_id=session_id,
            anonymised_patient_id="UNKNOWN",
            features=None,
            signal_quality_ok=True,
            persist=False,
        )
    proc = feat_data["processing"]
    windows = feat_data.get("windows") or []
    features = windows[0].get("features") if windows else None
    return _PILOT.estimate(
        research_session_id=session_id,
        anonymised_patient_id=proc.get("anonymised_patient_id", "UNKNOWN"),
        features=features,
        signal_quality_ok=bool(proc.get("features_valid", False)),
        provenance=proc.get("provenance", "physical_sensor"),
        persist=True,
    )


@router.get("/sessions/{session_id}/pilot-estimate")
def get_pilot_estimate(session_id: str):
    est = _PILOT.get_session_estimate(session_id)
    if est is not None:
        return est
    return _PILOT.estimate(
        research_session_id=session_id,
        anonymised_patient_id="UNKNOWN",
        features=None,
        persist=False,
    )


@router.get("/pilot/evaluation")
def get_pilot_evaluation():
    return _PILOT.evaluate_against_labs(_LAB_SERVICE.list_records())
