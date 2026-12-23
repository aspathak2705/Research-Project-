"""Production orchestration wiring Phase 1 acquisition records into Phase 3 ML pipeline."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.ml import PREPROCESSING_VERSION
from backend.ml.features import build_feature_record
from backend.ml.ingestion import ingest_as7341, ingest_max30102
from backend.ml.preprocessing import preprocess_as7341, preprocess_max30102
from backend.ml.schemas import RawSensorRecord, ValidationOutcome
from backend.ml.segmentation import segment_samples, windows_are_synchronized
from backend.ml.training import audit_dataset_readiness
from backend.ml.validation import validate_feature_record, validate_raw_record


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json_strict(path: Path) -> Any:
    """Read JSON and raise RuntimeError on corruption (never mask as empty)."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Corrupted research storage file: {path.name}") from exc


class ResearchPipelineService:
    def __init__(self, research_root: Path) -> None:
        self.research_root = Path(research_root)
        self._lock = threading.Lock()

    def _raw_as_path(self, session_id: str) -> Path:
        return self.research_root / "raw" / "as7341" / f"{session_id}.json"

    def _raw_max_path(self, session_id: str) -> Path:
        return self.research_root / "raw" / "max30102" / f"{session_id}.json"

    def _rejected_path(self, session_id: str) -> Path:
        return self.research_root / "rejected" / f"{session_id}.json"

    def _processed_path(self, session_id: str) -> Path:
        return self.research_root / "processed" / f"{session_id}.json"

    def _features_path(self, session_id: str) -> Path:
        return self.research_root / "features" / f"{session_id}.json"

    def _pairings_path(self) -> Path:
        return self.research_root / "pairings" / "records.json"

    def persist_raw_session(
        self,
        *,
        session_id: str,
        anonymised_patient_id: str,
        evaluated_samples: list[Any],
        device_id: str = "HemoPi-001",
        provenance: str = "physical_sensor",
        integration_time_ms: float | None = None,
        gain: int | float | None = None,
    ) -> dict[str, Any]:
        """Persist complete raw AS7341 and MAX30102 arrays before any preprocessing."""
        as_records: list[dict[str, Any]] = []
        max_records: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        for idx, item in enumerate(evaluated_samples):
            s = item.sample
            as_rec = ingest_as7341(
                research_session_id=session_id,
                anonymised_patient_id=anonymised_patient_id,
                channels=s.as7341_channels,
                timestamp=float(s.timestamp),
                device_id=device_id,
                integration_time_ms=integration_time_ms,
                gain=gain,
                saturated=bool(s.as7341_saturated),
                measurement_complete=bool(s.as7341_measurement_complete),
                smux_complete=bool(s.as7341_smux_complete),
                provenance=provenance,
            )
            max_rec = ingest_max30102(
                research_session_id=session_id,
                anonymised_patient_id=anonymised_patient_id,
                red=s.MAX30102_RED,
                ir=s.MAX30102_IR,
                timestamp=float(s.timestamp),
                device_id=device_id,
                finger_detected=bool(s.finger_detected),
                overflow_count=int(s.max30102_overflow_count),
                fresh=bool(s.max30102_fresh),
                provenance=provenance,
            )
            as_dict = as_rec.to_dict()
            max_dict = max_rec.to_dict()
            as_dict["validation_status"] = "valid" if item.valid else "rejected"
            max_dict["validation_status"] = "valid" if item.valid else "rejected"
            as_records.append(as_dict)
            max_records.append(max_dict)
            if not item.valid:
                rejected.append(
                    {
                        "sample_index": idx,
                        "timestamp": float(s.timestamp),
                        "reasons": list(item.reasons),
                        "warnings": list(item.warnings),
                    }
                )

        with self._lock:
            _atomic_write_json(self._raw_as_path(session_id), as_records)
            _atomic_write_json(self._raw_max_path(session_id), max_records)
            _atomic_write_json(self._rejected_path(session_id), rejected)

        return {
            "session_id": session_id,
            "as7341_count": len(as_records),
            "max30102_count": len(max_records),
            "rejected_count": len(rejected),
            "provenance": provenance,
        }

    def has_raw_session(self, session_id: str) -> bool:
        return self._raw_as_path(session_id).exists() or self._raw_max_path(session_id).exists()

    def process_session(
        self,
        session_id: str,
        *,
        window_size: int = 4,
        overlap: int = 2,
    ) -> dict[str, Any]:
        """Validate, preprocess, segment, and extract features idempotently.

        Never modifies or deletes raw records under data/research/raw/.
        """
        as_path = self._raw_as_path(session_id)
        max_path = self._raw_max_path(session_id)
        if not as_path.exists() and not max_path.exists():
            raise FileNotFoundError(f"Raw sensor data not found for session '{session_id}'.")

        raw_as = [RawSensorRecord(**r) for r in (_read_json_strict(as_path) if as_path.exists() else [])]
        raw_max = [RawSensorRecord(**r) for r in (_read_json_strict(max_path) if max_path.exists() else [])]

        valid_as: list[RawSensorRecord] = []
        valid_max: list[RawSensorRecord] = []
        validation_errors: dict[str, int] = {}

        for r in raw_as:
            vr = validate_raw_record(r)
            if vr.is_usable:
                valid_as.append(r)
            else:
                for code in vr.error_codes:
                    validation_errors[code] = validation_errors.get(code, 0) + 1

        for r in raw_max:
            vr = validate_raw_record(r)
            if vr.is_usable:
                valid_max.append(r)
            else:
                for code in vr.error_codes:
                    validation_errors[code] = validation_errors.get(code, 0) + 1

        as_proc = preprocess_as7341(valid_as)
        max_proc = preprocess_max30102(valid_max)

        ref = (valid_as or valid_max)
        patient_id = ref[0].anonymised_patient_id if ref else "UNKNOWN"
        provenance = ref[0].provenance if ref else "unknown"
        timestamp = (
            datetime.fromtimestamp(ref[0].timestamp, tz=timezone.utc).isoformat()
            if ref
            else datetime.now(timezone.utc).isoformat()
        )

        as_wins = segment_samples(
            as_proc,
            research_session_id=session_id,
            anonymised_patient_id=patient_id,
            sensor_type="as7341",
            window_size=window_size,
            overlap=overlap,
            provenance=provenance,
        )
        max_wins = segment_samples(
            max_proc,
            research_session_id=session_id,
            anonymised_patient_id=patient_id,
            sensor_type="max30102",
            window_size=window_size,
            overlap=overlap,
            provenance=provenance,
        )

        extracted: list[dict[str, Any]] = []
        pair_count = min(len(as_wins), len(max_wins))
        for i in range(max(len(as_wins), len(max_wins))):
            aw = as_wins[i] if i < len(as_wins) else None
            mw = max_wins[i] if i < len(max_wins) else None
            if aw and mw and not windows_are_synchronized(aw, mw):
                f_rec = build_feature_record(as_window=aw, max_window=None)
            else:
                f_rec = build_feature_record(as_window=aw, max_window=mw)
            if validate_feature_record(f_rec).is_usable:
                extracted.append(
                    {
                        "window_id": f_rec.window_id,
                        "research_session_id": f_rec.research_session_id,
                        "anonymised_patient_id": f_rec.anonymised_patient_id,
                        "features": f_rec.flat_numeric_features(),
                        "quality": f_rec.quality_features,
                        "feature_schema_version": f_rec.feature_schema_version,
                        "preprocessing_version": f_rec.preprocessing_version,
                        "provenance": f_rec.provenance,
                    }
                )

        processed_payload = {
            "session_id": session_id,
            "anonymised_patient_id": patient_id,
            "timestamp": timestamp,
            "provenance": provenance,
            "preprocessing_version": PREPROCESSING_VERSION,
            "raw_as7341_count": len(raw_as),
            "raw_max30102_count": len(raw_max),
            "valid_as7341_count": len(valid_as),
            "valid_max30102_count": len(valid_max),
            "window_count": len(extracted),
            "synchronized_window_pairs": sum(1 for e in extracted if e["quality"].get("synchronized")),
            "validation_errors": validation_errors,
            "features_valid": len(extracted) > 0,
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "paired_windows_attempted": pair_count,
        }

        with self._lock:
            _atomic_write_json(self._processed_path(session_id), processed_payload)
            _atomic_write_json(self._features_path(session_id), extracted)

        return processed_payload

    def get_session_features(self, session_id: str) -> Optional[dict[str, Any]]:
        fp = self._features_path(session_id)
        pp = self._processed_path(session_id)
        if not fp.exists() or not pp.exists():
            return None
        return {
            "session_id": session_id,
            "processing": _read_json_strict(pp),
            "windows": _read_json_strict(fp),
        }

    def get_session_meta(self, session_id: str) -> Optional[dict[str, Any]]:
        pp = self._processed_path(session_id)
        if not pp.exists():
            return None
        return _read_json_strict(pp)

    def list_pairings(self) -> list[dict[str, Any]]:
        p = self._pairings_path()
        if not p.exists():
            return []
        return _read_json_strict(p)

    def save_pairing(self, pairing: dict[str, Any]) -> tuple[dict[str, Any], Optional[str]]:
        with self._lock:
            existing = self.list_pairings()
            sid = pairing.get("research_session_id")
            lid = pairing.get("lab_record_id")
            for item in existing:
                if item.get("research_session_id") == sid and item.get("lab_record_id") == lid:
                    return item, "DUPLICATE_PAIRING"
                if (
                    item.get("research_session_id") == sid
                    and item.get("status") == "paired_verified"
                    and pairing.get("status") == "paired_verified"
                ):
                    return item, "CONFLICTING_ACTIVE_PAIRING"
            record = dict(pairing)
            record["recorded_at"] = datetime.now(timezone.utc).isoformat()
            existing.append(record)
            _atomic_write_json(self._pairings_path(), existing)
            return record, None

    def get_dataset_snapshot(self, lab_records: list[dict[str, Any]]) -> dict[str, Any]:
        raw_as_dir = self.research_root / "raw" / "as7341"
        raw_max_dir = self.research_root / "raw" / "max30102"
        proc_dir = self.research_root / "processed"
        rej_dir = self.research_root / "rejected"

        raw_sessions = set()
        if raw_as_dir.exists():
            raw_sessions.update(p.stem for p in raw_as_dir.glob("*.json"))
        if raw_max_dir.exists():
            raw_sessions.update(p.stem for p in raw_max_dir.glob("*.json"))

        processed_sessions = list(proc_dir.glob("*.json")) if proc_dir.exists() else []
        rejected_total = 0
        if rej_dir.exists():
            for rp in rej_dir.glob("*.json"):
                rejected_total += len(_read_json_strict(rp))

        pairings = self.list_pairings()
        lab_by_id = {r.get("record_id"): r for r in lab_records}
        paired_records_for_audit: list[dict[str, Any]] = []
        invalidated_by_lab_change = 0
        for pair in pairings:
            if pair.get("status") != "paired_verified":
                continue
            lid = pair.get("lab_record_id")
            live_lab = lab_by_id.get(lid) if lid else None
            # Dynamic re-check: corrected, rejected, or version-drifted labs are excluded!
            if (
                live_lab is None
                or live_lab.get("state") != "verified"
                or int(live_lab.get("lab_version", 1)) != int(pair.get("lab_version", 1))
            ):
                invalidated_by_lab_change += 1
                continue
            sid = pair.get("research_session_id")
            meta = self.get_session_meta(sid) if sid else None
            feat_data = self.get_session_features(sid) if sid else None
            if not meta or not feat_data or not feat_data["windows"]:
                continue
            paired_records_for_audit.append(
                {
                    "research_session_id": sid,
                    "anonymised_patient_id": pair.get("anonymised_patient_id"),
                    "provenance": meta.get("provenance"),
                    "lab_verified": True,
                    "pairing_status": "paired_verified",
                    "features": feat_data["windows"][0].get("features", {}),
                    "actual_hgb": live_lab.get("actual_hgb"),
                    "actual_rbc": live_lab.get("actual_rbc"),
                }
            )

        audit = audit_dataset_readiness(paired_records_for_audit)
        eligible = audit["unique_patients"] >= 6 and audit["valid_paired_records"] >= 6
        audit["raw_sensor_sessions"] = len(raw_sessions)
        audit["processed_sessions"] = len(processed_sessions)
        audit["rejected_samples"] = rejected_total
        audit["laboratory_records_entered"] = len(lab_records)
        audit["laboratory_records_verified"] = sum(1 for r in lab_records if r.get("state") == "verified")
        audit["pairings_pending_review"] = sum(1 for p in pairings if p.get("status") == "pending_review")
        audit["pairings_rejected"] = sum(1 for p in pairings if p.get("status") == "rejected")
        audit["pairings_invalidated_by_lab_change"] = invalidated_by_lab_change
        audit["training_eligible"] = eligible
        audit["blocking_reason"] = None if eligible else (
            "NO_PAIRED_PHYSICAL_SENSOR_AND_VERIFIED_LAB_RECORDS"
            if audit["valid_paired_records"] == 0
            else f"INSUFFICIENT_UNIQUE_PATIENTS_{audit['unique_patients']}_LT_6"
        )
        return audit
