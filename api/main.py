"""FastAPI REST layer exposing RenalCare India domain services and interoperability parsers."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from integrations.abdm_simulator import build_abdm_consent_preview, get_integration_status
from integrations.fhir_builder import build_fhir_r4_bundle, validate_fhir_bundle_structure
from integrations.hl7_parser import parse_hl7_message
from services.analytics_service import compute_dashboard_kpis, compute_nabh_quality_summary
from services.clinical_service import compute_ckd_epi_2021_egfr, compute_fluid_balance_summary, evaluate_kdigo_aki
from services.patient_service import get_patient, init_storage, list_audit_events, list_patients

app = FastAPI(
    title="RenalCare India API (Track A Prototype)",
    version="0.1.0-prototype",
    description="Shared REST backend powering Streamlit and future mobile/desktop clients.",
)


class HL7ParseRequest(BaseModel):
    raw_message: str


@app.get("/health")
def health_check() -> dict[str, Any]:
    init_storage()
    return {
        "status": "ok",
        "mode": "PROTOTYPE_DEMO_DATA",
        "integrations": get_integration_status(),
    }


@app.get("/patients")
def get_all_patients() -> list[dict[str, Any]]:
    patients = list_patients()
    out: list[dict[str, Any]] = []
    for p in patients:
        kdigo = evaluate_kdigo_aki(p)
        latest_scr = kdigo.latest_scr_mg_dl
        egfr, _ = compute_ckd_epi_2021_egfr(latest_scr, p.age_years, p.sex)
        out.append(
            {
                "uhid": p.uhid,
                "display_name": p.display_name,
                "unit": p.unit,
                "bed_number": p.bed_number,
                "kdigo_stage": kdigo.overall_stage,
                "kdigo_note": kdigo.status_note,
                "latest_scr_mg_dl": latest_scr,
                "egfr_ml_min_1_73m2": egfr,
                "data_provenance": p.data_provenance,
            }
        )
    return out


@app.get("/patients/{uhid}")
def get_single_patient(uhid: str) -> dict[str, Any]:
    p = get_patient(uhid)
    if p is None:
        raise HTTPException(status_code=404, detail=f"Patient '{uhid}' not found.")
    kdigo = evaluate_kdigo_aki(p)
    egfr, egfr_note = compute_ckd_epi_2021_egfr(kdigo.latest_scr_mg_dl, p.age_years, p.sex)
    fluid = compute_fluid_balance_summary(p)
    return {
        "patient": p.model_dump(mode="json"),
        "kdigo_evaluation": asdict(kdigo),
        "egfr": {"value": egfr, "note": egfr_note},
        "fluid_balance": fluid,
        "abdm_consent_preview": build_abdm_consent_preview(p),
    }


@app.get("/patients/{uhid}/fhir")
def get_patient_fhir_bundle(uhid: str) -> dict[str, Any]:
    p = get_patient(uhid)
    if p is None:
        raise HTTPException(status_code=404, detail=f"Patient '{uhid}' not found.")
    bundle = build_fhir_r4_bundle(p)
    valid, issues = validate_fhir_bundle_structure(bundle)
    return {"valid_structure": valid, "issues": issues, "bundle": bundle}


@app.post("/hl7/parse")
def parse_hl7_endpoint(req: HL7ParseRequest) -> dict[str, Any]:
    try:
        res = parse_hl7_message(req.raw_message)
        return res.model_dump(mode="json")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/analytics/kpis")
def get_kpis() -> dict[str, Any]:
    return compute_dashboard_kpis(list_patients())


@app.get("/analytics/nabh")
def get_nabh_report() -> dict[str, Any]:
    patients = list_patients()
    return {
        "quality_summary": compute_nabh_quality_summary(patients),
        "recent_audit_events": [e.model_dump(mode="json") for e in list_audit_events(limit=50)],
    }
