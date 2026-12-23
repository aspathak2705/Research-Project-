"""Configurable segmentation, windowing, and timestamp-based synchronization."""

from __future__ import annotations

from typing import Any

from backend.ml.schemas import SensorWindow


def segment_samples(
    samples: list[dict[str, Any]],
    *,
    research_session_id: str,
    anonymised_patient_id: str,
    sensor_type: str,
    window_size: int = 8,
    overlap: int = 4,
    provenance: str = "physical_sensor",
) -> list[SensorWindow]:
    """Slice ordered samples into overlapping windows preserving original timestamps."""
    if window_size <= 0:
        raise ValueError("window_size must be positive.")
    if overlap < 0 or overlap >= window_size:
        raise ValueError("overlap must be >= 0 and < window_size.")
    if len(samples) < window_size:
        return []

    ordered = sorted(samples, key=lambda s: float(s["timestamp"]))
    step = window_size - overlap
    windows: list[SensorWindow] = []
    idx = 0
    w_num = 0
    while idx + window_size <= len(ordered):
        chunk = ordered[idx : idx + window_size]
        windows.append(
            SensorWindow(
                window_id=f"{research_session_id}_{sensor_type}_w{w_num:03d}",
                research_session_id=research_session_id,
                anonymised_patient_id=anonymised_patient_id,
                sensor_type=sensor_type,
                start_timestamp=float(chunk[0]["timestamp"]),
                end_timestamp=float(chunk[-1]["timestamp"]),
                sample_count=len(chunk),
                samples=chunk,
                quality_metrics={
                    "duration_sec": max(0.0, float(chunk[-1]["timestamp"]) - float(chunk[0]["timestamp"])),
                },
                provenance=provenance,
            )
        )
        idx += step
        w_num += 1
    return windows


def windows_are_synchronized(
    as_window: SensorWindow | None,
    max_window: SensorWindow | None,
    *,
    max_skew_seconds: float = 0.5,
) -> bool:
    """True only when both sensor windows overlap temporally within max_skew_seconds.

    Never aligns windows artificially by row index.
    """
    if as_window is None or max_window is None:
        return False
    if as_window.research_session_id != max_window.research_session_id:
        return False
    start_diff = abs(as_window.start_timestamp - max_window.start_timestamp)
    end_diff = abs(as_window.end_timestamp - max_window.end_timestamp)
    return start_diff <= max_skew_seconds and end_diff <= max_skew_seconds
