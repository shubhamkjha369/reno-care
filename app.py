"""RenalCare OS — RBAC-Gated Command Overview with Immutable Admission & Read Logging."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

st.set_page_config(
    page_title="RenalCare OS",
    page_icon="🩺",
    layout="wide",
    initial_sidebar_state="expanded",
)

from components.charts import build_unit_stage_distribution_chart
from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_current_user,
    get_department_patients,
    kdigo_pill_html,
    render_clinical_table,
    render_metric_card,
    render_page_header,
    render_research_team_section,
    require_auth_and_page,
    set_selected_uhid,
    t_label,
)
from models.schemas import PatientRecord
from services.analytics_service import compute_dashboard_kpis, compute_nabh_quality_summary
from services.auth_service import ClinicalUserAccount, has_action_permission, has_page_access
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki
from services.patient_service import (
    add_fluid_and_uo,
    add_scr_measurement,
    admit_new_patient,
    create_consult,
    list_consults,
)
from services.validation_service import validate_creatinine_input, validate_fluid_entry, validate_urine_output_input
from utils.configuration import validate_text_input
from utils.formatting import fmt_pct, fmt_value

IST = timezone(timedelta(hours=5, minutes=30))


@st.dialog("Admit New Patient (Immutable SQL Ledger)")
def _admit_patient_modal(user: ClinicalUserAccount) -> None:
    c1, c2 = st.columns(2)
    uhid = c1.text_input("Patient UHID", placeholder="e.g. HOSP-UHID-2001")
    name = c2.text_input("Display Label", placeholder="e.g. ICU Admission (54M)")
    c3, c4, c5 = st.columns(3)
    age = c3.number_input("Age", min_value=18, max_value=110, value=54)
    sex = c4.selectbox("Sex", ["M", "F"])
    weight = c5.number_input("Weight (kg)", min_value=10.0, max_value=250.0, value=68.0, step=0.5)
    c6, c7 = st.columns(2)
    unit = c6.selectbox("Assigned Unit", options=list(user.allowed_units))
    bed = c7.text_input("Bed", placeholder="e.g. MICU-08")
    etiology = st.text_input("Primary Etiology", placeholder="e.g. Sepsis / AKI surveillance")
    c8, c9 = st.columns(2)
    base_scr = c8.text_input("Baseline SCr (optional mg/dL)", value="")
    init_scr = c9.number_input("Initial Admission SCr (mg/dL)", min_value=0.05, max_value=30.0, value=1.20, step=0.05)

    if st.button("Admit & Save to Immutable DB", type="primary", icon=":material/person_add:", width="stretch"):
        try:
            clean_uhid = validate_text_input(uhid, 40).upper()
            clean_name = validate_text_input(name, 80)
            clean_bed = validate_text_input(bed, 30)
            clean_et = validate_text_input(etiology, 200)
            now_dt = datetime.now(IST)
            scr_pt = validate_creatinine_input(init_scr, now_dt)
            scr_pt.source = f"Admission Read ({user.role})"
            parsed_base = float(base_scr.strip()) if base_scr.strip() else None
            if parsed_base is not None and not (0.1 <= parsed_base <= 20.0):
                raise ValueError("Baseline SCr must be in (0.1, 20.0] mg/dL.")

            rec = PatientRecord(
                uhid=clean_uhid,
                display_name=clean_name,
                age_years=int(age),
                sex=sex,  # type: ignore[arg-type]
                admission_weight_kg=float(weight),
                unit=unit,  # type: ignore[arg-type]
                bed_number=clean_bed,
                primary_etiology=clean_et,
                admitted_at=now_dt,
                baseline_scr_mg_dl=parsed_base,
                scr_series=[scr_pt],
                data_provenance=f"MANUAL ENTRY ({user.role} · Immutable SQL Ledger)",
            )
            admit_new_patient(rec, actor_role=user.role)
            set_selected_uhid(rec.uhid)
            st.success(f"Admitted {rec.uhid} to {rec.unit} (saved cleanly).")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))


@st.dialog("Record Bedside / Lab Read (Immutable SQL)")
def _log_read_modal(patients: list[PatientRecord], user: ClinicalUserAccount) -> None:
    target_uhid = st.selectbox(
        "Patient",
        options=[p.uhid for p in patients],
        format_func=lambda u: next((f"{p.bed_number} · {p.display_name} ({p.uhid})" for p in patients if p.uhid == u), u),
    )
    can_io = has_action_permission(user, "log_nurse_io")
    can_scr = has_action_permission(user, "record_scr")

    mode_opts: list[str] = []
    if can_io:
        mode_opts.append("Fluid I/O & Urine Output")
    if can_scr:
        mode_opts.append("Serum Creatinine (SCr)")

    chosen = st.segmented_control("Read Type", options=mode_opts, default=mode_opts[0]) if len(mode_opts) > 1 else mode_opts[0]
    if chosen == "Fluid I/O & Urine Output":
        r1c1, r1c2 = st.columns(2)
        iv_ml = r1c1.number_input("IV Intake (mL)", min_value=0.0, max_value=15000.0, value=100.0, step=10.0)
        oral_ml = r1c2.number_input("Oral/Feed (mL)", min_value=0.0, max_value=5000.0, value=25.0, step=10.0)
        r2c1, r2c2 = st.columns(2)
        uo_ml = r2c1.number_input("Urine Output (mL)", min_value=0.0, max_value=5000.0, value=45.0, step=5.0)
        uf_ml = r2c2.number_input("UF (mL)", min_value=0.0, max_value=10000.0, value=0.0, step=25.0)
        dur_h = st.number_input("Collection Duration (h)", min_value=0.25, max_value=24.0, value=1.0, step=0.25)
        if st.button("Save Read to Immutable Ledger", type="primary", icon=":material/save:", width="stretch"):
            try:
                now_dt = datetime.now(IST)
                uo_pt = validate_urine_output_input(uo_ml, dur_h, now_dt)
                entry = validate_fluid_entry(iv_ml, oral_ml, 0.0, uo_ml, uf_ml, 0.0, now_dt, recorded_by_role=user.role)
                add_fluid_and_uo(target_uhid, entry, uo_pt, actor_role=user.role)
                st.success("Bedside I/O read recorded immutably.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
    else:
        scr_v = st.number_input("Serum Creatinine (mg/dL)", min_value=0.05, max_value=30.0, value=1.45, step=0.05)
        src_note = st.text_input("Source Note", value=f"On-Round Lab Read ({user.role})")
        if st.button("Save SCr to Immutable Ledger", type="primary", icon=":material/save:", width="stretch"):
            try:
                pt = validate_creatinine_input(scr_v, datetime.now(IST))
                pt.source = src_note.strip() or "Dashboard Read"
                add_scr_measurement(target_uhid, pt, actor_role=user.role)
                st.success(f"Recorded SCr {pt.value_mg_dl} mg/dL immutably.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))


@st.dialog("Urgent Nephrology Consult")
def _quick_consult_modal(uhids: list[str], role: str) -> None:
    c_uhid = st.selectbox("Patient", options=uhids)
    c_urg = st.segmented_control("Urgency", ["STAT (<30m)", "Urgent (<2h)", "Same-Day"], default="Urgent (<2h)")
    c_note = st.text_area("Clinical Trigger", placeholder="Rising SCr / hyperkalemia / RRT eval...")
    if st.button("Dispatch Consult", type="primary", icon=":material/send:", width="stretch"):
        try:
            cid = create_consult(c_uhid, requested_by=role, urgency=c_urg or "Urgent (<2h)", clinical_summary=validate_text_input(c_note, 1500))
            st.success(f"Dispatched {cid}")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))


def main() -> None:
    cur = get_current_user()
    if cur is not None and cur.allowed_pages == ["interoperability"]:
        st.switch_page("pages/06_Interoperability_and_n8n.py")
    user = require_auth_and_page("overview")
    render_shared_sidebar("overview")
    render_page_header(
        t_label("Clinical Command Overview", "Quadro Clinico Generale"),
        f"{user.department_label} ({user.clearance_level})",
        show_refs_popover=True,
    )

    patients = get_department_patients(user)
    kpis = compute_dashboard_kpis(patients)
    nabh = compute_nabh_quality_summary(patients)
    allowed_uhids = {p.uhid for p in patients}
    consults = [c for c in list_consults() if c["uhid"] in allowed_uhids]

    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        render_metric_card(t_label("Scoped Cohort", "Coorte Reparto"), f"{kpis['icu_patients']} / {kpis['total_patients']}", user.department_label, "#1B4965")
    with c2:
        render_metric_card(t_label("Stage 2–3 AKI", "AKI Stadio 2–3"), str(kpis["aki_stage_2_or_3"]), "Acute escalations", "#B91C1C")
    with c3:
        render_metric_card(t_label("Active RRT", "RRT Attiva"), str(kpis["active_rrt_patients"]), "CRRT / SLED", "#33658A")
    with c4:
        render_metric_card(t_label("Pending Rx Review", "Revisioni Farmaci"), str(kpis["pending_drug_checks"]), f"Stewardship {fmt_pct(nabh['mom_check_compliance_pct'])}", "#B45309")
    with c5:
        pending_dept = sum(1 for c in consults if c["status"] != "Reviewed & Signed")
        render_metric_card(t_label("Open Consults", "Consulenze Aperte"), str(pending_dept), f"OPD {kpis['post_aki_opd_count']} · Tx {kpis['transplant_count']}", "#166534")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

    left, right = st.columns([1.62, 1.0])
    with left:
        with st.container(border=True):
            if user.identified_chart_access:
                actions: list[tuple[str, str, str]] = []
                if has_action_permission(user, "admit_patient"):
                    actions.append(("admit", "Add Patient", ":material/person_add:"))
                if (has_action_permission(user, "log_nurse_io") or has_action_permission(user, "record_scr")) and patients:
                    actions.append(("read", "Log Read", ":material/edit_note:"))
                if has_action_permission(user, "create_consult") and patients:
                    actions.append(("consult", "Consult", ":material/add_alert:"))

                if actions:
                    col_widths = [2.0] + [1.05] * len(actions)
                    hdr_cols = st.columns(col_widths, vertical_alignment="center")
                    hdr_cols[0].markdown("#### Acuity Roster")
                    for idx, (act_key, lbl, icn) in enumerate(actions, start=1):
                        if hdr_cols[idx].button(lbl, icon=icn, width="stretch"):
                            if act_key == "admit":
                                _admit_patient_modal(user)
                            elif act_key == "read":
                                _log_read_modal(patients, user)
                            elif act_key == "consult":
                                _quick_consult_modal([p.uhid for p in patients], user.role)
                else:
                    st.markdown("#### Acuity Roster")

                rows = []
                for p in patients:
                    ev = evaluate_kdigo_aki(p)
                    egfr, _ = compute_ckd_epi_2021_egfr(ev.latest_scr_mg_dl, p.age_years, p.sex)
                    unchecked = sum(1 for m in p.medications if m.is_nephrotoxic_flagged and not m.pharmacist_checked)
                    rrt = next((r.modality for r in p.rrt_orders if r.status == "Active"), "—")
                    rows.append(
                        {
                            "Bed": p.bed_number,
                            "UHID": p.uhid,
                            "Unit": p.unit,
                            "KDIGO": ev.overall_stage,
                            "SCr": fmt_value(ev.latest_scr_mg_dl, 2, "mg/dL"),
                            "eGFR": fmt_value(egfr, 0, "mL/min"),
                            "RRT": rrt,
                            "Meds Due": unchecked,
                        }
                    )
                render_clinical_table(rows, kdigo_stage_col="KDIGO")

                if has_page_access(user, "patient_chart") and patients:
                    st.markdown("<div style='height:0.55rem;'></div>", unsafe_allow_html=True)
                    q1, q2 = st.columns([2.4, 1.0], vertical_alignment="center")
                    with q1:
                        jump_uhid = st.selectbox(
                            "Jump",
                            options=[p.uhid for p in patients],
                            format_func=lambda u: next((f"{p.bed_number} · {p.display_name} ({p.uhid})" for p in patients if p.uhid == u), u),
                            key="overview_jump_uhid",
                            label_visibility="collapsed",
                        )
                    with q2:
                        if st.button("Open Chart", key="overview_open_chart_btn", type="primary", icon=":material/monitoring:", width="stretch"):
                            set_selected_uhid(jump_uhid)
                            st.switch_page("pages/02_Patient_Renal_Chart.py")
            else:
                st.markdown("#### De-Identified Quality Governance")
                q_rows = [
                    {"Indicator": "MOM Renal Med Check Rate", "Value": fmt_pct(nabh["mom_check_compliance_pct"])},
                    {"Indicator": "RRT Anticoag Safety Checked", "Value": fmt_pct(nabh["rrt_anticoag_checked_pct"])},
                    {"Indicator": "Logged Audit Events", "Value": str(nabh["total_audit_events"])},
                ]
                render_clinical_table(q_rows)
                if has_page_access(user, "nabh_audit"):
                    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)
                    if st.button("Open NABH Audit Workspace", type="primary", icon=":material/fact_check:", width="stretch"):
                        st.switch_page("pages/07_Reports_and_NABH_Audit.py")

    with right:
        with st.container(border=True):
            st.plotly_chart(build_unit_stage_distribution_chart(patients), key=f"overview_acuity_{user.username}", width="stretch")

        with st.container(border=True):
            st.markdown(f"#### {t_label('Clinical Priority & Consults', 'Priorità Cliniche e Consulenze')}")
            shown = 0
            if user.identified_chart_access:
                for p in patients:
                    ev = evaluate_kdigo_aki(p)
                    if (ev.overall_stage or 0) >= 2:
                        st.markdown(f"**{p.bed_number}** · `{p.uhid}` &nbsp; {kdigo_pill_html(ev.overall_stage)}", unsafe_allow_html=True)
                        shown += 1
                for c in [c for c in consults if c["status"] != "Reviewed & Signed"][:3]:
                    st.caption(f"[{c['urgency']}] `{c['consult_id']}` · {c['uhid']} — {c['clinical_summary'][:72]}")
                    shown += 1
            else:
                st.caption(f"Pseudonymized governance cohort across {len(patients)} stays (GDPR PHI restricted).")
                shown = 1
            if shown == 0:
                st.caption("No active escalations in this department.")

    with st.expander(t_label("Clinical Guides, Academic Contributors & AI Research", "Guida Clinica, Collaboratori Accademici e Ricerca AI"), expanded=False):
        render_research_team_section()


if __name__ == "__main__":
    main()
