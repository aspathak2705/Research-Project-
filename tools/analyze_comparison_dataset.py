"""Reproducible anonymised analyzer for comparison CSV/XLSX files (zero PII output)."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np


def compute_metrics(actual: np.ndarray, pred: np.ndarray) -> dict:
    err = pred - actual
    sd = float(np.std(err, ddof=1)) if len(err) > 1 else 0.0
    bias = float(np.mean(err))
    return {
        "n": int(len(actual)),
        "actual_mean": round(float(np.mean(actual)), 3),
        "actual_sd": round(float(np.std(actual, ddof=1)), 3) if len(actual) > 1 else 0.0,
        "actual_min": round(float(np.min(actual)), 3),
        "actual_max": round(float(np.max(actual)), 3),
        "pred_mean": round(float(np.mean(pred)), 3),
        "pred_sd": round(float(np.std(pred, ddof=1)), 3) if len(pred) > 1 else 0.0,
        "mae": round(float(np.mean(np.abs(err))), 3),
        "rmse": round(float(np.sqrt(np.mean(err ** 2))), 3),
        "bias": round(bias, 3),
        "mape_pct": round(float(np.mean(np.abs(err) / actual) * 100.0), 2),
        "ba_sd": round(sd, 3),
        "ba_loa_low": round(bias - 1.96 * sd, 3),
        "ba_loa_high": round(bias + 1.96 * sd, 3),
        "max_abs_err": round(float(np.max(np.abs(err))), 3),
    }


def analyze_csv(path: Path) -> dict:
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            # Explicitly drop Patient name immediately
            rows.append((float(row["Act_Hgb"]), float(row["Pred_Hgb"]), float(row["Act_RBC"]), float(row["Pred_RBC"])))
    arr = np.array(rows, dtype=float)
    return {
        "hb": compute_metrics(arr[:, 0], arr[:, 1]),
        "rbc": compute_metrics(arr[:, 2], arr[:, 3]),
        "contains_sensor_features": False,
        "contains_patient_names": False,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python tools/analyze_comparison_dataset.py <path-to-csv>")
        sys.exit(2)
    print(json.dumps(analyze_csv(Path(sys.argv[1])), indent=2))
