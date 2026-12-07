"""Traceable deterministic clinical math and guideline evaluation engine.

All calculations follow verified published equations and guidelines:
1. 2012 KDIGO Clinical Practice Guideline for Acute Kidney Injury (Kidney Int Suppl 2012;2:1-138).
2. 2021 CKD-EPI Race-Free Creatinine Equation (Inker et al., N Engl J Med 2021;385:1737-1749).
3. Tangri 4-variable & 8-variable KFRE, Non-North American calibration (Tangri et al., JAMA 2016;315(2):164-174).
4. KDIGO CRRT delivered/prescribed effluent dose benchmark (>=20-25 mL/kg/h).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

from models.schemas import PatientRecord, RRTSessionOrder
from utils.formatting import to_ist_aware

REF_PATH = Path(__file__).resolve().parent.parent / "data" / "reference" / "renal_drug_reference.json"


@dataclass
class KDIGOEvaluation:
    overall_stage: int | None  # 0, 1, 2, 3, or None if insufficient data
    scr_stage: int | None
    uo_stage: int | None
    rrt_active: bool
    latest_scr_mg_dl: float | None
    baseline_scr_mg_dl: float | None
    scr_ratio: float | None
    scr_48h_delta: float | None
    lowest_uo_window_ml_kg_h: float | None
    consecutive_low_uo_hours: int
    status_note: str
    warnings: list[str]
    guideline_ref: str = "2012 KDIGO AKI Guideline (SCr + UO worst criterion)"


def compute_ckd_epi_2021_egfr(
    scr_mg_dl: float | None,
    age_years: int | None,
    sex: str | None,
) -> tuple[float | None, str | None]:
    """Compute adult 2021 race-free CKD-EPI creatinine eGFR (mL/min/1.73 m^2)."""
    if scr_mg_dl is None or age_years is None or sex not in ("M", "F"):
        return None, "Incomplete data — SCr, age, or sex missing."
    if scr_mg_dl <= 0:
        return None, "Invalid SCr (must be > 0 mg/dL)."
    if age_years < 18:
        return None, "2021 adult CKD-EPI equation applies only to patients >= 18 years."

    if sex == "F":
        kappa, alpha, sex_factor = 0.7, -0.241, 1.012
    else:
        kappa, alpha, sex_factor = 0.9, -0.302, 1.0

    ratio = scr_mg_dl / kappa
    egfr = 142.0 * (min(ratio, 1.0) ** alpha) * (max(ratio, 1.0) ** -1.200) * (0.9938 ** age_years) * sex_factor
    return round(egfr, 1), None


def classify_ckd_g_stage(egfr: float | None) -> str:
    if egfr is None:
        return "Information unavailable"
    if egfr >= 90:
        return "G1 (>=90)"
    if egfr >= 60:
        return "G2 (60-89)"
    if egfr >= 45:
        return "G3a (45-59)"
    if egfr >= 30:
        return "G3b (30-44)"
    if egfr >= 15:
        return "G4 (15-29)"
    return "G5 (<15)"


def evaluate_kdigo_aki(patient: PatientRecord) -> KDIGOEvaluation:
    """Evaluate 2012 KDIGO AKI staging programmatically from SCr, UO, and active RRT."""
    warnings: list[str] = []
    rrt_active = any(r.status == "Active" for r in patient.rrt_orders)

    scr_points = sorted(patient.scr_series, key=lambda x: to_ist_aware(x.timestamp))
    latest_scr = scr_points[-1].value_mg_dl if scr_points else None
    baseline = patient.baseline_scr_mg_dl

    scr_stage: int | None = None
    scr_ratio: float | None = None
    delta_48h: float | None = None

    if latest_scr is None:
        warnings.append("Incomplete data — serum creatinine history unavailable.")
    else:
        # Compute maximum 48-hour acute rise ending at latest reading
        latest_ts = to_ist_aware(scr_points[-1].timestamp)
        prior_48h = [
            p.value_mg_dl
            for p in scr_points[:-1]
            if (latest_ts - to_ist_aware(p.timestamp)) <= timedelta(hours=48)
        ]
        if prior_48h:
            delta_48h = round(latest_scr - min(prior_48h), 2)

        # Compute baseline ratio within 7d context if baseline is known
        if baseline is not None and baseline > 0:
            scr_ratio = round(latest_scr / baseline, 2)
            if scr_ratio >= 3.0 or (latest_scr >= 4.0 and (latest_scr - baseline) >= 0.5):
                scr_stage = 3
            elif scr_ratio >= 2.0:
                scr_stage = 2
            elif scr_ratio >= 1.5 or (delta_48h is not None and delta_48h >= 0.3):
                scr_stage = 1
            else:
                scr_stage = 0
        else:
            warnings.append("Incomplete data — baseline SCr unavailable; 7-day ratio cannot be calculated without assuming baseline.")
            if delta_48h is not None:
                if delta_48h >= 0.3:
                    scr_stage = 1
                else:
                    scr_stage = 0

    # Urine output evaluation
    uo_stage: int | None = None
    lowest_rate: float | None = None
    consec_low_hours = 0

    if patient.admission_weight_kg is None or patient.admission_weight_kg <= 0:
        warnings.append("Incomplete data — admission weight unavailable; UO mL/kg/h cannot be computed.")
    elif not patient.uo_series:
        warnings.append("Incomplete data — hourly urine output series unavailable.")
    else:
        weight = patient.admission_weight_kg
        uo_sorted = sorted(patient.uo_series, key=lambda x: to_ist_aware(x.timestamp))
        rates = [round((u.volume_ml / u.duration_hours) / weight, 3) for u in uo_sorted]
        lowest_rate = min(rates) if rates else None

        # Trailing consecutive hours below thresholds
        consec_05 = 0
        for r in reversed(rates):
            if r < 0.5:
                consec_05 += 1
            else:
                break
        consec_03 = 0
        for r in reversed(rates):
            if r < 0.3:
                consec_03 += 1
            else:
                break
        consec_anuria = 0
        for r in reversed(rates):
            if r <= 0.05:
                consec_anuria += 1
            else:
                break
        consec_low_hours = consec_05

        if consec_03 >= 24 or consec_anuria >= 12:
            uo_stage = 3
        elif consec_05 >= 12:
            uo_stage = 2
        elif consec_05 >= 6:
            uo_stage = 1
        else:
            uo_stage = 0

    candidates = [s for s in (scr_stage, uo_stage) if s is not None]
    if rrt_active:
        candidates.append(3)

    overall_stage: int | None = max(candidates) if candidates else None

    if overall_stage is None:
        status_note = "Incomplete data — interpretation may be limited."
    elif overall_stage == 0:
        status_note = "No AKI criteria met on available SCr/UO data."
    else:
        triggers = []
        if rrt_active:
            triggers.append("Active RRT")
        if scr_stage is not None and scr_stage > 0:
            triggers.append(f"SCr Stage {scr_stage}")
        if uo_stage is not None and uo_stage > 0:
            triggers.append(f"UO Stage {uo_stage}")
        status_note = f"KDIGO Stage {overall_stage} ({', '.join(triggers)})."

    return KDIGOEvaluation(
        overall_stage=overall_stage,
        scr_stage=scr_stage,
        uo_stage=uo_stage,
        rrt_active=rrt_active,
        latest_scr_mg_dl=latest_scr,
        baseline_scr_mg_dl=baseline,
        scr_ratio=scr_ratio,
        scr_48h_delta=delta_48h,
        lowest_uo_window_ml_kg_h=lowest_rate,
        consecutive_low_uo_hours=consec_low_hours,
        status_note=status_note,
        warnings=warnings,
    )


def compute_fluid_balance_summary(patient: PatientRecord) -> dict[str, Any]:
    """Calculate cumulative intake, output, net balance (mL), and % fluid overload."""
    if not patient.fluid_entries:
        return {
            "total_intake_ml": None,
            "total_output_ml": None,
            "net_balance_ml": None,
            "fluid_overload_pct": None,
            "note": "Information unavailable — no validated fluid entries recorded.",
        }

    intake = sum(e.intake_iv_ml + e.intake_oral_feed_ml + e.intake_blood_ml for e in patient.fluid_entries)
    output = sum(e.output_urine_ml + e.output_uf_ml + e.output_drain_ml for e in patient.fluid_entries)
    net = intake - output

    fo_pct: float | None = None
    note = "Calculated across recorded flowsheet entries."
    if patient.admission_weight_kg is None or patient.admission_weight_kg <= 0:
        note = "Incomplete data — weight unavailable for % fluid overload calculation."
    else:
        fo_pct = round((net / (patient.admission_weight_kg * 1000.0)) * 100.0, 2)

    return {
        "total_intake_ml": round(intake, 1),
        "total_output_ml": round(output, 1),
        "net_balance_ml": round(net, 1),
        "fluid_overload_pct": fo_pct,
        "note": note,
    }


def compute_rrt_effluent_dose(order: RRTSessionOrder, weight_kg: float | None) -> tuple[float | None, str]:
    """Compute prescribed effluent dose in mL/kg/h for CRRT/SLED against KDIGO >=20-25 mL/kg/h reference."""
    if weight_kg is None or weight_kg <= 0:
        return None, "Incomplete data — patient weight required for mL/kg/h dose."
    total_ml_h = order.dialysate_ml_h + order.replacement_ml_h + order.net_uf_ml_h
    dose = round(total_ml_h / weight_kg, 1)
    if order.modality == "CRRT":
        if dose < 20.0:
            return dose, "Below KDIGO >=20-25 mL/kg/h target range (review prescribed dose)."
        return dose, "Within KDIGO >=20-25 mL/kg/h prescribed target reference."
    return dose, f"Calculated total effluent rate ({order.modality})."


def compute_kfre_non_north_american(
    age_years: int | None,
    sex: str | None,
    egfr: float | None,
    uacr_mg_g: float | None,
    years: int = 2,
    albumin_g_dl: float | None = None,
    phosphorus_mg_dl: float | None = None,
    bicarbonate_meq_l: float | None = None,
    calcium_mg_dl: float | None = None,
) -> dict[str, Any]:
    """Tangri 2016 JAMA KFRE (Non-North American calibration), strictly gated to CKD G3-G5."""
    if any(v is None for v in (age_years, sex, egfr, uacr_mg_g)):
        return {
            "valid": False,
            "risk_pct": None,
            "model_used": None,
            "message": "Incomplete data — age, sex, eGFR, and uACR (>0) are required for KFRE.",
        }
    if sex not in ("M", "F"):
        return {"valid": False, "risk_pct": None, "model_used": None, "message": "Invalid sex (expected 'M' or 'F')."}
    if egfr >= 60.0 or egfr <= 0:
        return {
            "valid": False,
            "risk_pct": None,
            "model_used": None,
            "message": f"Out of KFRE scope: KFRE is validated only for CKD Stages G3-G5 (eGFR < 60 mL/min/1.73m²; current eGFR = {egfr}).",
        }
    if uacr_mg_g <= 0:
        return {"valid": False, "risk_pct": None, "model_used": None, "message": "Invalid uACR (must be > 0 mg/g)."}
    if years not in (2, 5):
        return {"valid": False, "risk_pct": None, "model_used": None, "message": "Horizon must be 2 or 5 years."}

    sex_male = 1.0 if sex == "M" else 0.0
    log_uacr = math.log(uacr_mg_g)

    has_8var = all(v is not None for v in (albumin_g_dl, phosphorus_mg_dl, bicarbonate_meq_l, calcium_mg_dl))
    if has_8var:
        # Tangri JAMA 2016 Non-North American 8-variable model
        s0 = 0.9827 if years == 2 else 0.9245
        xb = (
            -0.1992 * (age_years / 10.0 - 7.036)
            + 0.1602 * (sex_male - 0.5642)
            - 0.4919 * (egfr / 5.0 - 7.222)
            + 0.3364 * (log_uacr - 5.137)
            - 0.3441 * (albumin_g_dl - 3.997)
            + 0.2604 * (phosphorus_mg_dl - 3.916)
            - 0.07354 * (bicarbonate_meq_l - 25.57)
            - 0.2228 * (calcium_mg_dl - 9.355)
        )
        model_label = "8-variable KFRE (Non-North American, JAMA 2016)"
    else:
        # Tangri JAMA 2016 Non-North American 4-variable model
        s0 = 0.9832 if years == 2 else 0.9365
        xb = (
            -0.2201 * (age_years / 10.0 - 7.036)
            + 0.2467 * (sex_male - 0.5642)
            - 0.5567 * (egfr / 5.0 - 7.222)
            + 0.4510 * (log_uacr - 5.137)
        )
        model_label = "4-variable KFRE (Non-North American, JAMA 2016)"

    risk = 1.0 - (s0 ** math.exp(xb))
    return {
        "valid": True,
        "risk_pct": round(risk * 100.0, 1),
        "model_used": model_label,
        "message": "Caution: Direct peer-reviewed calibration coefficients specifically for Indian national cohorts remain sparse; interpret with clinical judgment.",
    }


def load_renal_drug_reference() -> dict[str, Any]:
    if not REF_PATH.exists():
        return {"renal_risk_medications": [], "thota_forms": [], "metadata": {"sources": []}}
    return json.loads(REF_PATH.read_text(encoding="utf-8"))


def match_renal_risk_drugs(drug_texts: list[str]) -> list[dict[str, str]]:
    """Match free-text drug names against verified renal-monitoring reference lexicon."""
    ref = load_renal_drug_reference().get("renal_risk_medications", [])
    matches: list[dict[str, str]] = []
    seen = set()
    for raw in drug_texts:
        low = raw.lower()
        for entry in ref:
            if any(alias in low for alias in entry.get("aliases", [])):
                gname = entry["generic_name"]
                if gname not in seen:
                    seen.add(gname)
                    matches.append(
                        {
                            "matched_input": raw,
                            "generic_name": gname,
                            "category": entry["category"],
                            "risk_note": entry["risk_note"],
                            "trigger_condition": entry["trigger_condition"],
                        }
                    )
    return matches
