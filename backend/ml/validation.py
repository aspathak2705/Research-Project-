"""Raw record and feature vector validation (reusing Phase 1 sensor validators)."""

from __future__ import annotations

import math
from typing import Any

from backend.ml import SCHEMA_VERSION
from backend.ml.schemas import FeatureRecord, RawSensorRecord, ValidationOutcome, ValidationResult
from processing.as7341_validator import AS7341Validator
from processing.max30102_validator import MAX30102Validator

_AS_VALIDATOR = AS7341Validator()
_MAX_VALIDATOR = MAX30102Validator()


def validate_raw_record(record: RawSensorRecord) -> ValidationResult:
    errors: list[str] = []
    messages: list[str] = []
    warnings: list[str] = []

    if not record.research_session_id or not record.research_session_id.strip():
        errors.append("MISSING_SESSION_ID")
        messages.append("research_session_id is required.")
    if not record.anonymised_patient_id or not record.anonymised_patient_id.strip():
        errors.append("MISSING_PATIENT_ID")
        messages.append("anonymised_patient_id is required.")
    if record.schema_version != SCHEMA_VERSION:
        errors.append("UNEXPECTED_SCHEMA_VERSION")
        messages.append(f"Expected schema {SCHEMA_VERSION}, got {record.schema_version}.")
    if not isinstance(record.timestamp, (int, float)) or math.isnan(record.timestamp) or math.isinf(record.timestamp) or record.timestamp <= 0:
        errors.append("INVALID_TIMESTAMP")
        messages.append("Timestamp must be a positive finite number.")
    if not record.raw_values:
        errors.append("EMPTY_RAW_VALUES")
        messages.append("raw_values cannot be empty.")
        return ValidationResult(ValidationOutcome.REJECTED, errors, messages)

    if record.sensor_type == "as7341":
        channels = record.raw_values.get("channels")
        it = record.acquisition_config.get("integration_time_ms")
        gain = record.acquisition_config.get("gain")
        if it is not None and (not isinstance(it, (int, float)) or it <= 0):
            errors.append("AS7341_INVALID_INTEGRATION_TIME")
            messages.append("integration_time_ms must be positive.")
        if gain is not None and (not isinstance(gain, (int, float)) or gain <= 0):
            errors.append("AS7341_INVALID_GAIN")
            messages.append("gain must be positive.")
        res = _AS_VALIDATOR.validate_sample(
            channels=channels,
            measurement_complete=bool(record.raw_values.get("measurement_complete", True)),
            smux_complete=bool(record.raw_values.get("smux_complete", True)),
        )
        errors.extend(res.reasons)
        warnings.extend(res.warnings)
    elif record.sensor_type == "max30102":
        res = _MAX_VALIDATOR.validate_sample(
            red=record.raw_values.get("red"),
            ir=record.raw_values.get("ir"),
            finger_detected=bool(record.raw_values.get("finger_detected", False)),
            overflow_counter=int(record.raw_values.get("overflow_count", 0) or 0),
            fresh=bool(record.raw_values.get("fresh", True)),
        )
        errors.extend(res.reasons)
        warnings.extend(res.warnings)
    else:
        errors.append("UNKNOWN_SENSOR_TYPE")
        messages.append(f"Unsupported sensor_type: {record.sensor_type}.")

    if errors:
        return ValidationResult(ValidationOutcome.REJECTED, list(dict.fromkeys(errors)), messages or errors)
    if warnings:
        return ValidationResult(ValidationOutcome.WARNING, list(dict.fromkeys(warnings)), warnings)
    return ValidationResult(ValidationOutcome.VALID)


def validate_feature_record(record: FeatureRecord, required_keys: list[str] | None = None) -> ValidationResult:
    errors: list[str] = []
    messages: list[str] = []
    flat = record.flat_numeric_features()

    if not flat:
        return ValidationResult(ValidationOutcome.REJECTED, ["EMPTY_FEATURES"], ["No numeric features extracted."])

    if required_keys:
        missing = [k for k in required_keys if k not in flat]
        if missing:
            errors.append("MISSING_REQUIRED_FEATURES")
            messages.append(f"Missing required features: {missing}")

    for name, val in flat.items():
        if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
            errors.append("INVALID_FEATURE_TYPE")
            messages.append(f"Feature '{name}' is not numeric.")
        elif math.isnan(val) or math.isinf(val):
            errors.append("NON_FINITE_FEATURE")
            messages.append(f"Feature '{name}' is NaN or infinite.")

    if errors:
        return ValidationResult(ValidationOutcome.REJECTED, list(dict.fromkeys(errors)), messages)
    return ValidationResult(ValidationOutcome.VALID)
