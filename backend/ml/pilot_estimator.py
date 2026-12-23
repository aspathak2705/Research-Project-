"""Pathway A: Independent Pilot Estimation Engine (separate from validated ML registry).

Safety invariants:
- Never invents calibration coefficients from lab-only comparison data.
- Never registers itself into ModelRegistry or impersonates a validated ML model.
- Returns explicit unavailable statuses instead of numeric placeholders.
- Excludes synthetic_test records from real pilot evaluation.
"""

from __future__ import annotations

import json
import math
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Optional

import numpy as np

from backend.ml import FEATURE_SCHEMA_VERSION, PREPROCESSING_VERSION

PILOT_DISCLAIMER = (
    "Experimental research estimate. Not clinically validated. "
    "Not for diagnosis or treatment decisions."
)


class PilotStatus(str, Enum):
    PILOT_ESTIMATE_AVAILABLE = "PILOT_ESTIMATE_AVAILABLE"
    PILOT_NOT_CALIBRATED = "PILOT_NOT_CALIBRATED"
    PILOT_INSUFFICIENT_SIGNAL_QUALITY = "PILOT_INSUFFICIENT_SIGNAL_QUALITY"
    PILOT_FEATURES_MISSING = "PILOT_FEATURES_MISSING"
    PILOT_ESTIMATOR_UNAVAILABLE = "PILOT_ESTIMATOR_UNAVAILABLE"
    PILOT_ESTIMATION_FAILED = "PILOT_ESTIMATION_FAILED"


@dataclass(frozen=True)
class PilotCalibrator:
    """Explicit, evidence-backed pilot calibrator for a single target (Hb or RBC)."""

    estimator_id: str
    estimator_version: str
    target: str  # "hb" | "rbc"
    required_features: tuple[str, ...]
    calibration_evidence: str
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    preprocessing_version: str = PREPROCESSING_VERSION
    predict_fn: Optional[Callable[[dict[str, float]], float]] = None


class PilotEstimationEngine:
    """Independent Pathway A estimator with honest calibration gating & local persistence."""

    def __init__(
        self,
        estimates_file: Path,
        *,
        hb_calibrator: Optional[PilotCalibrator] = None,
        rbc_calibrator: Optional[PilotCalibrator] = None,
    ) -> None:
        self.estimates_file = Path(estimates_file)
        self.hb_calibrator = hb_calibrator
        self.rbc_calibrator = rbc_calibrator
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.estimates_file.exists():
            return []
        try:
            return json.loads(self.estimates_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save(self, records: list[dict[str, Any]]) -> None:
        self.estimates_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.estimates_file.with_suffix(self.estimates_file.suffix + ".tmp")
        tmp.write_text(json.dumps(records, indent=2), encoding="utf-8")
        os.replace(tmp, self.estimates_file)

    def get_status(self) -> dict[str, Any]:
        hb_cal = self.hb_calibrator
        rbc_cal = self.rbc_calibrator
        return {
            "pathway": "PILOT_EXPERIMENTAL",
            "hb_calibrated": bool(hb_cal and hb_cal.predict_fn and hb_cal.calibration_evidence),
            "hb_estimator_version": hb_cal.estimator_version if hb_cal else None,
            "rbc_calibrated": bool(rbc_cal and rbc_cal.predict_fn and rbc_cal.calibration_evidence),
            "rbc_estimator_version": rbc_cal.estimator_version if rbc_cal else None,
            "status": (
                PilotStatus.PILOT_ESTIMATE_AVAILABLE.value
                if (hb_cal and hb_cal.predict_fn) or (rbc_cal and rbc_cal.predict_fn)
                else PilotStatus.PILOT_NOT_CALIBRATED.value
            ),
            "reason": (
                None
                if (hb_cal and hb_cal.predict_fn) or (rbc_cal and rbc_cal.predict_fn)
                else "NO_SENSOR_TO_LAB_CALIBRATION_EVIDENCE"
            ),
            "disclaimer": PILOT_DISCLAIMER,
        }

    def estimate(
        self,
        *,
        research_session_id: str,
        anonymised_patient_id: str,
        features: Optional[dict[str, float]],
        signal_quality_ok: bool = True,
        feature_schema_version: str = FEATURE_SCHEMA_VERSION,
        preprocessing_version: str = PREPROCESSING_VERSION,
        provenance: str = "physical_sensor",
        persist: bool = True,
    ) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        base = {
            "pathway": "PILOT_EXPERIMENTAL",
            "research_session_id": research_session_id,
            "anonymised_patient_id": anonymised_patient_id,
            "hb_estimate": None,
            "hb_unit": None,
            "hb_estimator_id": self.hb_calibrator.estimator_id if self.hb_calibrator else None,
            "hb_estimator_version": self.hb_calibrator.estimator_version if self.hb_calibrator else None,
            "rbc_estimate": None,
            "rbc_unit": None,
            "rbc_estimator_id": self.rbc_calibrator.estimator_id if self.rbc_calibrator else None,
            "rbc_estimator_version": self.rbc_calibrator.estimator_version if self.rbc_calibrator else None,
            "feature_schema_version": feature_schema_version,
            "preprocessing_version": preprocessing_version,
            "sensor_quality_status": "VALID" if signal_quality_ok else "INSUFFICIENT",
            "provenance": provenance,
            "estimated_at": now,
            "disclaimer": PILOT_DISCLAIMER,
        }

        if not signal_quality_ok:
            return {**base, "status": PilotStatus.PILOT_INSUFFICIENT_SIGNAL_QUALITY.value, "reason": "SIGNAL_QUALITY_BELOW_THRESHOLD"}

        if not features:
            return {**base, "status": PilotStatus.PILOT_FEATURES_MISSING.value, "reason": "NO_PROCESSED_FEATURES"}

        if not (self.hb_calibrator and self.hb_calibrator.predict_fn) and not (
            self.rbc_calibrator and self.rbc_calibrator.predict_fn
        ):
            return {
                **base,
                "status": PilotStatus.PILOT_NOT_CALIBRATED.value,
                "reason": "NO_SENSOR_TO_LAB_CALIBRATION_EVIDENCE",
            }

        def _run(cal: Optional[PilotCalibrator]) -> tuple[Optional[float], Optional[str], Optional[str]]:
            if cal is None or cal.predict_fn is None:
                return None, None, PilotStatus.PILOT_ESTIMATOR_UNAVAILABLE.value
            if not cal.calibration_evidence:
                return None, None, PilotStatus.PILOT_NOT_CALIBRATED.value
            if cal.feature_schema_version != feature_schema_version or cal.preprocessing_version != preprocessing_version:
                return None, None, PilotStatus.PILOT_FEATURES_MISSING.value
            if any(k not in features for k in cal.required_features):
                return None, None, PilotStatus.PILOT_FEATURES_MISSING.value
            try:
                val = float(cal.predict_fn(features))
                if math.isnan(val) or math.isinf(val):
                    return None, None, PilotStatus.PILOT_ESTIMATION_FAILED.value
                return round(val, 3), cal.calibration_evidence, None
            except Exception:
                return None, None, PilotStatus.PILOT_ESTIMATION_FAILED.value

        hb_val, hb_ev, hb_err = _run(self.hb_calibrator)
        rbc_val, rbc_ev, rbc_err = _run(self.rbc_calibrator)

        if hb_val is None and rbc_val is None:
            return {
                **base,
                "status": hb_err or rbc_err or PilotStatus.PILOT_ESTIMATION_FAILED.value,
                "reason": "PILOT_CALIBRATOR_REJECTED_INPUT",
            }

        result = {
            **base,
            "status": PilotStatus.PILOT_ESTIMATE_AVAILABLE.value,
            "hb_estimate": hb_val,
            "hb_unit": "g/dL" if hb_val is not None else None,
            "hb_calibration_evidence": hb_ev,
            "rbc_estimate": rbc_val,
            "rbc_unit": "x10^12/L" if rbc_val is not None else None,
            "rbc_calibration_evidence": rbc_ev,
            "reason": None,
        }
        if persist:
            with self._lock:
                records = self._load()
                existing = next(
                    (r for r in reversed(records) if r.get("research_session_id") == research_session_id),
                    None,
                )
                if (
                    existing is not None
                    and existing.get("status") == result["status"]
                    and existing.get("hb_estimate") == result["hb_estimate"]
                    and existing.get("rbc_estimate") == result["rbc_estimate"]
                    and existing.get("hb_estimator_version") == result["hb_estimator_version"]
                    and existing.get("rbc_estimator_version") == result["rbc_estimator_version"]
                ):
                    return existing
                records.append(result)
                self._save(records)
        return result

    def get_session_estimate(self, research_session_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            matches = [r for r in self._load() if r.get("research_session_id") == research_session_id]
            return matches[-1] if matches else None

    def list_estimates(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._load()

    def evaluate_against_labs(self, lab_records: list[dict[str, Any]]) -> dict[str, Any]:
        """Compute Hb & RBC pilot error metrics strictly against verified, non-synthetic pairs."""
        estimates = self.list_estimates()
        est_by_session = {e["research_session_id"]: e for e in estimates if e.get("status") == PilotStatus.PILOT_ESTIMATE_AVAILABLE.value}
        hb_pairs: list[tuple[float, float]] = []
        rbc_pairs: list[tuple[float, float]] = []
        patients: set[str] = set()
        exclusions: dict[str, int] = {}

        for lab in lab_records:
            sid = lab.get("research_session_id")
            if lab.get("state") != "verified":
                exclusions["LAB_NOT_VERIFIED"] = exclusions.get("LAB_NOT_VERIFIED", 0) + 1
                continue
            est = est_by_session.get(sid)
            if not est:
                exclusions["NO_PILOT_ESTIMATE"] = exclusions.get("NO_PILOT_ESTIMATE", 0) + 1
                continue
            if est.get("provenance") != "physical_sensor":
                exclusions["SYNTHETIC_EXCLUDED"] = exclusions.get("SYNTHETIC_EXCLUDED", 0) + 1
                continue
            patients.add(est.get("anonymised_patient_id", ""))
            if lab.get("actual_hgb") is not None and est.get("hb_estimate") is not None:
                hb_pairs.append((float(lab["actual_hgb"]), float(est["hb_estimate"])))
            if lab.get("actual_rbc") is not None and est.get("rbc_estimate") is not None:
                rbc_pairs.append((float(lab["actual_rbc"]), float(est["rbc_estimate"])))

        def _metrics(pairs: list[tuple[float, float]]) -> Optional[dict[str, float]]:
            if not pairs:
                return None
            act = np.array([p[0] for p in pairs], dtype=float)
            pred = np.array([p[1] for p in pairs], dtype=float)
            err = pred - act
            bias = float(np.mean(err))
            sd = float(np.std(err, ddof=1)) if len(err) > 1 else 0.0
            return {
                "n": int(len(pairs)),
                "mae": round(float(np.mean(np.abs(err))), 3),
                "rmse": round(float(np.sqrt(np.mean(err ** 2))), 3),
                "bias": round(bias, 3),
                "mape_pct": round(float(np.mean(np.abs(err) / act) * 100.0), 2),
                "ba_loa_low": round(bias - 1.96 * sd, 3) if len(err) > 1 else None,
                "ba_loa_high": round(bias + 1.96 * sd, 3) if len(err) > 1 else None,
            }

        return {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "unique_patients": len([p for p in patients if p]),
            "hb_metrics": _metrics(hb_pairs),
            "rbc_metrics": _metrics(rbc_pairs),
            "exclusions": exclusions,
            "disclaimer": PILOT_DISCLAIMER,
        }
