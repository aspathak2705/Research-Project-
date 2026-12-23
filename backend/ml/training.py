"""Stage C: Readiness gate, patient-grouped Hb/RBC training, and local Model Registry."""

from __future__ import annotations

import json
import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend.ml import FEATURE_SCHEMA_VERSION, PREPROCESSING_VERSION

MIN_PATIENTS_FOR_GROUP_KFOLD = 6


def audit_dataset_readiness(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit paired records for supervised training eligibility without fabricating data."""
    valid_records = [
        r
        for r in records
        if r.get("provenance") == "physical_sensor"
        and r.get("lab_verified") is True
        and r.get("pairing_status") == "paired_verified"
        and r.get("anonymised_patient_id")
        and isinstance(r.get("features"), dict)
        and len(r["features"]) > 0
    ]
    unique_patients = sorted({r["anonymised_patient_id"] for r in valid_records})
    hb_count = sum(1 for r in valid_records if r.get("actual_hgb") is not None)
    rbc_count = sum(1 for r in valid_records if r.get("actual_rbc") is not None)
    return {
        "total_records": len(records),
        "valid_paired_records": len(valid_records),
        "unique_patients": len(unique_patients),
        "verified_hb_labels": hb_count,
        "verified_rbc_labels": rbc_count,
        "excluded_records": len(records) - len(valid_records),
    }


def check_training_eligibility(
    records: list[dict[str, Any]],
    *,
    target_key: str,
    min_patients: int = MIN_PATIENTS_FOR_GROUP_KFOLD,
) -> tuple[bool, list[str], dict[str, Any]]:
    audit = audit_dataset_readiness(records)
    blockers: list[str] = []

    if not records:
        blockers.append("NO_PAIRED_RECORDS_AVAILABLE")
    if any(r.get("provenance") != "physical_sensor" for r in records):
        blockers.append("SYNTHETIC_OR_UNVERIFIED_PROVENANCE_PRESENT")
    if audit["valid_paired_records"] == 0:
        blockers.append("ZERO_VERIFIED_PAIRED_RECORDS")
    if audit["unique_patients"] < min_patients:
        blockers.append(f"INSUFFICIENT_UNIQUE_PATIENTS_{audit['unique_patients']}_LT_{min_patients}")
    if target_key == "actual_hgb" and audit["verified_hb_labels"] < min_patients:
        blockers.append("INSUFFICIENT_VERIFIED_HB_LABELS")
    if target_key == "actual_rbc" and audit["verified_rbc_labels"] < min_patients:
        blockers.append("INSUFFICIENT_VERIFIED_RBC_LABELS")

    return len(blockers) == 0, blockers, audit


def train_regression_model(
    records: list[dict[str, Any]],
    *,
    target_key: str,
    feature_keys: list[str],
    output_dir: Path,
    model_version: str,
    n_splits: int = 3,
    allow_synthetic_for_tests: bool = False,
    min_patients: int = MIN_PATIENTS_FOR_GROUP_KFOLD,
) -> dict[str, Any]:
    """Train separate Hb or RBC Ridge baseline with strict patient-level GroupKFold.

    Scalers are fitted strictly inside each training fold (zero leakage).
    """
    if target_key not in ("actual_hgb", "actual_rbc"):
        raise ValueError("Only 'actual_hgb' and 'actual_rbc' targets are permitted.")

    if not allow_synthetic_for_tests:
        eligible, blockers, audit = check_training_eligibility(
            records, target_key=target_key, min_patients=min_patients
        )
        if not eligible:
            raise ValueError(f"Training blocked by eligibility gate: {blockers}")
    else:
        audit = audit_dataset_readiness(records)

    usable = [r for r in records if r.get(target_key) is not None]
    X = np.array([[float(r["features"][k]) for k in feature_keys] for r in usable], dtype=float)
    y = np.array([float(r[target_key]) for r in usable], dtype=float)
    groups = np.array([str(r["anonymised_patient_id"]) for r in usable])

    unique_groups = len(set(groups))
    folds = min(n_splits, unique_groups)
    if folds < 2:
        raise ValueError("At least 2 independent patient groups are required for GroupKFold.")

    gkf = GroupKFold(n_splits=folds)
    preds = np.zeros_like(y)
    for train_idx, val_idx in gkf.split(X, y, groups):
        pipe = Pipeline([("scaler", StandardScaler()), ("model", Ridge(alpha=1.0))])
        pipe.fit(X[train_idx], y[train_idx])
        preds[val_idx] = pipe.predict(X[val_idx])

    mae = float(mean_absolute_error(y, preds))
    rmse = float(math.sqrt(mean_squared_error(y, preds)))
    r2 = float(r2_score(y, preds)) if len(y) >= 2 else 0.0
    bias = float(np.mean(preds - y))

    # Fit final pipeline on full eligible cohort after CV evaluation
    final_pipe = Pipeline([("scaler", StandardScaler()), ("model", Ridge(alpha=1.0))])
    final_pipe.fit(X, y)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = output_dir / "model.joblib"
    joblib.dump(final_pipe, artifact_path)

    metrics = {
        "target": target_key,
        "validation_strategy": f"GroupKFold(n_splits={folds})",
        "unique_patients": unique_groups,
        "sample_count": int(len(y)),
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "r2": round(r2, 4),
        "bias": round(bias, 4),
    }
    metadata = {
        "model_version": model_version,
        "target": target_key,
        "feature_keys": feature_keys,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "preprocessing_version": PREPROCESSING_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "approved": False,
        "active": False,
        "synthetic_test_only": allow_synthetic_for_tests,
        "audit": audit,
        "artifact_path": str(artifact_path),
    }
    (output_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (output_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return {"metadata": metadata, "metrics": metrics}


class ModelRegistry:
    """Local JSON model registry enforcing explicit approval before activation."""

    def __init__(self, registry_file: Path) -> None:
        self.registry_file = Path(registry_file)
        self._lock = threading.Lock()

    def _load(self) -> list[dict[str, Any]]:
        if not self.registry_file.exists():
            return []
        try:
            return json.loads(self.registry_file.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save(self, entries: list[dict[str, Any]]) -> None:
        self.registry_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.registry_file.with_suffix(self.registry_file.suffix + ".tmp")
        tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        os.replace(tmp, self.registry_file)

    def register(self, metadata: dict[str, Any]) -> dict[str, Any]:
        entry = dict(metadata)
        entry["approved"] = False
        entry["active"] = False
        with self._lock:
            entries = self._load()
            entries.append(entry)
            self._save(entries)
        return entry

    def approve(self, model_version: str, target: str, approved_by: str) -> dict[str, Any]:
        with self._lock:
            entries = self._load()
            for e in entries:
                if e.get("model_version") == model_version and e.get("target") == target:
                    e["approved"] = True
                    e["approved_by"] = approved_by
                    e["approved_at"] = datetime.now(timezone.utc).isoformat()
                    self._save(entries)
                    return e
        raise KeyError(f"Model {model_version} for target {target} not found.")

    def activate(self, model_version: str, target: str) -> dict[str, Any]:
        with self._lock:
            entries = self._load()
            found = None
            for e in entries:
                if e.get("model_version") == model_version and e.get("target") == target:
                    found = e
                    break
            if found is None:
                raise KeyError(f"Model {model_version} for target {target} not found.")
            if not found.get("approved", False):
                raise PermissionError("Model cannot be activated without explicit research approval.")
            for e in entries:
                if e.get("target") == target:
                    e["active"] = (e.get("model_version") == model_version)
            self._save(entries)
            return found

    def get_active(self, target: str) -> Optional[dict[str, Any]]:
        with self._lock:
            for e in self._load():
                if e.get("target") == target and e.get("active") is True:
                    return e
        return None

    def status_summary(self) -> dict[str, Any]:
        with self._lock:
            entries = self._load()
        hb_active = next((e for e in entries if e.get("target") == "actual_hgb" and e.get("active")), None)
        rbc_active = next((e for e in entries if e.get("target") == "actual_rbc" and e.get("active")), None)
        return {
            "hb_model": hb_active["model_version"] if hb_active else "NOT_AVAILABLE",
            "rbc_model": rbc_active["model_version"] if rbc_active else "NOT_AVAILABLE",
            "hb_active": hb_active is not None,
            "rbc_active": rbc_active is not None,
            "total_registered": len(entries),
        }
