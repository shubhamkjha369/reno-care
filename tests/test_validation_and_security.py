"""Security sandboxing, rate limiting, strict clinical validation & PII redaction tests."""

import pandas as pd
import pytest

from services.analytics_service import redact_pii_text
from services.validation_service import (
    ClinicalValidationError,
    validate_creatinine_input,
    validate_fluid_entry,
    validate_uploaded_lab_dataframe,
    validate_urine_output_input,
)
from utils.configuration import SecurityViolationError, SlidingWindowRateLimiter, WorkspaceSandbox
from utils.formatting import mask_uhid_for_log


def test_workspace_sandbox_blocks_traversal_and_secrets():
    sb = WorkspaceSandbox()
    with pytest.raises(SecurityViolationError):
        sb.resolve_safe_path("../../Windows/System32/drivers/etc/hosts")
    with pytest.raises(SecurityViolationError):
        sb.resolve_safe_path(".env")
    # Safe relative read must succeed
    safe = sb.resolve_safe_path("data/reference/renal_drug_reference.json")
    assert safe.exists()


def test_rate_limiter_enforces_window():
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=60.0)
    rl.check("u1")
    rl.check("u1")
    with pytest.raises(SecurityViolationError):
        rl.check("u1")


def test_clinical_validators_reject_missing_and_out_of_range():
    with pytest.raises(ClinicalValidationError):
        validate_creatinine_input(None, "2026-12-06 10:00:00")
    with pytest.raises(ClinicalValidationError):
        validate_creatinine_input(-1.2, "2026-12-06 10:00:00")
    with pytest.raises(ClinicalValidationError):
        validate_urine_output_input(float("nan"), 1.0, "2026-12-06 10:00:00")
    with pytest.raises(ClinicalValidationError):
        validate_fluid_entry(100.0, None, 0.0, 50.0, 0.0, 0.0, "2026-12-06 10:00:00")  # type: ignore[arg-type]


def test_uploaded_lab_csv_validator():
    # Missing columns
    bad_cols = validate_uploaded_lab_dataframe(pd.DataFrame([{"uhid": "A", "value": 1.2}]))
    assert bad_cols["is_valid"] is False
    assert "timestamp" in bad_cols["missing_columns"]

    # Mixed valid + invalid + duplicate rows
    df = pd.DataFrame(
        [
            {"uhid": "MIMIC-10025612", "timestamp": "2026-12-06 10:00:00", "parameter": "scr", "value": 2.1, "unit": "mg/dL"},
            {"uhid": "MIMIC-10025612", "timestamp": "2026-12-06 10:00:00", "parameter": "scr", "value": 2.1, "unit": "mg/dL"},
            {"uhid": "MIMIC-10006053", "timestamp": "2026-12-06 11:00:00", "parameter": "scr", "value": -0.4, "unit": "mg/dL"},
            {"uhid": "MIMIC-10027602", "timestamp": "2026-12-06 12:00:00", "parameter": "k", "value": 5.1, "unit": "mg/dL"},
        ]
    )
    report = validate_uploaded_lab_dataframe(df)
    assert report["valid_rows"] == 2
    assert report["duplicate_count"] == 1
    assert len(report["errors"]) == 2


def test_pii_redaction_and_masking():
    text = "Patient MIMIC-10025612 ABHA 91-4400-1001-0001 phone +91 9876543210"
    red = redact_pii_text(text)
    assert "MIMIC-10025612" not in red
    assert "91-4400-1001-0001" not in red
    assert "9876543210" not in red
    assert mask_uhid_for_log("MIMIC-10025612") == "**********5612"
