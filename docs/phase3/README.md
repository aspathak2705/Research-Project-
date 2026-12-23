# HemoPI Phase 3 — ML Data Pipeline, Lab Collection & Pilot Inference

## Current Model & Dataset Status
- **Hb Model:** `NOT_AVAILABLE` (training gate blocked — zero genuine paired AS7341 + MAX30102 + verified lab records exist in repository).
- **RBC Model:** `NOT_AVAILABLE` (same gate).
- **MCH:** Collected as a laboratory reference value only (`pg`). No MCH model is trained in Phase 3.
- **Comparison files provided externally** (`per_patient_rbc_comparison(1).csv`: 50 rows; `patients_predicted_vs_actual_rbc(1).xlsx`: 10 rows) contain `Act_Hgb`/`Pred_Hgb`/`Act_RBC`/`Pred_RBC` comparison fields only — **zero raw AS7341/MAX30102 sensor readings**. They are **NOT** used for training and `Pred_Hgb`/`Pred_RBC` are strictly prohibited as ground truth. No patient names are stored in the repository.

## Pipeline Modules (`backend/ml/`)
- `schemas.py` — `RawSensorRecord`, `ValidationResult`, `SensorWindow`, `FeatureRecord`, `DatasetManifest`, enums (`ValidationOutcome`, `LabRecordState`, `PairingStatus`, `PredictionStatus`).
- `ingestion.py` — `ingest_as7341()`, `ingest_max30102()` preserving raw values, config, timestamps, and provenance.
- `validation.py` — reuses Phase 1 `AS7341Validator` + `MAX30102Validator`; rejects missing/non-finite/stale/duplicate-alias records.
- `preprocessing.py` — dark-baseline subtraction + sum normalization (AS7341, never interpolates missing channels); DC/AC + moving-average smoothing (MAX30102).
- `segmentation.py` — overlapping windowing + strict timestamp-based synchronization (`windows_are_synchronized`, never row-index matching).
- `features.py` — separate AS7341, MAX30102, and timestamp-gated cross-sensor feature extractors (`v1.0`).
- `dataset_builder.py` — local-only atomic manifest + feature dataset writer (`data/research/`); excludes `synthetic_test` provenance by default.
- `laboratory.py` — partial lab entry, unit validation, unusual-value flagging (no auto-rejection), verification state machine (`entered` → `verified` / `corrected`), full audit trail.
- `pairing.py` — requires physical provenance, matching session & anonymised patient ID, valid features, verified lab record, and protocol `max_interval_hours` (otherwise stays `pending_review`).
- `training.py` — readiness auditor, explicit eligibility gate, separate Hb/RBC `Ridge` pipelines with patient-level `GroupKFold` (scaler fitted inside training folds only), local `ModelRegistry` enforcing explicit researcher approval before activation.
- `inference.py` — explicit unavailable/incompatible states, immutable prediction history, mandatory research disclaimer: *"Research-only pilot estimate — not validated for diagnosis or clinical decision-making."*

## FastAPI Routes (`backend/api/research.py`)
- `GET /api/research/models/status`
- `GET /api/research/dataset/status` (reads real persisted raw/processed/lab/pairing counts; raises HTTP `500` on corrupted JSON)
- `POST /api/research/sessions/{session_id}/process` (idempotent; preserves raw files)
- `GET /api/research/sessions/{session_id}/features`
- `GET /api/research/sessions/{session_id}/prediction` (records `dataset_id` / `dataset_version` provenance)
- `POST /api/research/sessions/{session_id}/laboratory-results` *(auth: `X-HemoPi-PIN` + `X-Staff-Id`)*
- `GET /api/research/sessions/{session_id}/laboratory-results`
- `POST /api/research/laboratory-results/{record_id}/verify` *(auth: `X-HemoPi-PIN` + `X-Staff-Id`)*
- `POST /api/research/laboratory-results/{record_id}/correct` *(auth: `X-HemoPi-PIN` + `X-Staff-Id`; resets verification)*
- `POST /api/research/sessions/{session_id}/pair-laboratory` *(auth: `X-HemoPi-PIN` + `X-Staff-Id`; prevents duplicates; stays `pending_review` if `HEMOPI_PAIRING_MAX_INTERVAL_HOURS` undefined)*

## Transport & Auth Note (F-10)
Write/verify/correct/pair endpoints require constant-time verified `X-HemoPi-PIN` plus `X-Staff-Id` header (never trusts client-supplied body `recorded_by`). Before collecting real participant data on clinic/hospital Wi-Fi, deploy TLS/HTTPS reverse proxy, strict CORS allowlist, per-user RBAC, and Git history cleanup of `data/setup_pin.txt` & `data/patients.json`.
