"""Strict clinical & file data validation layer.

Rules:
- Never silently convert missing clinical measurements into 0.
- Never silently ignore invalid data types, out-of-range numbers, or malformed CSVs.
- Always preserve separation between raw input and validated structures.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from models.schemas import FluidBalanceEntry, SerumCreatininePoint, UrineOutputPoint
from utils.formatting import to_ist_aware


class ClinicalValidationError(ValueError):
    """Raised when clinical values or uploaded datasets fail strict schema checks."""


def validate_creatinine_input(value_mg_dl: Any, timestamp: Any) -> SerumCreatininePoint:
    if value_mg_dl is None or (isinstance(value_mg_dl, float) and pd.isna(value_mg_dl)):
        raise ClinicalValidationError("Serum creatinine cannot be empty.")
    try:
        val = float(value_mg_dl)
    except (TypeError, ValueError) as exc:
        raise ClinicalValidationError(f"Invalid serum creatinine value: {value_mg_dl!r}") from exc
    if val <= 0.0 or val > 30.0:
        raise ClinicalValidationError(f"Serum creatinine {val} mg/dL is outside valid physiological bounds (0, 30].")

    ts = _parse_timestamp(timestamp)
    return SerumCreatininePoint(timestamp=ts, value_mg_dl=val, source="USER INPUT (VALIDATED)")


def validate_urine_output_input(volume_ml: Any, duration_hours: Any, timestamp: Any) -> UrineOutputPoint:
    if volume_ml is None or (isinstance(volume_ml, float) and pd.isna(volume_ml)):
        raise ClinicalValidationError("Urine output volume cannot be empty (missing is not zero).")
    try:
        vol = float(volume_ml)
        dur = float(duration_hours)
    except (TypeError, ValueError) as exc:
        raise ClinicalValidationError("Urine output and duration must be numeric.") from exc

    if vol < 0.0 or vol > 5000.0:
        raise ClinicalValidationError(f"Urine volume {vol} mL is out of valid range [0, 5000].")
    if dur <= 0.0 or dur > 24.0:
        raise ClinicalValidationError(f"Measurement duration {dur} h must be in (0, 24].")

    ts = _parse_timestamp(timestamp)
    return UrineOutputPoint(timestamp=ts, volume_ml=vol, duration_hours=dur, source="BEDSIDE INPUT (VALIDATED)")


def validate_fluid_entry(
    intake_iv_ml: float,
    intake_oral_feed_ml: float,
    intake_blood_ml: float,
    output_urine_ml: float,
    output_uf_ml: float,
    output_drain_ml: float,
    timestamp: Any,
    recorded_by_role: str = "ICU Nurse",
) -> FluidBalanceEntry:
    vals = [intake_iv_ml, intake_oral_feed_ml, intake_blood_ml, output_urine_ml, output_uf_ml, output_drain_ml]
    if any(v is None or (isinstance(v, float) and pd.isna(v)) for v in vals):
        raise ClinicalValidationError("All fluid fields must be explicitly numeric; missing fields cannot be silently treated as zero.")
    ts = _parse_timestamp(timestamp)
    return FluidBalanceEntry(
        timestamp=ts,
        intake_iv_ml=float(intake_iv_ml),
        intake_oral_feed_ml=float(intake_oral_feed_ml),
        intake_blood_ml=float(intake_blood_ml),
        output_urine_ml=float(output_urine_ml),
        output_uf_ml=float(output_uf_ml),
        output_drain_ml=float(output_drain_ml),
        recorded_by_role=recorded_by_role,
        source="BEDSIDE FLOWSHEET (VALIDATED)",
    )


def validate_uploaded_lab_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    """Validate uploaded CSV/tabular lab files and return full error & quality report."""
    required_cols = {"uhid", "timestamp", "parameter", "value", "unit"}
    raw_cols = {str(c).strip().lower() for c in df.columns}
    missing_cols = sorted(required_cols - raw_cols)
    if missing_cols:
        return {
            "is_valid": False,
            "row_count": len(df),
            "valid_rows": 0,
            "missing_columns": missing_cols,
            "errors": [f"Missing required column(s): {', '.join(missing_cols)}"],
            "warnings": [],
            "duplicate_count": 0,
            "validated_df": pd.DataFrame(),
        }

    norm = df.copy()
    norm.columns = [str(c).strip().lower() for c in norm.columns]

    errors: list[str] = []
    warnings: list[str] = []
    valid_indices: list[int] = []

    allowed_units = {
        "scr": {"mg/dl"},
        "serum_creatinine": {"mg/dl"},
        "k": {"meq/l", "mmol/l"},
        "potassium": {"meq/l", "mmol/l"},
        "hco3": {"meq/l", "mmol/l"},
        "bicarbonate": {"meq/l", "mmol/l"},
        "uacr": {"mg/g"},
        "uo": {"ml", "ml/h"},
    }

    for idx, row in norm.iterrows():
        row_num = int(idx) + 1
        uhid = str(row.get("uhid", "")).strip()
        if not uhid or uhid.lower() in {"nan", "none"}:
            errors.append(f"Row {row_num}: Missing UHID.")
            continue

        try:
            _parse_timestamp(row.get("timestamp"))
        except ClinicalValidationError as exc:
            errors.append(f"Row {row_num}: {exc}")
            continue

        param = str(row.get("parameter", "")).strip().lower()
        if not param or param in {"nan", "none"}:
            errors.append(f"Row {row_num}: Missing parameter name.")
            continue

        raw_val = row.get("value")
        if pd.isna(raw_val) or str(raw_val).strip() == "":
            errors.append(f"Row {row_num}: Missing numeric value for '{param}' (never treated as 0).")
            continue

        try:
            num_val = float(raw_val)
        except (TypeError, ValueError):
            errors.append(f"Row {row_num}: Non-numeric value {raw_val!r} for '{param}'.")
            continue

        if num_val < 0:
            errors.append(f"Row {row_num}: Negative value {num_val} invalid for '{param}'.")
            continue

        unit = str(row.get("unit", "")).strip().lower()
        if param in allowed_units and unit not in allowed_units[param]:
            errors.append(f"Row {row_num}: Unexpected unit {unit!r} for '{param}' (expected {sorted(allowed_units[param])}).")
            continue
        if param not in allowed_units:
            warnings.append(f"Row {row_num}: Unrecognized parameter '{param}' retained for review only.")

        valid_indices.append(idx)

    validated = norm.loc[valid_indices].copy() if valid_indices else pd.DataFrame(columns=norm.columns)
    dup_count = int(validated.duplicated(subset=["uhid", "timestamp", "parameter"]).sum()) if not validated.empty else 0
    if dup_count > 0:
        warnings.append(f"Detected {dup_count} duplicate (uhid, timestamp, parameter) row(s); source kept unaltered.")

    return {
        "is_valid": len(errors) == 0 and len(validated) > 0,
        "row_count": len(df),
        "valid_rows": len(validated),
        "missing_columns": [],
        "errors": errors,
        "warnings": warnings,
        "duplicate_count": dup_count,
        "validated_df": validated,
    }


def _parse_timestamp(ts: Any) -> datetime:
    if isinstance(ts, datetime):
        return to_ist_aware(ts)
    if ts is None or (isinstance(ts, float) and pd.isna(ts)):
        raise ClinicalValidationError("Timestamp is missing.")
    parsed = pd.to_datetime(str(ts).strip(), errors="coerce")
    if pd.isna(parsed):
        raise ClinicalValidationError(f"Invalid timestamp format: {ts!r}")
    return to_ist_aware(parsed.to_pydatetime())
