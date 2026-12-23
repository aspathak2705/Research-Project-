"""FastAPI routes for Phase 3 research pipeline, lab entry, registry, and pilot inference."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.config import DATA_DIR
from backend.ml import RESEARCH_DISCLAIMER
from backend.ml.inference import InferenceService
from backend.ml.laboratory import LaboratoryService
from backend.ml.training import ModelRegistry, audit_dataset_readiness

router = APIRouter(prefix="/api/research", tags=["Research ML"])

RESEARCH_DIR = Path(DATA_DIR) / "research"
_LAB_SERVICE = LaboratoryService(RESEARCH_DIR / "laboratory" / "records.json")
_REGISTRY = ModelRegistry(RESEARCH_DIR / "models" / "registry.json")
_INFERENCE = InferenceService(_REGISTRY, RESEARCH_DIR / "predictions" / "history.json")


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
    recorded_by: str
    reference_id: Optional[str] = None
    notes: Optional[str] = None


class LabVerifyRequest(BaseModel):
    verified_by: str


@router.get("/models/status")
def get_models_status():
    status = _REGISTRY.status_summary()
    status["disclaimer"] = RESEARCH_DISCLAIMER
    return status


@router.get("/dataset/status")
def get_dataset_status():
    lab_records = _LAB_SERVICE.list_records()
    audit = audit_dataset_readiness([])
    audit["laboratory_records_entered"] = len(lab_records)
    audit["laboratory_records_verified"] = sum(1 for r in lab_records if r.get("state") == "verified")
    audit["training_eligible"] = False
    audit["blocking_reason"] = "NO_PAIRED_PHYSICAL_SENSOR_AND_VERIFIED_LAB_RECORDS"
    return audit


@router.get("/sessions/{session_id}/prediction")
def get_session_prediction(session_id: str):
    history = _INFERENCE.get_history(research_session_id=session_id)
    if history:
        return history[-1]
    return _INFERENCE.predict(research_session_id=session_id, features=None)


@router.post("/sessions/{session_id}/laboratory-results")
def submit_laboratory_result(session_id: str, req: LabResultCreateRequest):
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
        recorded_by=req.recorded_by,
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
def verify_laboratory_result(record_id: str, req: LabVerifyRequest):
    rec = _LAB_SERVICE.verify_record(record_id, verified_by=req.verified_by)
    if rec is None:
        raise HTTPException(status_code=404, detail="Laboratory record not found")
    return rec
