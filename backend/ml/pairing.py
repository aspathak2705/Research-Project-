"""Defensible sensor-to-laboratory pairing for supervised research datasets."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from backend.ml.schemas import LabRecordState, PairingStatus


def _parse_iso(ts: str | None) -> Optional[datetime]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


def pair_session_with_lab(
    *,
    session_meta: dict[str, Any],
    lab_record: dict[str, Any],
    max_interval_hours: Optional[float] = None,
) -> dict[str, Any]:
    """Evaluate whether a sensor session and lab record form a valid supervised pair.

    Never auto-pairs blindly by patient ID alone. When the study protocol does not
    define ``max_interval_hours``, leaves the record as PENDING_REVIEW.
    """
    reasons: list[str] = []

    if session_meta.get("provenance") != "physical_sensor":
        reasons.append("SYNTHETIC_OR_UNVERIFIED_SENSOR_PROVENANCE")
    if session_meta.get("research_session_id") != lab_record.get("research_session_id"):
        reasons.append("SESSION_ID_MISMATCH")
    if session_meta.get("anonymised_patient_id") != lab_record.get("anonymised_patient_id"):
        reasons.append("PATIENT_ID_MISMATCH")
    if not session_meta.get("features_valid", False):
        reasons.append("INVALID_OR_MISSING_SENSOR_FEATURES")
    if lab_record.get("state") != LabRecordState.VERIFIED.value:
        reasons.append("LAB_RECORD_NOT_VERIFIED")
    if lab_record.get("actual_hgb") is None and lab_record.get("actual_rbc") is None:
        reasons.append("MISSING_SUPERVISED_TARGETS")

    if reasons:
        return {
            "status": PairingStatus.REJECTED.value,
            "research_session_id": session_meta.get("research_session_id"),
            "lab_record_id": lab_record.get("record_id"),
            "reasons": reasons,
        }

    if max_interval_hours is None:
        return {
            "status": PairingStatus.PENDING_REVIEW.value,
            "research_session_id": session_meta.get("research_session_id"),
            "lab_record_id": lab_record.get("record_id"),
            "reasons": ["PROTOCOL_MAX_INTERVAL_UNDEFINED"],
        }

    sess_dt = _parse_iso(session_meta.get("timestamp"))
    lab_dt = _parse_iso(lab_record.get("collected_at"))
    if sess_dt is None or lab_dt is None:
        return {
            "status": PairingStatus.PENDING_REVIEW.value,
            "research_session_id": session_meta.get("research_session_id"),
            "lab_record_id": lab_record.get("record_id"),
            "reasons": ["UNPARSEABLE_COLLECTION_TIMESTAMP"],
        }

    delta_hours = abs((sess_dt - lab_dt).total_seconds()) / 3600.0
    if delta_hours > max_interval_hours:
        return {
            "status": PairingStatus.REJECTED.value,
            "research_session_id": session_meta.get("research_session_id"),
            "lab_record_id": lab_record.get("record_id"),
            "reasons": ["TEMPORAL_INTERVAL_EXCEEDED"],
            "delta_hours": round(delta_hours, 2),
        }

    return {
        "status": PairingStatus.PAIRED_VERIFIED.value,
        "research_session_id": session_meta.get("research_session_id"),
        "lab_record_id": lab_record.get("record_id"),
        "lab_version": int(lab_record.get("lab_version", 1)),
        "anonymised_patient_id": session_meta.get("anonymised_patient_id"),
        "delta_hours": round(delta_hours, 2),
        "actual_hgb": lab_record.get("actual_hgb"),
        "actual_rbc": lab_record.get("actual_rbc"),
        "reasons": [],
    }
