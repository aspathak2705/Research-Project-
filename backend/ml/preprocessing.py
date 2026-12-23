"""Traceable, non-destructive signal preprocessing for AS7341 and MAX30102."""

from __future__ import annotations

import statistics
from typing import Any

from backend.ml.schemas import RawSensorRecord

AS7341_CHANNELS = ("415", "445", "480", "515", "555", "590", "630", "680")
_ALIASES = {f"AS7341_{ch}nm": ch for ch in AS7341_CHANNELS}


def _canonical_channels(raw_channels: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in raw_channels.items():
        key = _ALIASES.get(k, k)
        if key in AS7341_CHANNELS:
            out[key] = float(v)
    return out


def preprocess_as7341(
    records: list[RawSensorRecord],
    *,
    dark_baseline: dict[str, float] | None = None,
    normalize_by_sum: bool = True,
) -> list[dict[str, Any]]:
    """Apply optional dark-baseline subtraction and sum normalization.

    Never interpolates missing physical sensor channels and never mutates raw records.
    """
    processed: list[dict[str, Any]] = []
    for rec in records:
        if rec.sensor_type != "as7341":
            continue
        ch_map = _canonical_channels(rec.raw_values.get("channels", {}))
        if len(ch_map) != len(AS7341_CHANNELS):
            continue
        corrected: dict[str, float] = {}
        for ch in AS7341_CHANNELS:
            base = float(dark_baseline.get(ch, 0.0)) if dark_baseline else 0.0
            corrected[ch] = max(0.0, ch_map[ch] - base)
        total = sum(corrected.values())
        normalized = (
            {ch: (corrected[ch] / total if total > 0 else 0.0) for ch in AS7341_CHANNELS}
            if normalize_by_sum
            else dict(corrected)
        )
        processed.append(
            {
                "timestamp": rec.timestamp,
                "research_session_id": rec.research_session_id,
                "anonymised_patient_id": rec.anonymised_patient_id,
                "channels_corrected": corrected,
                "channels_normalized": normalized,
                "total_intensity": total,
                "provenance": rec.provenance,
            }
        )
    return processed


def preprocess_max30102(
    records: list[RawSensorRecord],
    *,
    moving_avg_window: int = 3,
) -> list[dict[str, Any]]:
    """Extract DC/AC components and light moving-average smoothing for MAX30102.

    Preserves raw Red/IR values alongside derived components.
    """
    max_recs = [r for r in records if r.sensor_type == "max30102"]
    if not max_recs:
        return []
    reds = [float(r.raw_values["red"]) for r in max_recs]
    irs = [float(r.raw_values["ir"]) for r in max_recs]
    red_dc = statistics.mean(reds)
    ir_dc = statistics.mean(irs)

    processed: list[dict[str, Any]] = []
    win = max(1, moving_avg_window)
    for idx, rec in enumerate(max_recs):
        start = max(0, idx - win + 1)
        red_smooth = statistics.mean(reds[start : idx + 1])
        ir_smooth = statistics.mean(irs[start : idx + 1])
        processed.append(
            {
                "timestamp": rec.timestamp,
                "research_session_id": rec.research_session_id,
                "anonymised_patient_id": rec.anonymised_patient_id,
                "red_raw": reds[idx],
                "ir_raw": irs[idx],
                "red_dc": red_dc,
                "ir_dc": ir_dc,
                "red_ac": red_smooth - red_dc,
                "ir_ac": ir_smooth - ir_dc,
                "provenance": rec.provenance,
            }
        )
    return processed
