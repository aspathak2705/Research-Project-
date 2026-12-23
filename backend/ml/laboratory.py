"""Local-first laboratory reference collection with verification & correction audit trail."""

from __future__ import annotations

import json
import math
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.ml.schemas import LabRecordState

ALLOWED_HB_UNITS = {"g/dL"}
ALLOWED_RBC_UNITS = {"x10^12/L", "10^12/L", "M/uL", "million/uL"}
ALLOWED_MCH_UNITS = {"pg"}

# Unusual-value warning thresholds (NEVER auto-rejected; flagged for verification only!)
_HB_WARN_RANGE = (3.0, 22.0)
_RBC_WARN_RANGE = (1.0, 9.0)
_MCH_WARN_RANGE = (15.0, 45.0)


def _is_valid_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and not math.isnan(val) and not math.isinf(val) and val > 0


class LaboratoryService:
    def __init__(self, storage_file: Path) -> None:
        self.storage_file = Path(storage_file)
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.storage_file.exists():
            return []
        try:
            return json.loads(self.storage_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save(self, records: list[dict[str, Any]]) -> None:
        self.storage_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.storage_file.with_suffix(self.storage_file.suffix + ".tmp")
        tmp.write_text(json.dumps(records, indent=2), encoding="utf-8")
        os.replace(tmp, self.storage_file)

    @staticmethod
    def validate_entry(payload: dict[str, Any]) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []

        hb = payload.get("actual_hgb")
        rbc = payload.get("actual_rbc")
        mch = payload.get("actual_mch")
        if hb is None and rbc is None and mch is None:
            errors.append("NO_LAB_VALUES_PROVIDED")

        if hb is not None:
            if not _is_valid_number(hb):
                errors.append("INVALID_HB_VALUE")
            elif not (_HB_WARN_RANGE[0] <= float(hb) <= _HB_WARN_RANGE[1]):
                warnings.append("HB_OUTSIDE_TYPICAL_RANGE_VERIFY")
            if payload.get("hb_unit", "g/dL") not in ALLOWED_HB_UNITS:
                errors.append("INVALID_HB_UNIT")

        if rbc is not None:
            if not _is_valid_number(rbc):
                errors.append("INVALID_RBC_VALUE")
            elif not (_RBC_WARN_RANGE[0] <= float(rbc) <= _RBC_WARN_RANGE[1]):
                warnings.append("RBC_OUTSIDE_TYPICAL_RANGE_VERIFY")
            if payload.get("rbc_unit", "x10^12/L") not in ALLOWED_RBC_UNITS:
                errors.append("INVALID_RBC_UNIT")

        if mch is not None:
            if not _is_valid_number(mch):
                errors.append("INVALID_MCH_VALUE")
            elif not (_MCH_WARN_RANGE[0] <= float(mch) <= _MCH_WARN_RANGE[1]):
                warnings.append("MCH_OUTSIDE_TYPICAL_RANGE_VERIFY")
            if payload.get("mch_unit", "pg") not in ALLOWED_MCH_UNITS:
                errors.append("INVALID_MCH_UNIT")

        if not payload.get("collected_at"):
            errors.append("MISSING_COLLECTION_DATE")
        if not payload.get("lab_source"):
            errors.append("MISSING_LAB_SOURCE")
        if not payload.get("recorded_by"):
            errors.append("MISSING_RECORDED_BY")

        return errors, warnings

    def create_record(
        self,
        *,
        research_session_id: str,
        anonymised_patient_id: str,
        actual_hgb: Optional[float] = None,
        actual_rbc: Optional[float] = None,
        actual_mch: Optional[float] = None,
        hb_unit: str = "g/dL",
        rbc_unit: str = "x10^12/L",
        mch_unit: str = "pg",
        collected_at: str = "",
        lab_source: str = "",
        recorded_by: str = "",
        reference_id: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> tuple[Optional[dict[str, Any]], list[str]]:
        payload = {
            "actual_hgb": actual_hgb,
            "actual_rbc": actual_rbc,
            "actual_mch": actual_mch,
            "hb_unit": hb_unit,
            "rbc_unit": rbc_unit,
            "mch_unit": mch_unit,
            "collected_at": collected_at,
            "lab_source": lab_source,
            "recorded_by": recorded_by,
        }
        errors, warnings = self.validate_entry(payload)
        if errors:
            return None, errors

        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            records = self._load()
            if reference_id and any(
                r.get("reference_id") == reference_id and r.get("research_session_id") == research_session_id
                for r in records
            ):
                return None, ["DUPLICATE_LAB_REFERENCE"]

            complete = actual_hgb is not None and actual_rbc is not None
            rec = {
                "record_id": f"LAB_{uuid.uuid4().hex[:8].upper()}",
                "research_session_id": research_session_id,
                "anonymised_patient_id": anonymised_patient_id,
                "actual_hgb": actual_hgb,
                "hb_unit": hb_unit,
                "actual_rbc": actual_rbc,
                "rbc_unit": rbc_unit,
                "actual_mch": actual_mch,
                "mch_unit": mch_unit,
                "collected_at": collected_at,
                "lab_source": lab_source,
                "recorded_by": recorded_by,
                "reference_id": reference_id,
                "notes": notes,
                "is_complete": complete,
                "warnings": warnings,
                "state": LabRecordState.ENTERED.value,
                "lab_version": 1,
                "created_at": now,
                "verified_by": None,
                "verified_at": None,
                "correction_history": [],
            }
            records.append(rec)
            self._save(records)
            return rec, []

    def verify_record(self, record_id: str, *, verified_by: str) -> Optional[dict[str, Any]]:
        if not verified_by or not verified_by.strip():
            raise ValueError("verified_by is required.")
        with self._lock:
            records = self._load()
            for rec in records:
                if rec["record_id"] == record_id:
                    rec["state"] = LabRecordState.VERIFIED.value
                    rec["verified_by"] = verified_by.strip()
                    rec["verified_at"] = datetime.now(timezone.utc).isoformat()
                    self._save(records)
                    return rec
        return None

    def correct_record(
        self,
        record_id: str,
        *,
        corrected_by: str,
        reason: str,
        actual_hgb: Optional[float] = None,
        actual_rbc: Optional[float] = None,
        actual_mch: Optional[float] = None,
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            records = self._load()
            for rec in records:
                if rec["record_id"] == record_id:
                    rec["correction_history"].append(
                        {
                            "corrected_at": datetime.now(timezone.utc).isoformat(),
                            "corrected_by": corrected_by,
                            "reason": reason,
                            "previous_hgb": rec["actual_hgb"],
                            "previous_rbc": rec["actual_rbc"],
                            "previous_mch": rec["actual_mch"],
                            "previous_state": rec["state"],
                        }
                    )
                    if actual_hgb is not None:
                        rec["actual_hgb"] = actual_hgb
                    if actual_rbc is not None:
                        rec["actual_rbc"] = actual_rbc
                    if actual_mch is not None:
                        rec["actual_mch"] = actual_mch
                    # Corrected records require re-verification before training eligibility.
                    rec["state"] = LabRecordState.CORRECTED.value
                    rec["lab_version"] = int(rec.get("lab_version", 1)) + 1
                    rec["verified_by"] = None
                    rec["verified_at"] = None
                    self._save(records)
                    return rec
        return None

    def list_records(self, *, research_session_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            records = self._load()
            if research_session_id:
                return [r for r in records if r["research_session_id"] == research_session_id]
            return records
