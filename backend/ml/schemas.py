"""Unified schemas for Phase 3 ML ingestion, validation, lab records, and inference."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Optional

from backend.ml import (
    DATASET_SCHEMA_VERSION,
    FEATURE_SCHEMA_VERSION,
    PREPROCESSING_VERSION,
    SCHEMA_VERSION,
)


class ValidationOutcome(str, Enum):
    VALID = "valid"
    INVALID = "invalid"
    WARNING = "warning"
    REJECTED = "rejected"


class LabRecordState(str, Enum):
    PENDING = "pending"
    ENTERED = "entered"
    VERIFIED = "verified"
    CORRECTED = "corrected"
    REJECTED = "rejected"


class PairingStatus(str, Enum):
    PAIRED_VERIFIED = "paired_verified"
    PENDING_REVIEW = "pending_review"
    REJECTED = "rejected"


class PredictionStatus(str, Enum):
    NOT_AVAILABLE = "NOT_AVAILABLE"
    NOT_TRAINED = "NOT_TRAINED"
    NOT_APPROVED = "NOT_APPROVED"
    INCOMPATIBLE_FEATURES = "INCOMPATIBLE_FEATURES"
    SENSOR_DATA_INVALID = "SENSOR_DATA_INVALID"
    PREDICTION_AVAILABLE = "PREDICTION_AVAILABLE"
    PREDICTION_FAILED = "PREDICTION_FAILED"


@dataclass(frozen=True)
class RawSensorRecord:
    research_session_id: str
    anonymised_patient_id: str
    sensor_type: str  # "as7341" | "max30102"
    raw_values: dict[str, Any]
    timestamp: float
    device_id: str
    acquisition_config: dict[str, Any] = field(default_factory=dict)
    validation_status: str = ValidationOutcome.VALID.value
    provenance: str = "physical_sensor"  # "physical_sensor" | "synthetic_test"
    schema_version: str = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationResult:
    outcome: ValidationOutcome
    error_codes: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    @property
    def is_usable(self) -> bool:
        return self.outcome in (ValidationOutcome.VALID, ValidationOutcome.WARNING)


@dataclass(frozen=True)
class SensorWindow:
    window_id: str
    research_session_id: str
    anonymised_patient_id: str
    sensor_type: str
    start_timestamp: float
    end_timestamp: float
    sample_count: int
    samples: list[dict[str, Any]]
    quality_metrics: dict[str, Any] = field(default_factory=dict)
    provenance: str = "physical_sensor"


@dataclass(frozen=True)
class FeatureRecord:
    window_id: str
    research_session_id: str
    anonymised_patient_id: str
    as7341_features: dict[str, float]
    max30102_features: dict[str, float]
    cross_sensor_features: dict[str, float]
    quality_features: dict[str, Any]
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    preprocessing_version: str = PREPROCESSING_VERSION
    provenance: str = "physical_sensor"

    def flat_numeric_features(self) -> dict[str, float]:
        merged: dict[str, float] = {}
        merged.update(self.as7341_features)
        merged.update(self.max30102_features)
        merged.update(self.cross_sensor_features)
        return merged


@dataclass(frozen=True)
class DatasetManifest:
    dataset_id: str
    dataset_schema_version: str = DATASET_SCHEMA_VERSION
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    preprocessing_version: str = PREPROCESSING_VERSION
    created_at: str = ""
    source_session_ids: list[str] = field(default_factory=list)
    patient_count: int = 0
    session_count: int = 0
    valid_window_count: int = 0
    rejected_record_count: int = 0
    exclusion_reasons: dict[str, int] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
