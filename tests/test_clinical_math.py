"""Independent mathematical verification tests for KDIGO, CKD-EPI 2021, KFRE, Fluid Balance & RRT."""

import math
from datetime import datetime, timezone

from models.schemas import PatientRecord, RRTSessionOrder, SerumCreatininePoint
from services.analytics_service import compute_dashboard_kpis, compute_nabh_quality_summary
from services.clinical_service import (
    compute_ckd_epi_2021_egfr,
    compute_fluid_balance_summary,
    compute_kfre_non_north_american,
    compute_rrt_effluent_dose,
    evaluate_kdigo_aki,
    match_renal_risk_drugs,
)
from services.patient_service import get_patient, list_patients


def test_ckd_epi_2021_equation_exact():
    # Male, age 58, SCr 2.3: 142 * (2.3/0.9)^(-1.200) * 0.9938^58
    expected_m = round(142.0 * ((2.3 / 0.9) ** -1.200) * (0.9938 ** 58), 1)
    gfr_m, err_m = compute_ckd_epi_2021_egfr(2.3, 58, "M")
    assert err_m is None
    assert gfr_m == expected_m

    # Female, age 52, SCr 0.65 (below kappa 0.7): 142 * (0.65/0.7)^(-0.241) * 0.9938^52 * 1.012
    expected_f = round(142.0 * ((0.65 / 0.7) ** -0.241) * (0.9938 ** 52) * 1.012, 1)
    gfr_f, err_f = compute_ckd_epi_2021_egfr(0.65, 52, "F")
    assert err_f is None
    assert gfr_f == expected_f


def test_ckd_epi_missing_and_pediatric_gates():
    assert compute_ckd_epi_2021_egfr(None, 50, "M")[0] is None
    assert compute_ckd_epi_2021_egfr(1.0, 16, "M")[0] is None
    assert compute_ckd_epi_2021_egfr(0.0, 40, "F")[0] is None


def test_kdigo_staging_across_demo_patients():
    p_crrt = get_patient("MIMIC-10004235")
    ev1 = evaluate_kdigo_aki(p_crrt)
    assert ev1.overall_stage == 3  # Active CVVHDF CRRT overrides to Stage 3
    assert ev1.rrt_active is True

    p_uo = get_patient("MIMIC-10007818")
    ev2 = evaluate_kdigo_aki(p_uo)
    assert ev2.overall_stage == 3
    assert ev2.uo_stage == 3

    p_s2 = get_patient("MIMIC-10025612")
    ev_s2 = evaluate_kdigo_aki(p_s2)
    assert ev_s2.overall_stage == 2
    assert ev_s2.scr_stage == 2  # 1.8 / 0.9 = 2.0

    # Critical anti-hallucination test: missing baseline & weight must NOT assume 1.0 or 70 kg!
    p_miss = get_patient("MIMIC-10006053")
    assert p_miss.baseline_scr_mg_dl is None
    assert p_miss.admission_weight_kg is None
    ev3 = evaluate_kdigo_aki(p_miss)
    assert ev3.overall_stage == 1  # 48h acute rise +1.0 mg/dL >= 0.3
    assert ev3.scr_ratio is None
    assert any("baseline scr unavailable" in w.lower() for w in ev3.warnings)
    assert any("weight unavailable" in w.lower() for w in ev3.warnings)

    p_s0 = get_patient("MIMIC-10027602")
    ev4 = evaluate_kdigo_aki(p_s0)
    assert ev4.overall_stage == 0

    # UCI CKD record omits sex -> never fabricated, eGFR must return None
    p_uci = get_patient("UCI-CKD-004")
    assert p_uci.sex == "Unknown"
    assert compute_ckd_epi_2021_egfr(p_uci.scr_series[-1].value_mg_dl, p_uci.age_years, p_uci.sex)[0] is None


def test_kfre_non_north_american_exact_and_gating():
    # 4-variable check: age 61, Male, eGFR 36, uACR 420
    res_4 = compute_kfre_non_north_american(61, "M", 36.0, 420.0, years=2)
    assert res_4["valid"] is True
    xb4 = (
        -0.2201 * (61 / 10.0 - 7.036)
        + 0.2467 * (1.0 - 0.5642)
        - 0.5567 * (36.0 / 5.0 - 7.222)
        + 0.4510 * (math.log(420.0) - 5.137)
    )
    expected_4 = round((1.0 - (0.9832 ** math.exp(xb4))) * 100.0, 1)
    assert res_4["risk_pct"] == expected_4

    # 8-variable check on 5-year horizon
    res_8 = compute_kfre_non_north_american(
        61, "M", 36.0, 420.0, years=5, albumin_g_dl=3.5, phosphorus_mg_dl=4.8, bicarbonate_meq_l=20.5, calcium_mg_dl=8.9
    )
    assert res_8["valid"] is True
    assert "8-variable" in res_8["model_used"]

    # Out of G3-G5 scope gate (eGFR >= 60)
    gated = compute_kfre_non_north_american(52, "F", 78.0, 120.0, years=2)
    assert gated["valid"] is False
    assert gated["risk_pct"] is None
    assert "Out of KFRE scope" in gated["message"]


def test_rrt_effluent_dose_and_fluid_balance():
    order = RRTSessionOrder(
        rrt_id="RRT-TEST",
        modality="CRRT",
        indication_note="Acidosis",
        access_site="IJV",
        catheter_age_days=2,
        dialysate_ml_h=1000.0,
        replacement_ml_h=800.0,
        net_uf_ml_h=100.0,
        anticoagulation="Regional Citrate (RCA)",
        ordered_at=datetime.now(timezone.utc),
    )
    dose, msg = compute_rrt_effluent_dose(order, 76.0)
    assert dose == round(1900.0 / 76.0, 1)
    assert "Within KDIGO" in msg

    low_dose, low_msg = compute_rrt_effluent_dose(order, 120.0)
    assert low_dose < 20.0
    assert "Below KDIGO" in low_msg

    # Missing weight guard
    p_no_wt = PatientRecord(
        uhid="NO-WT",
        display_name="Test",
        age_years=45,
        sex="M",
        admission_weight_kg=None,
        unit="Medical ICU",
        bed_number="B1",
        primary_etiology="Sepsis",
        admitted_at=datetime.now(timezone.utc),
        scr_series=[SerumCreatininePoint(timestamp=datetime.now(timezone.utc), value_mg_dl=1.2)],
    )
    fb = compute_fluid_balance_summary(p_no_wt)
    assert fb["net_balance_ml"] is None
    assert fb["fluid_overload_pct"] is None


def test_drug_lexicon_and_dashboard_kpis():
    hits = match_renal_risk_drugs(["Inj. Vancomycin 1g IV BD", "Tab Diclofenac 50mg"])
    names = {h["generic_name"] for h in hits}
    assert "Vancomycin" in names
    assert any("NSAID" in n for n in names)

    patients = list_patients()
    kpis = compute_dashboard_kpis(patients)
    nabh = compute_nabh_quality_summary(patients)
    assert kpis["total_patients"] == len(patients)
    assert kpis["aki_stage_2_or_3"] >= 2
    assert nabh["flagged_nephrotoxic_meds"] > 0
