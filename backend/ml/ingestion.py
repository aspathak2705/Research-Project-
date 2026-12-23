"""Unified raw sensor ingestion preserving authentic driver channels and provenance."""

from __future__ import annotations

from typing import Any

from backend.ml import SCHEMA_VERSION
from backend.ml.schemas import RawSensorRecord

AS7341_DEFAULT_CHANNELS = ("415", "445", "480", "515", "555", "590", "630", "680")


def ingest_as7341(
    *,
    research_session_id: str,
    anonymised_patient_id: str,
    channels: dict[str, Any],
    timestamp: float,
    device_id: str = "HemoPi-001",
    integration_time_ms: float | None = None,
    gain: int | float | None = None,
    saturated: bool = False,
    measurement_complete: bool = True,
    smux_complete: bool = True,
    provenance: str = "physical_sensor",
) -> RawSensorRecord:
    """Wrap raw AS7341 driver reading into an immutable RawSensorRecord."""
    raw_values = {
        "channels": dict(channels),
        "units": "raw counts",
        "saturated": bool(saturated),
        "measurement_complete": bool(measurement_complete),
        "smux_complete": bool(smux_complete),
    }
    config = {
        "integration_time_ms": integration_time_ms,
        "gain": gain,
        "i2c_address": "0x39",
    }
    return RawSensorRecord(
        research_session_id=research_session_id,
        anonymised_patient_id=anonymised_patient_id,
        sensor_type="as7341",
        raw_values=raw_values,
        timestamp=timestamp,
        device_id=device_id,
        acquisition_config=config,
        provenance=provenance,
        schema_version=SCHEMA_VERSION,
    )


def ingest_max30102(
    *,
    research_session_id: str,
    anonymised_patient_id: str,
    red: Any,
    ir: Any,
    timestamp: float,
    device_id: str = "HemoPi-001",
    finger_detected: bool = False,
    overflow_count: int = 0,
    fresh: bool = True,
    sample_rate_hz: float | None = 100.0,
    provenance: str = "physical_sensor",
) -> RawSensorRecord:
    """Wrap raw MAX30102 driver reading into an immutable RawSensorRecord."""
    raw_values = {
        "red": red,
        "ir": ir,
        "units": "ADC counts",
        "finger_detected": bool(finger_detected),
        "overflow_count": int(overflow_count),
        "fresh": bool(fresh),
    }
    config = {
        "sample_rate_hz": sample_rate_hz,
        "i2c_address": "0x57",
        "mode": "spo2_red_ir",
    }
    return RawSensorRecord(
        research_session_id=research_session_id,
        anonymised_patient_id=anonymised_patient_id,
        sensor_type="max30102",
        raw_values=raw_values,
        timestamp=timestamp,
        device_id=device_id,
        acquisition_config=config,
        provenance=provenance,
        schema_version=SCHEMA_VERSION,
    )
