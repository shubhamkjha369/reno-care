"""Programmatic analytics, derived KPIs, NABH 6th Ed quality metrics, and PII-safe export."""

from __future__ import annotations

import re
from typing import Any

from models.schemas import PatientRecord
from services.clinical_service import evaluate_kdigo_aki
from services.patient_service import list_audit_events, list_consults


def compute_dashboard_kpis(patients: list[PatientRecord]) -> dict[str, Any]:
    """Derive all dashboard counts mathematically from current patient records."""
    total_patients = len(patients)
    icu_patients = [p for p in patients if "ICU" in p.unit]
    active_rrt = sum(1 for p in patients if any(r.status == "Active" for r in p.rrt_orders))

    stage_counts = {0: 0, 1: 0, 2: 0, 3: 0, "incomplete": 0}
    pending_drug_checks = 0
    post_aki_opd = 0
    transplant_active = 0

    for p in patients:
        ev = evaluate_kdigo_aki(p)
        if ev.overall_stage is None:
            stage_counts["incomplete"] += 1
        else:
            stage_counts[ev.overall_stage] += 1

        pending_drug_checks += sum(
            1 for m in p.medications if m.is_nephrotoxic_flagged and not m.pharmacist_checked
        )
        if p.is_discharged_aki_survivor:
            post_aki_opd += 1
        if p.unit == "Transplant ICU" or p.transplant.notto_epratyaropan_ref_id:
            transplant_active += 1

    consults = list_consults()
    pending_consults = sum(1 for c in consults if c["status"] != "Reviewed & Signed")

    return {
        "total_patients": total_patients,
        "icu_patients": len(icu_patients),
        "aki_stage_2_or_3": stage_counts[2] + stage_counts[3],
        "aki_stage_counts": stage_counts,
        "active_rrt_patients": active_rrt,
        "pending_drug_checks": pending_drug_checks,
        "pending_consults": pending_consults,
        "post_aki_opd_count": post_aki_opd,
        "transplant_count": transplant_active,
    }


def compute_nabh_quality_summary(patients: list[PatientRecord]) -> dict[str, Any]:
    """Derive MOM and CQI audit metrics from actual records (never hardcoded)."""
    flagged_meds = [m for p in patients for m in p.medications if m.is_nephrotoxic_flagged]
    checked_meds = [m for m in flagged_meds if m.pharmacist_checked]

    mom_check_pct: float | None = None
    if flagged_meds:
        mom_check_pct = round((len(checked_meds) / len(flagged_meds)) * 100.0, 1)

    rrt_orders = [r for p in patients for r in p.rrt_orders]
    rca_or_hep_checked = [r for r in rrt_orders if r.ica_or_aptt_checked]
    rrt_safety_pct: float | None = None
    if rrt_orders:
        rrt_safety_pct = round((len(rca_or_hep_checked) / len(rrt_orders)) * 100.0, 1)

    audits = list_audit_events(limit=500)
    return {
        "flagged_nephrotoxic_meds": len(flagged_meds),
        "checked_nephrotoxic_meds": len(checked_meds),
        "mom_check_compliance_pct": mom_check_pct,
        "total_rrt_orders": len(rrt_orders),
        "rrt_anticoag_checked_pct": rrt_safety_pct,
        "total_audit_events": len(audits),
    }


def redact_pii_text(text: str) -> str:
    """Redact common identifiers (UHIDs, ABHA IDs, phone numbers) for anonymized audit export."""
    out = re.sub(r"\b(?:(?:DEMO|HOSP)-)?UHID-\d+\b|\bMIMIC-\d+\b|\bUCI-CKD-\d+\b", "[REDACTED_UHID]", text)
    out = re.sub(r"\b\d{2}-\d{4}-\d{4}-\d{4}\b", "[REDACTED_ABHA]", out)
    out = re.sub(r"\b(?:\+91[-\s]?)?[6-9]\d{9}\b", "[REDACTED_PHONE]", out)
    return out
