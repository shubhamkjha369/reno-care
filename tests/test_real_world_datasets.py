"""Validation tests against real open-access clinical datasets (UCI CKD India + PhysioNet MIMIC-IV Demo v2.2)."""

from services.clinical_service import evaluate_kdigo_aki
from services.public_benchmark_service import (
    evaluate_mimic_demo_benchmark,
    load_uci_ckd_dataframe,
    summarize_uci_ckd_benchmark,
)


def test_uci_ckd_real_cohort_400_patients():
    df = load_uci_ckd_dataframe()
    assert len(df) == 400
    # Missing '?' entries must remain NaN, never coerced silently to 0
    assert df["sc"].isna().sum() > 0

    summary = summarize_uci_ckd_benchmark()
    assert summary["total_records"] == 400
    assert summary["class_counts"].get("ckd") == 250
    # Original UCI ARFF has 149 'notckd' + 1 dirty 'no' label row (400 total)
    assert summary["class_counts"].get("notckd") == 149
    assert sum(summary["class_counts"].values()) == 400
    assert summary["pediatric_under_18"] > 0
    assert summary["median_egfr_if_male"] is not None
    assert summary["median_egfr_if_female"] is not None


def test_mimic_iv_demo_real_icu_stays():
    bench = evaluate_mimic_demo_benchmark()
    assert bench["total_stays"] == 140
    assert bench["unique_subjects"] == 100
    assert bench["stays_with_scr"] > 100
    assert bench["stays_with_uo"] > 100
    assert bench["stays_with_weight"] > 50

    for rec in bench["records"]:
        assert rec.baseline_scr_mg_dl is None
        ev = evaluate_kdigo_aki(rec)
        assert ev.overall_stage in (None, 0, 1, 2, 3)
