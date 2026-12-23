"""Stage D: Pilot research inference service with immutable historical prediction logging."""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np

from backend.ml import FEATURE_SCHEMA_VERSION, PREPROCESSING_VERSION, RESEARCH_DISCLAIMER
from backend.ml.schemas import PredictionStatus
from backend.ml.training import ModelRegistry


class InferenceService:
    def __init__(self, registry: ModelRegistry, predictions_file: Path) -> None:
        self.registry = registry
        self.predictions_file = Path(predictions_file)
        self._lock = threading.Lock()

    def _load_predictions(self) -> list[dict[str, Any]]:
        if not self.predictions_file.exists():
            return []
        try:
            return json.loads(self.predictions_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_predictions(self, records: list[dict[str, Any]]) -> None:
        self.predictions_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.predictions_file.with_suffix(self.predictions_file.suffix + ".tmp")
        tmp.write_text(json.dumps(records, indent=2), encoding="utf-8")
        os.replace(tmp, self.predictions_file)

    def predict(
        self,
        *,
        research_session_id: str,
        features: dict[str, float] | None,
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        sensor_quality_status: str = "VALID",
    ) -> dict[str, Any]:
        hb_meta = self.registry.get_active("actual_hgb")
        rbc_meta = self.registry.get_active("actual_rbc")

        if hb_meta is None and rbc_meta is None:
            return {
                "research_session_id": research_session_id,
                "status": PredictionStatus.NOT_AVAILABLE.value,
                "message": "A research prediction is currently unavailable. Sensor acquisition and research data collection can continue.",
                "hb_estimate": None,
                "rbc_estimate": None,
                "disclaimer": RESEARCH_DISCLAIMER,
            }

        if not features:
            return {
                "research_session_id": research_session_id,
                "status": PredictionStatus.SENSOR_DATA_INVALID.value,
                "message": "Valid processed sensor features are unavailable for this session.",
                "hb_estimate": None,
                "rbc_estimate": None,
                "disclaimer": RESEARCH_DISCLAIMER,
            }

        def _run_one(meta: Optional[dict[str, Any]]) -> tuple[Optional[float], Optional[str], Optional[str]]:
            if meta is None:
                return None, None, PredictionStatus.NOT_AVAILABLE.value
            if not meta.get("approved", False):
                return None, meta.get("model_version"), PredictionStatus.NOT_APPROVED.value
            if meta.get("feature_schema_version") != feature_schema_version:
                return None, meta.get("model_version"), PredictionStatus.INCOMPATIBLE_FEATURES.value
            keys = meta.get("feature_keys", [])
            if any(k not in features for k in keys):
                return None, meta.get("model_version"), PredictionStatus.INCOMPATIBLE_FEATURES.value
            pipe = joblib.load(meta["artifact_path"])
            X = np.array([[float(features[k]) for k in keys]], dtype=float)
            return round(float(pipe.predict(X)[0]), 3), meta.get("model_version"), PredictionStatus.PREDICTION_AVAILABLE.value

        hb_val, hb_ver, hb_status = _run_one(hb_meta)
        rbc_val, rbc_ver, rbc_status = _run_one(rbc_meta)

        if hb_val is None and rbc_val is None:
            final_status = hb_status or rbc_status or PredictionStatus.PREDICTION_FAILED.value
            return {
                "research_session_id": research_session_id,
                "status": final_status,
                "message": "Active model could not generate a compatible prediction.",
                "hb_estimate": None,
                "rbc_estimate": None,
                "disclaimer": RESEARCH_DISCLAIMER,
            }

        record = {
            "research_session_id": research_session_id,
            "status": PredictionStatus.PREDICTION_AVAILABLE.value,
            "hb_estimate": hb_val,
            "hb_unit": "g/dL" if hb_val is not None else None,
            "hb_model_version": hb_ver,
            "hb_dataset_id": hb_meta.get("dataset_id") if hb_meta else None,
            "hb_dataset_version": hb_meta.get("dataset_version") if hb_meta else None,
            "rbc_estimate": rbc_val,
            "rbc_unit": "x10^12/L" if rbc_val is not None else None,
            "rbc_model_version": rbc_ver,
            "rbc_dataset_id": rbc_meta.get("dataset_id") if rbc_meta else None,
            "rbc_dataset_version": rbc_meta.get("dataset_version") if rbc_meta else None,
            "dataset_id": (hb_meta or rbc_meta or {}).get("dataset_id"),
            "dataset_version": (hb_meta or rbc_meta or {}).get("dataset_version"),
            "feature_schema_version": feature_schema_version,
            "preprocessing_version": PREPROCESSING_VERSION,
            "sensor_quality_status": sensor_quality_status,
            "predicted_at": datetime.now(timezone.utc).isoformat(),
            "disclaimer": RESEARCH_DISCLAIMER,
        }
        with self._lock:
            existing = self._load_predictions()
            existing.append(record)
            self._save_predictions(existing)
        return record

    def get_history(self, research_session_id: Optional[str] = None) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load_predictions()
            if research_session_id:
                return [i for i in items if i["research_session_id"] == research_session_id]
            return items
