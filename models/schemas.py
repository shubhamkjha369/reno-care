"""Pydantic domain schemas shared across Streamlit UI, Python services, and FastAPI."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

ClinicalRole = Literal[
    "Consultant Nephrologist",
    "ICU Resident / Intensivist",
    "ICU Nurse",
    "Clinical Pharmacist",
    "Transplant Coordinator",
    "Hospital Quality / NABH Lead",
    "Developer / System Admin",
]


class SerumCreatininePoint(BaseModel):
    timestamp: datetime
    value_mg_dl: float = Field(..., gt=0.0, le=30.0)
    source: str = "DEMO / SIMULATED LAB"


class UrineOutputPoint(BaseModel):
    timestamp: datetime
    volume_ml: float = Field(..., ge=0.0, le=5000.0)
    duration_hours: float = Field(default=1.0, gt=0.0, le=24.0)
    source: str = "DEMO / SIMULATED BEDSIDE"


class FluidBalanceEntry(BaseModel):
    timestamp: datetime
    intake_iv_ml: float = Field(default=0.0, ge=0.0, le=20000.0)
    intake_oral_feed_ml: float = Field(default=0.0, ge=0.0, le=10000.0)
    intake_blood_ml: float = Field(default=0.0, ge=0.0, le=10000.0)
    output_urine_ml: float = Field(default=0.0, ge=0.0, le=20000.0)
    output_uf_ml: float = Field(default=0.0, ge=0.0, le=20000.0)
    output_drain_ml: float = Field(default=0.0, ge=0.0, le=10000.0)
    recorded_by_role: str = "ICU Nurse"
    source: str = "DEMO / SIMULATED FLOWSHEET"


class ElectrolyteReading(BaseModel):
    timestamp: datetime
    potassium_meq_l: float | None = Field(default=None, ge=1.0, le=12.0)
    bicarbonate_meq_l: float | None = Field(default=None, ge=2.0, le=55.0)
    arterial_ph: float | None = Field(default=None, ge=6.5, le=7.9)
    lactate_mmol_l: float | None = Field(default=None, ge=0.1, le=30.0)
    uacr_mg_g: float | None = Field(default=None, ge=0.0, le=20000.0)
    albumin_g_dl: float | None = Field(default=None, ge=0.5, le=7.0)
    calcium_mg_dl: float | None = Field(default=None, ge=3.0, le=18.0)
    phosphorus_mg_dl: float | None = Field(default=None, ge=0.5, le=20.0)


class MedicationOrder(BaseModel):
    med_id: str
    drug_name: str
    dose: str
    route: str
    frequency: str
    started_at: datetime
    is_nephrotoxic_flagged: bool = False
    pharmacist_checked: bool = False
    checked_by: str | None = None
    checked_at: datetime | None = None
    review_note: str | None = None


class RRTSessionOrder(BaseModel):
    rrt_id: str
    modality: Literal["IHD", "SLED", "CRRT"]
    indication_note: str
    access_site: str
    catheter_age_days: int = Field(..., ge=0, le=365)
    dialysate_ml_h: float = Field(default=0.0, ge=0.0, le=60000.0)
    replacement_ml_h: float = Field(default=0.0, ge=0.0, le=10000.0)
    net_uf_ml_h: float = Field(default=0.0, ge=0.0, le=5000.0)
    anticoagulation: Literal["None / Saline Flush", "Heparin", "Regional Citrate (RCA)"]
    ica_or_aptt_checked: bool = False
    filter_hours: float = Field(default=0.0, ge=0.0, le=240.0)
    ordered_at: datetime
    status: Literal["Active", "Completed", "Planned"] = "Active"


class TransplantWorkup(BaseModel):
    notto_epratyaropan_ref_id: str | None = None
    recipient_abo: Literal["O", "A", "B", "AB", "Unknown"] = "Unknown"
    donor_type: Literal["Living Near-Relative", "Living Spouse", "Living Other", "Deceased Donor", "Not Applicable"] = "Not Applicable"
    donor_abo: Literal["O", "A", "B", "AB", "Unknown"] = "Unknown"
    hla_typing_status: Literal["Not Started", "Pending", "Completed"] = "Not Started"
    hla_antibody_dsa_status: Literal["Not Started", "Pending", "Completed"] = "Not Started"
    crossmatch_cdc_luminex_status: Literal["Not Started", "Pending", "Completed"] = "Not Started"
    cardiac_anesthesia_cleared: bool = False
    infectious_screen_cleared: bool = False
    thota_forms_completed: list[str] = Field(default_factory=list)
    tacrolimus_trough_ng_ml: float | None = Field(default=None, ge=0.0, le=60.0)
    dd_cfdna_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    dd_cfdna_date: str | None = None
    dd_cfdna_lab_source: str | None = None
    cmv_bkv_screen_status: str = "Information unavailable"


class PatientRecord(BaseModel):
    uhid: str
    abha_id: str | None = None
    display_name: str
    age_years: int = Field(..., ge=0, le=120)
    sex: Literal["M", "F", "Unknown"] = "Unknown"
    admission_weight_kg: float | None = Field(default=None, gt=1.0, le=300.0)
    unit: Literal["Medical ICU", "Surgical ICU", "Transplant ICU", "Nephrology OPD"]
    bed_number: str
    primary_etiology: str
    admitted_at: datetime
    baseline_scr_mg_dl: float | None = Field(default=None, gt=0.0, le=20.0)
    is_discharged_aki_survivor: bool = False
    opd_30d_due: str | None = None
    opd_90d_due: str | None = None
    on_chronic_dialysis: bool = False
    scr_series: list[SerumCreatininePoint] = Field(default_factory=list)
    uo_series: list[UrineOutputPoint] = Field(default_factory=list)
    fluid_entries: list[FluidBalanceEntry] = Field(default_factory=list)
    electrolytes: list[ElectrolyteReading] = Field(default_factory=list)
    medications: list[MedicationOrder] = Field(default_factory=list)
    rrt_orders: list[RRTSessionOrder] = Field(default_factory=list)
    transplant: TransplantWorkup = Field(default_factory=TransplantWorkup)
    data_provenance: str = "OPEN CLINICAL DATA — PhysioNet MIMIC-IV Demo v2.2 / UCI CKD"


class ExtractedFieldItem(BaseModel):
    field_name: str
    extracted_value: str
    unit: str = ""
    confidence: float = Field(..., ge=0.0, le=1.0)
    bbox_xywh: tuple[int, int, int, int] | None = None
    needs_review: bool = True


class OCRDocumentExtraction(BaseModel):
    document_type: Literal["Printed Lab Report", "Doctor Slip / Prescription", "ICU Flowsheet Photo"]
    engine_used: str
    is_simulated_fallback: bool = True
    sharpness_score: float
    image_width: int
    image_height: int
    fields: list[ExtractedFieldItem] = Field(default_factory=list)
    matched_renal_drugs: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AuditEvent(BaseModel):
    event_id: str
    timestamp_ist: str
    actor_role: str
    action_type: str
    uhid_masked: str
    summary: str
    nabh_chapter: str = "MOM / CQI"
    provenance: str = "PROTOTYPE AUDIT LOG"
