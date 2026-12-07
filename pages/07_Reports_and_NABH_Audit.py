"""NABH 6th Ed (MOM / CQI) Audit Trail & Validated CSV Export (Quality Lead Only)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

st.set_page_config(page_title="NABH Audit — RenalCare OS", page_icon="📋", layout="wide")

from components.benchmark_panel import render_public_benchmark_explorer
from components.sidebar import render_shared_sidebar
from components.ui_helpers import render_clinical_table, render_metric_card, render_page_header, require_auth_and_page, t_label
from services.analytics_service import compute_nabh_quality_summary, redact_pii_text
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki
from services.patient_service import list_audit_events, list_immutable_ledger, list_patients
from services.validation_service import validate_uploaded_lab_dataframe
from utils.formatting import fmt_pct, mask_uhid_for_log


def main() -> None:
    user = require_auth_and_page("nabh_audit")
    render_shared_sidebar("nabh_audit")
    render_page_header(
        t_label("Clinical Quality Audit & GDPR Cohort Export", "Audit Qualità Clinica ed Esportazione GDPR"),
        f"Pseudonymized Governance ({user.clearance_level}) · Research & Accreditation Compliance",
        data_badge="GDPR PSEUDONYMIZED",
    )

    patients = list_patients()
    nabh = compute_nabh_quality_summary(patients)
    audits = list_audit_events(limit=300)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        render_metric_card("Med Stewardship Rate", fmt_pct(nabh["mom_check_compliance_pct"]), f"{nabh['checked_nephrotoxic_meds']} / {nabh['flagged_nephrotoxic_meds']} verified", "#1B4965")
    with c2:
        render_metric_card("RRT Safety Verified", fmt_pct(nabh["rrt_anticoag_checked_pct"]), f"{nabh['total_rrt_orders']} orders", "#166534")
    with c3:
        render_metric_card("Audit Events", str(nabh["total_audit_events"]), "Append-only immutable trail", "#33658A")
    with c4:
        missing_baseline = sum(1 for p in patients if p.baseline_scr_mg_dl is None)
        render_metric_card("Missing Baselines", str(missing_baseline), "Unimputed (strict scientific mode)", "#B45309")

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

    tab_audit, tab_ledger, tab_csv, tab_export, tab_bench = st.tabs(
        ["Audit Log", "Immutable Ledger", "Batch CSV Check", "De-Identified Export", "Public Benchmarks (MIMIC / UCI)"]
    )

    with tab_audit:
        f1, f2, f3 = st.columns([1.0, 1.4, 1.0])
        chapters = ["All Chapters"] + sorted({a.nabh_chapter for a in audits})
        sel_chap = f1.selectbox("Chapter", chapters, label_visibility="collapsed")
        role_filter = f2.text_input("Filter", placeholder="Search role, action, or summary...", label_visibility="collapsed")

        filtered_audits = []
        for a in audits:
            if sel_chap != "All Chapters" and a.nabh_chapter != sel_chap:
                continue
            if role_filter.strip() and role_filter.strip().lower() not in f"{a.actor_role} {a.action_type} {a.summary}".lower():
                continue
            filtered_audits.append(
                {
                    "ID": a.event_id,
                    "Time (IST)": a.timestamp_ist,
                    "Role": a.actor_role,
                    "Action": a.action_type,
                    "UHID": a.uhid_masked,
                    "Chapter": a.nabh_chapter,
                    "Summary": redact_pii_text(a.summary),
                }
            )
        if filtered_audits:
            df_aud = pd.DataFrame(filtered_audits)
            f3.download_button("Export CSV", data=df_aud.to_csv(index=False).encode("utf-8"), file_name="nabh_audit_masked.csv", mime="text/csv", width="stretch")
            render_clinical_table(filtered_audits)
        else:
            st.info("No matching audit events.")

    with tab_ledger:
        ledger = list_immutable_ledger(limit=100)
        if not ledger:
            st.info("No manual admissions or bedside reads logged in SQL ledger yet.")
        else:
            l_rows = [
                {
                    "Ledger ID": item["ledger_id"],
                    "Timestamp (UTC)": item["recorded_utc"],
                    "Masked UHID": mask_uhid_for_log(item["uhid"]),
                    "Record Type": item["record_type"],
                    "Actor Role": item["actor_role"],
                }
                for item in ledger
            ]
            render_clinical_table(l_rows)

    with tab_csv:
        template_df = pd.DataFrame(
            [
                {"uhid": "MIMIC-10025612", "timestamp": "2026-12-06 14:00:00", "parameter": "scr", "value": 2.15, "unit": "mg/dL"},
                {"uhid": "MIMIC-10006053", "timestamp": "2026-12-06 14:05:00", "parameter": "k", "value": 4.9, "unit": "mEq/L"},
                {"uhid": "MIMIC-10027602", "timestamp": "2026-12-06 14:10:00", "parameter": "scr", "value": -0.5, "unit": "mg/dL"},
            ]
        )
        t1, t2 = st.columns([2.2, 1.0])
        t1.caption("Required columns: `uhid, timestamp, parameter, value, unit`")
        t2.download_button("Download Template CSV", data=template_df.to_csv(index=False).encode("utf-8"), file_name="sample_lab_batch.csv", mime="text/csv", width="stretch")

        up_csv = st.file_uploader("Upload Lab Batch CSV", type=["csv"])
        if up_csv is not None:
            try:
                report = validate_uploaded_lab_dataframe(pd.read_csv(up_csv))
                st.markdown(f"**Evaluated:** {report['row_count']} · **Valid:** {report['valid_rows']} · **Duplicates:** {report['duplicate_count']}")
                for err in report["errors"]:
                    st.error(err)
                for warn in report["warnings"]:
                    st.warning(warn)
                if not report["validated_df"].empty:
                    st.dataframe(report["validated_df"], width="stretch", hide_index=True)
            except Exception as exc:
                st.error(str(exc))

    with tab_export:
        export_rows = []
        for p in patients:
            ev = evaluate_kdigo_aki(p)
            gfr, _ = compute_ckd_epi_2021_egfr(ev.latest_scr_mg_dl, p.age_years, p.sex)
            export_rows.append(
                {
                    "uhid_masked": mask_uhid_for_log(p.uhid),
                    "unit": p.unit,
                    "age_years": p.age_years,
                    "sex": p.sex,
                    "baseline_scr": p.baseline_scr_mg_dl,
                    "latest_scr": ev.latest_scr_mg_dl,
                    "egfr_2021": gfr,
                    "kdigo_stage": ev.overall_stage,
                    "active_rrt": ev.rrt_active,
                }
            )
        exp_df = pd.DataFrame(export_rows)
        st.download_button("Download De-Identified Cohort CSV", data=exp_df.to_csv(index=False).encode("utf-8"), file_name="renalcare_deidentified_cohort.csv", mime="text/csv", width="stretch")
        render_clinical_table(export_rows)

    with tab_bench:
        render_public_benchmark_explorer()


if __name__ == "__main__":
    main()
