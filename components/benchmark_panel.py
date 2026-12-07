"""Reusable Streamlit panel for inspecting open real-world UCI CKD & MIMIC-IV Demo v2.2 evaluations."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from components.charts import build_scr_egfr_trend_chart, build_uo_kdigo_chart
from components.ui_helpers import kdigo_pill_html, render_clinical_table, render_metric_card
from services.clinical_service import evaluate_kdigo_aki
from services.public_benchmark_service import evaluate_mimic_demo_benchmark, summarize_uci_ckd_benchmark
from utils.formatting import fmt_value


@st.cache_data(show_spinner="Evaluating real-world public cohorts...")
def _cached_benchmarks():
    return evaluate_mimic_demo_benchmark(), summarize_uci_ckd_benchmark()


def render_public_benchmark_explorer() -> None:
    """Render live evaluations on downloaded open-access UCI CKD (India) and PhysioNet MIMIC-IV Demo v2.2 cohorts."""
    st.markdown(
        "<div style='margin-bottom:0.65rem;'>"
        "<span class='rc-chip rc-chip-demo'>OPEN BENCHMARKS · DE-IDENTIFIED REAL DATA</span> "
        "<span class='rc-chip'>PhysioNet MIMIC-IV Demo v2.2 (140 ICU Stays)</span> "
        "<span class='rc-chip'>UCI CKD India Cohort (400 Patients)</span>"
        "</div>",
        unsafe_allow_html=True,
    )

    try:
        mimic_res, uci_res = _cached_benchmarks()
    except Exception as exc:
        st.error(f"Benchmark datasets unavailable: {exc}")
        return

    b_mimic, b_uci = st.tabs(["PhysioNet MIMIC-IV Demo (140 ICU Stays)", "UCI CKD India Cohort (400 Patients)"])

    with b_mimic:
        m1, m2, m3, m4 = st.columns(4)
        with m1:
            render_metric_card("Real ICU Stays", f"{mimic_res['total_stays']} ({mimic_res['unique_subjects']} pts)", "MIMIC-IV Demo v2.2", "#1B4965")
        with m2:
            s_cnt = mimic_res["stage_counts"]
            render_metric_card("AKI Detected (SCr/UO)", str(s_cnt.get("Stage 1", 0) + s_cnt.get("Stage 2", 0) + s_cnt.get("Stage 3", 0)), f"S1:{s_cnt.get('Stage 1',0)} · S2:{s_cnt.get('Stage 2',0)} · S3:{s_cnt.get('Stage 3',0)}", "#B91C1C")
        with m3:
            render_metric_card("Weight Recorded (OMR)", f"{mimic_res['stays_with_weight']} / {mimic_res['total_stays']}", "Unimputed when absent", "#B45309")
        with m4:
            render_metric_card("SCr / UO Coverage", f"{mimic_res['stays_with_scr']} / {mimic_res['stays_with_uo']}", "Verified lab & output events", "#166534")

        render_clinical_table(mimic_res["summary_df"].head(40).to_dict("records"))

        recs = mimic_res["records"]
        sel_id = st.selectbox("Inspect Real MIMIC-IV Demo ICU Stay", options=[r.uhid for r in recs], key="bench_mimic_select")
        sel_rec = next((r for r in recs if r.uhid == sel_id), None)
        if sel_rec is not None:
            ev = evaluate_kdigo_aki(sel_rec)
            st.markdown(f"**{sel_rec.uhid}** ({sel_rec.age_years}{sel_rec.sex}, wt={fmt_value(sel_rec.admission_weight_kg,1,'kg')}) &nbsp; {kdigo_pill_html(ev.overall_stage)} · {ev.status_note}", unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            with c1:
                fig_s = build_scr_egfr_trend_chart(sel_rec)
                if fig_s is not None:
                    st.plotly_chart(fig_s, key=f"bench_scr_{sel_rec.uhid}", width="stretch")
                else:
                    st.info("No SCr points in stay window.")
            with c2:
                fig_u = build_uo_kdigo_chart(sel_rec)
                if fig_u is not None:
                    st.plotly_chart(fig_u, key=f"bench_uo_{sel_rec.uhid}", width="stretch")
                else:
                    st.info("No UO points in stay window.")

    with b_uci:
        u1, u2, u3, u4 = st.columns(4)
        with u1:
            render_metric_card("Real CKD Records", str(uci_res["total_records"]), f"CKD:{uci_res['class_counts'].get('ckd',0)} · Non-CKD:{uci_res['class_counts'].get('notckd',0)}", "#1B4965")
        with u2:
            render_metric_card("Missing SCr (?)", str(uci_res["missing_scr_count"]), "Never imputed as 0", "#B45309")
        with u3:
            render_metric_card("Pediatric (<18y)", str(uci_res["pediatric_under_18"]), "Adult CKD-EPI gated out", "#33658A")
        with u4:
            render_metric_card("Median eGFR Range", f"{uci_res['median_egfr_if_female']}–{uci_res['median_egfr_if_male']}", "Female–Male bounds (mL/min)", "#166534")

        st.caption(uci_res["limitation_note"])
        render_clinical_table(uci_res["dataframe"].head(40).to_dict("records"))
