"""Load and evaluate real-world open clinical datasets (UCI CKD India cohort & PhysioNet MIMIC-IV Demo v2.2)."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from models.schemas import (
    ElectrolyteReading,
    PatientRecord,
    SerumCreatininePoint,
    UrineOutputPoint,
)
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki
from utils.configuration import PROJECT_ROOT

BENCH_DIR = PROJECT_ROOT / "data" / "public_benchmarks"

# Verified Blood Lab ItemIDs in MIMIC-IV Demo v2.2 mimic_d_labitems.csv.gz
_MIMIC_SCR_ITEMS = {50912, 52024, 52546}
_MIMIC_K_ITEMS = {50971, 52610}
_MIMIC_HCO3_ITEMS = {50882}
# Verified Urine Output ItemIDs in MIMIC-IV Demo v2.2 mimic_d_items.csv.gz
_MIMIC_UO_ITEMS = {226559, 226560, 226631, 226563, 226564, 226565, 226627, 226584}


def load_uci_ckd_dataframe() -> pd.DataFrame:
    """Parse real UCI Chronic Kidney Disease ARFF preserving '?' strictly as None/NaN."""
    matches = list(BENCH_DIR.rglob("chronic_kidney_disease.arff"))
    if not matches:
        raise FileNotFoundError("UCI CKD dataset not downloaded in data/public_benchmarks/.")
    raw_lines = matches[0].read_text(encoding="utf-8", errors="replace").splitlines()

    cols: list[str] = []
    rows: list[list[Any]] = []
    in_data = False
    for line in raw_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("%"):
            continue
        low = stripped.lower()
        if not in_data:
            if low.startswith("@attribute"):
                parts = stripped.split()
                if len(parts) >= 2:
                    cols.append(parts[1].strip("'\""))
            elif low.startswith("@data"):
                in_data = True
            continue
        vals = [v.strip() for v in stripped.rstrip(",").split(",")]
        # Trim stray empty split artifacts at line end while keeping expected attribute count
        if len(vals) > len(cols):
            vals = vals[: len(cols)]
        if len(vals) == len(cols):
            cleaned = [None if v in ("", "?") else v for v in vals]
            rows.append(cleaned)

    df = pd.DataFrame(rows, columns=cols)
    for num_col in ("age", "bp", "sg", "al", "su", "bgr", "bu", "sc", "sod", "pot", "hemo", "pcv", "wbcc", "rbcc"):
        if num_col in df.columns:
            df[num_col] = pd.to_numeric(df[num_col], errors="coerce")
    return df


def summarize_uci_ckd_benchmark() -> dict[str, Any]:
    """Evaluate missingness & CKD-EPI 2021 eGFR bounds across all 400 real UCI CKD patients."""
    df = load_uci_ckd_dataframe()
    missing_scr = int(df["sc"].isna().sum())
    missing_age = int(df["age"].isna().sum())
    pediatric_count = int((df["age"] < 18).sum())

    egfr_f_vals: list[float] = []
    egfr_m_vals: list[float] = []
    skipped_uncomputable = 0

    for _, r in df.iterrows():
        age_v = None if pd.isna(r["age"]) else int(r["age"])
        sc_v = None if pd.isna(r["sc"]) else float(r["sc"])
        if age_v is None or sc_v is None or age_v < 18 or sc_v <= 0:
            skipped_uncomputable += 1
            continue
        gf, _ = compute_ckd_epi_2021_egfr(sc_v, age_v, "F")
        gm, _ = compute_ckd_epi_2021_egfr(sc_v, age_v, "M")
        if gf is not None and gm is not None:
            egfr_f_vals.append(gf)
            egfr_m_vals.append(gm)

    class_counts = df["class"].value_counts(dropna=False).to_dict() if "class" in df.columns else {}
    return {
        "dataset": "UCI Chronic Kidney Disease (India Cohort, CC BY 4.0)",
        "total_records": len(df),
        "class_counts": {str(k): int(v) for k, v in class_counts.items()},
        "missing_scr_count": missing_scr,
        "missing_age_count": missing_age,
        "pediatric_under_18": pediatric_count,
        "adult_computable_count": len(egfr_m_vals),
        "skipped_missing_or_pediatric": skipped_uncomputable,
        "median_egfr_if_male": round(float(pd.Series(egfr_m_vals).median()), 1) if egfr_m_vals else None,
        "median_egfr_if_female": round(float(pd.Series(egfr_f_vals).median()), 1) if egfr_f_vals else None,
        "limitation_note": "Dataset omits patient sex and quantitative uACR (mg/g); eGFR computed as explicit Male/Female sensitivity bounds and missing values remain NaN.",
        "dataframe": df,
    }


def _map_mimic_careunit(unit_raw: str) -> str:
    low = (unit_raw or "").lower()
    if "surgical" in low or "sicu" in low or "trauma" in low or "cardiac" in low or "cvicu" in low:
        return "Surgical ICU"
    return "Medical ICU"


def load_mimic_demo_icu_stays(max_stays: int = 140) -> list[PatientRecord]:
    """Convert real de-identified PhysioNet MIMIC-IV Demo v2.2 ICU stays into validated PatientRecords."""
    m_dir = BENCH_DIR / "mimic_iv_demo"
    req = [
        m_dir / "mimic_patients.csv.gz",
        m_dir / "mimic_icustays.csv.gz",
        m_dir / "mimic_labevents.csv.gz",
        m_dir / "mimic_outputevents.csv.gz",
        m_dir / "mimic_omr.csv.gz",
    ]
    if not all(p.exists() for p in req):
        raise FileNotFoundError("MIMIC-IV Demo v2.2 files not found in data/public_benchmarks/mimic_iv_demo/.")

    pts_df = pd.read_csv(req[0])
    stays_df = pd.read_csv(req[1]).head(max_stays)
    labs_df = pd.read_csv(req[2])
    outs_df = pd.read_csv(req[3])
    omr_df = pd.read_csv(req[4])

    pt_lookup = pts_df.set_index("subject_id").to_dict("index")

    # Convert OMR Weight (Lbs) -> kg median per subject
    weights_kg: dict[int, float] = {}
    wt_rows = omr_df[omr_df["result_name"] == "Weight (Lbs)"].copy()
    wt_rows["lbs"] = pd.to_numeric(wt_rows["result_value"], errors="coerce")
    for sid, grp in wt_rows.dropna(subset=["lbs"]).groupby("subject_id"):
        med_lbs = float(grp["lbs"].median())
        if 20.0 <= med_lbs <= 600.0:
            weights_kg[int(sid)] = round(med_lbs * 0.453592, 1)

    labs_df["charttime_dt"] = pd.to_datetime(labs_df["charttime"], errors="coerce")
    scr_labs = labs_df[labs_df["itemid"].isin(_MIMIC_SCR_ITEMS) & labs_df["valuenum"].notna()]
    scr_by_hadm = {int(h): g.sort_values("charttime_dt") for h, g in scr_labs.groupby("hadm_id") if pd.notna(h)}

    k_labs = labs_df[labs_df["itemid"].isin(_MIMIC_K_ITEMS) & labs_df["valuenum"].notna()]
    k_by_hadm = {int(h): g.sort_values("charttime_dt") for h, g in k_labs.groupby("hadm_id") if pd.notna(h)}

    outs_df["charttime_dt"] = pd.to_datetime(outs_df["charttime"], errors="coerce")
    uo_rows = outs_df[outs_df["itemid"].isin(_MIMIC_UO_ITEMS) & outs_df["value"].notna()]
    uo_by_stay = {int(s): g.sort_values("charttime_dt") for s, g in uo_rows.groupby("stay_id") if pd.notna(s)}

    records: list[PatientRecord] = []
    for _, row in stays_df.iterrows():
        sid = int(row["subject_id"])
        hid = int(row["hadm_id"])
        stay_id = int(row["stay_id"])
        p_info = pt_lookup.get(sid, {})
        sex = "F" if str(p_info.get("gender", "")).upper() == "F" else "M"
        age = int(p_info.get("anchor_age", 50))
        admit_dt = pd.to_datetime(row["intime"]).to_pydatetime().replace(tzinfo=timezone.utc)
        out_dt = pd.to_datetime(row["outtime"]).to_pydatetime().replace(tzinfo=timezone.utc)

        scr_series: list[SerumCreatininePoint] = []
        if hid in scr_by_hadm:
            # Restrict to measurements from 24h pre-ICU through ICU discharge
            sub = scr_by_hadm[hid]
            win = sub[(sub["charttime_dt"] >= pd.Timestamp(admit_dt.replace(tzinfo=None)) - timedelta(hours=24)) & (sub["charttime_dt"] <= pd.Timestamp(out_dt.replace(tzinfo=None)))]
            if win.empty:
                win = sub
            for _, lr in win.tail(40).iterrows():
                val = float(lr["valuenum"])
                if 0.05 <= val <= 30.0 and pd.notna(lr["charttime_dt"]):
                    scr_series.append(
                        SerumCreatininePoint(
                            timestamp=lr["charttime_dt"].to_pydatetime().replace(tzinfo=timezone.utc),
                            value_mg_dl=round(val, 2),
                            source="MIMIC-IV Demo v2.2 (LabEvent 50912)",
                        )
                    )

        electrolytes: list[ElectrolyteReading] = []
        if hid in k_by_hadm:
            for _, kr in k_by_hadm[hid].tail(15).iterrows():
                kv = float(kr["valuenum"])
                if 1.0 <= kv <= 12.0 and pd.notna(kr["charttime_dt"]):
                    electrolytes.append(
                        ElectrolyteReading(
                            timestamp=kr["charttime_dt"].to_pydatetime().replace(tzinfo=timezone.utc),
                            potassium_meq_l=round(kv, 2),
                        )
                    )

        uo_series: list[UrineOutputPoint] = []
        if stay_id in uo_by_stay:
            # Resample output events into clean hourly buckets when multiple points exist
            u_df = uo_by_stay[stay_id].dropna(subset=["charttime_dt"]).copy()
            u_df = u_df[(u_df["value"] >= 0) & (u_df["value"] <= 5000)]
            if not u_df.empty:
                u_df["hour_bucket"] = u_df["charttime_dt"].dt.floor("h")
                hourly = u_df.groupby("hour_bucket")["value"].sum()
                for hb, vol in hourly.tail(48).items():
                    if 0.0 <= float(vol) <= 5000.0:
                        uo_series.append(
                            UrineOutputPoint(
                                timestamp=hb.to_pydatetime().replace(tzinfo=timezone.utc),
                                volume_ml=round(float(vol), 1),
                                duration_hours=1.0,
                                source="MIMIC-IV Demo v2.2 (OutputEvents)",
                            )
                        )

        records.append(
            PatientRecord(
                uhid=f"MIMIC-{sid}-{stay_id}",
                abha_id=None,
                display_name=f"MIMIC Subject {sid}",
                age_years=age,
                sex=sex,  # type: ignore[arg-type]
                admission_weight_kg=weights_kg.get(sid),
                unit=_map_mimic_careunit(str(row["first_careunit"])),  # type: ignore[arg-type]
                bed_number=f"STAY-{str(stay_id)[-4:]}",
                primary_etiology=f"Real Public ICU Cohort ({row['first_careunit']})",
                admitted_at=admit_dt,
                baseline_scr_mg_dl=None,  # Not assumed; evaluated strictly via inpatient deltas/UO
                scr_series=scr_series,
                uo_series=uo_series,
                electrolytes=electrolytes,
                data_provenance="OPEN PUBLIC BENCHMARK — PhysioNet MIMIC-IV Demo v2.2 (De-Identified Real ICU)",
            )
        )
    return records


def evaluate_mimic_demo_benchmark() -> dict[str, Any]:
    """Run KDIGO AKI and 2021 CKD-EPI evaluators across all 140 real MIMIC-IV Demo ICU stays."""
    records = load_mimic_demo_icu_stays()
    stage_counts: Counter[str] = Counter()
    stays_with_scr = 0
    stays_with_uo = 0
    stays_with_weight = 0
    summary_rows: list[dict[str, Any]] = []

    for rec in records:
        if rec.scr_series:
            stays_with_scr += 1
        if rec.uo_series:
            stays_with_uo += 1
        if rec.admission_weight_kg is not None:
            stays_with_weight += 1
        ev = evaluate_kdigo_aki(rec)
        gfr, _ = compute_ckd_epi_2021_egfr(ev.latest_scr_mg_dl, rec.age_years, rec.sex)
        stage_lbl = f"Stage {ev.overall_stage}" if ev.overall_stage is not None else "Incomplete"
        stage_counts[stage_lbl] += 1
        summary_rows.append(
            {
                "MIMIC Stay ID": rec.uhid,
                "Unit": rec.unit,
                "Age/Sex": f"{rec.age_years}{rec.sex}",
                "Weight (kg)": rec.admission_weight_kg,
                "SCr Points": len(rec.scr_series),
                "Latest SCr": ev.latest_scr_mg_dl,
                "48h ΔSCr": ev.scr_48h_delta,
                "eGFR (2021)": gfr,
                "UO Stage": ev.uo_stage,
                "KDIGO Result": stage_lbl,
            }
        )

    return {
        "dataset": "PhysioNet MIMIC-IV Clinical Database Demo v2.2 (PDDL Open Access)",
        "total_stays": len(records),
        "unique_subjects": len({r.display_name for r in records}),
        "stays_with_scr": stays_with_scr,
        "stays_with_uo": stays_with_uo,
        "stays_with_weight": stays_with_weight,
        "stage_counts": dict(stage_counts),
        "records": records,
        "summary_df": pd.DataFrame(summary_rows),
    }
