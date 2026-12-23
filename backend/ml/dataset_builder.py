"""Local-only versioned research dataset builder with atomic manifest persistence."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.ml import DATASET_SCHEMA_VERSION, FEATURE_SCHEMA_VERSION, PREPROCESSING_VERSION
from backend.ml.schemas import DatasetManifest, FeatureRecord
from backend.ml.validation import validate_feature_record


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class ResearchDatasetBuilder:
    def __init__(self, research_root: Path) -> None:
        self.research_root = Path(research_root)

    def build_feature_dataset(
        self,
        *,
        dataset_id: str,
        feature_records: list[FeatureRecord],
        allow_synthetic_for_tests: bool = False,
        config: dict[str, Any] | None = None,
    ) -> DatasetManifest:
        accepted: list[dict[str, Any]] = []
        exclusions: dict[str, int] = {}

        for rec in feature_records:
            if rec.provenance != "physical_sensor" and not allow_synthetic_for_tests:
                exclusions["SYNTHETIC_OR_UNVERIFIED_PROVENANCE"] = (
                    exclusions.get("SYNTHETIC_OR_UNVERIFIED_PROVENANCE", 0) + 1
                )
                continue
            val = validate_feature_record(rec)
            if not val.is_usable:
                for code in val.error_codes:
                    exclusions[code] = exclusions.get(code, 0) + 1
                continue
            accepted.append(
                {
                    "window_id": rec.window_id,
                    "research_session_id": rec.research_session_id,
                    "anonymised_patient_id": rec.anonymised_patient_id,
                    "features": rec.flat_numeric_features(),
                    "quality": rec.quality_features,
                    "provenance": rec.provenance,
                }
            )

        sessions = sorted({r["research_session_id"] for r in accepted})
        patients = sorted({r["anonymised_patient_id"] for r in accepted})
        manifest = DatasetManifest(
            dataset_id=dataset_id,
            dataset_schema_version=DATASET_SCHEMA_VERSION,
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            preprocessing_version=PREPROCESSING_VERSION,
            created_at=datetime.now(timezone.utc).isoformat(),
            source_session_ids=sessions,
            patient_count=len(patients),
            session_count=len(sessions),
            valid_window_count=len(accepted),
            rejected_record_count=len(feature_records) - len(accepted),
            exclusion_reasons=exclusions,
            config=config or {},
        )

        ds_dir = self.research_root / "datasets" / dataset_id
        _atomic_write_json(ds_dir / "features.json", accepted)
        _atomic_write_json(self.research_root / "manifests" / f"{dataset_id}.json", manifest.to_dict())
        return manifest
