"""Independent AS7341, MAX30102, and timestamp-gated cross-sensor feature extraction."""

from __future__ import annotations

import statistics
from typing import Any

from backend.ml import FEATURE_SCHEMA_VERSION, PREPROCESSING_VERSION
from backend.ml.preprocessing import AS7341_CHANNELS
from backend.ml.schemas import FeatureRecord, SensorWindow
from backend.ml.segmentation import windows_are_synchronized


def _iqr(values: list[float]) -> float:
    if len(values) < 4:
        return max(values) - min(values) if values else 0.0
    s = sorted(values)
    mid = len(s) // 2
    q1 = statistics.median(s[:mid])
    q3 = statistics.median(s[mid:] if len(s) % 2 == 0 else s[mid + 1 :])
    return q3 - q1


def extract_as7341_features(window: SensorWindow) -> dict[str, float]:
    feats: dict[str, float] = {}
    for ch in AS7341_CHANNELS:
        vals = [float(s["channels_corrected"][ch]) for s in window.samples]
        mean_v = statistics.mean(vals)
        std_v = statistics.pstdev(vals) if len(vals) > 1 else 0.0
        feats[f"as7341_{ch}_mean"] = mean_v
        feats[f"as7341_{ch}_median"] = statistics.median(vals)
        feats[f"as7341_{ch}_std"] = std_v
        feats[f"as7341_{ch}_min"] = min(vals)
        feats[f"as7341_{ch}_max"] = max(vals)
        feats[f"as7341_{ch}_iqr"] = _iqr(vals)
        feats[f"as7341_{ch}_cv"] = (std_v / mean_v) if mean_v > 0 else 0.0

    # Simple spectral ratios (555/680 and 590/630)
    m555 = feats["as7341_555_mean"]
    m680 = feats["as7341_680_mean"]
    m590 = feats["as7341_590_mean"]
    m630 = feats["as7341_630_mean"]
    feats["as7341_ratio_555_680"] = (m555 / m680) if m680 > 0 else 0.0
    feats["as7341_ratio_590_630"] = (m590 / m630) if m630 > 0 else 0.0
    return feats


def extract_max30102_features(window: SensorWindow) -> dict[str, float]:
    reds = [float(s["red_raw"]) for s in window.samples]
    irs = [float(s["ir_raw"]) for s in window.samples]
    red_ac = [float(s["red_ac"]) for s in window.samples]
    ir_ac = [float(s["ir_ac"]) for s in window.samples]

    red_mean = statistics.mean(reds)
    ir_mean = statistics.mean(irs)
    red_amp = max(red_ac) - min(red_ac) if red_ac else 0.0
    ir_amp = max(ir_ac) - min(ir_ac) if ir_ac else 0.0

    red_ac_dc = (red_amp / red_mean) if red_mean > 0 else 0.0
    ir_ac_dc = (ir_amp / ir_mean) if ir_mean > 0 else 0.0
    return {
        "max30102_red_mean": red_mean,
        "max30102_ir_mean": ir_mean,
        "max30102_red_std": statistics.pstdev(reds) if len(reds) > 1 else 0.0,
        "max30102_ir_std": statistics.pstdev(irs) if len(irs) > 1 else 0.0,
        "max30102_red_ac_amp": red_amp,
        "max30102_ir_ac_amp": ir_amp,
        "max30102_red_ac_dc": red_ac_dc,
        "max30102_ir_ac_dc": ir_ac_dc,
        "max30102_r_ratio": (red_ac_dc / ir_ac_dc) if ir_ac_dc > 0 else 0.0,
    }


def extract_cross_sensor_features(
    as_window: SensorWindow | None,
    max_window: SensorWindow | None,
    as_feats: dict[str, float],
    max_feats: dict[str, float],
    *,
    max_skew_seconds: float = 0.5,
) -> dict[str, float]:
    """Return cross-sensor ratio features only when windows are timestamp-synchronized."""
    if not windows_are_synchronized(as_window, max_window, max_skew_seconds=max_skew_seconds):
        return {}
    red_m = max_feats.get("max30102_red_mean", 0.0)
    a680 = as_feats.get("as7341_680_mean", 0.0)
    return {
        "cross_as680_to_maxred": (a680 / red_m) if red_m > 0 else 0.0,
    }


def build_feature_record(
    *,
    as_window: SensorWindow | None,
    max_window: SensorWindow | None,
    max_skew_seconds: float = 0.5,
) -> FeatureRecord:
    ref = as_window or max_window
    if ref is None:
        raise ValueError("At least one sensor window is required.")
    as_feats = extract_as7341_features(as_window) if as_window else {}
    max_feats = extract_max30102_features(max_window) if max_window else {}
    cross_feats = extract_cross_sensor_features(
        as_window, max_window, as_feats, max_feats, max_skew_seconds=max_skew_seconds
    )
    return FeatureRecord(
        window_id=ref.window_id,
        research_session_id=ref.research_session_id,
        anonymised_patient_id=ref.anonymised_patient_id,
        as7341_features=as_feats,
        max30102_features=max_feats,
        cross_sensor_features=cross_feats,
        quality_features={
            "synchronized": bool(cross_feats),
            "as7341_samples": as_window.sample_count if as_window else 0,
            "max30102_samples": max_window.sample_count if max_window else 0,
        },
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        preprocessing_version=PREPROCESSING_VERSION,
        provenance=ref.provenance,
    )
