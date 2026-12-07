"""Patient Renal Chart — Department-Scoped Trajectory & Clearance-Gated Entry."""

from __future__ import annotations

import html
import json
from datetime import datetime, timedelta, timezone

import streamlit as st

st.set_page_config(page_title="Patient Chart — RenalCare OS", page_icon="🩺", layout="wide")

from components.charts import build_fluid_balance_chart, build_scr_egfr_trend_chart, build_uo_kdigo_chart
from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_department_patients,
    kdigo_pill_html,
    live_waveform_svg,
    render_clinical_table,
    render_metric_card,
    render_page_header,
    render_patient_selector,
    require_auth_and_page,
    t_label,
)
from integrations.device_simulator import get_simulated_bedside_telemetry
from integrations.fhir_builder import build_fhir_r4_bundle
from services.auth_service import has_action_permission
from services.clinical_service import classify_ckd_g_stage, compute_ckd_epi_2021_egfr, compute_fluid_balance_summary, evaluate_kdigo_aki
from services.patient_service import add_fluid_and_uo, add_scr_measurement
from services.validation_service import validate_creatinine_input, validate_fluid_entry, validate_urine_output_input
from utils.formatting import fmt_pct, fmt_value, to_ist_aware

IST = timezone(timedelta(hours=5, minutes=30))


def main() -> None:
    user = require_auth_and_page("patient_chart")
    render_shared_sidebar("patient_chart")
    render_page_header(t_label("Patient Renal Dossier", "Cartella Clinica Renale"), f"{user.department_label}")

    dept_patients = get_department_patients(user)
    patient = render_patient_selector(user, dept_patients, key_prefix="chart", select_label="Select Patient Chart")
    if patient is None:
        st.warning(f"No authorized patients available for scope '{user.department_label}'.")
        return

    kdigo = evaluate_kdigo_aki(patient)
    egfr, _ = compute_ckd_epi_2021_egfr(kdigo.latest_scr_mg_dl, patient.age_years, patient.sex)
    fb = compute_fluid_balance_summary(patient)

    warn_badges = "".join(f"<span class='rc-warn-pill'>! {html.escape(w)}</span>" for w in kdigo.warnings)
    st.markdown(
        f"""
        <div class="rc-dossier">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;">
                <div>
                    <span style="font-size:1.12rem;font-weight:700;">{html.escape(patient.display_name)}</span>
                    <span style="opacity:0.76;font-size:0.84rem;margin-left:0.55rem;font-family:'IBM Plex Mono',monospace;">
                        {html.escape(patient.uhid)} · {html.escape(patient.bed_number)} · {html.escape(patient.unit)} · {fmt_value(patient.admission_weight_kg, 1, 'kg')}
                    </span>
                </div>
                {kdigo_pill_html(kdigo.overall_stage)}
            </div>
            <div style="font-size:0.82rem;opacity:0.84;margin-top:0.32rem;">
                <strong>Diagnosis:</strong> {html.escape(patient.primary_etiology)} · <strong>Staging Basis:</strong> {html.escape(kdigo.status_note)}
            </div>
            <div style="margin-top:0.25rem;">{warn_badges}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_metric_card("Latest SCr", fmt_value(kdigo.latest_scr_mg_dl, 2, "mg/dL"), f"48h Δ {fmt_value(kdigo.scr_48h_delta, 2)}", "#1B4965")
    with k2:
        render_metric_card("Baseline SCr", fmt_value(kdigo.baseline_scr_mg_dl, 2, "mg/dL"), f"Ratio {fmt_value(kdigo.scr_ratio, 2, 'x')}", "#33658A")
    with k3:
        render_metric_card("2021 eGFR", fmt_value(egfr, 1, "mL/min"), classify_ckd_g_stage(egfr), "#0F766E")
    with k4:
        render_metric_card("Fluid Overload", fmt_pct(fb["fluid_overload_pct"], 1), f"Net {fmt_value(fb['net_balance_ml'], 0, 'mL')}", "#B45309")

    st.markdown("<div style='height:0.5rem;'></div>", unsafe_allow_html=True)

    tab_trends, tab_io, tab_labs, tab_tel = st.tabs(["Telemetry Trends", "Flowsheet & Lab Entry", "Electrolytes", "Monitor & FHIR"])

    with tab_trends:
        c_left, c_right = st.columns(2)
        with c_left:
            with st.container(border=True):
                fig_scr = build_scr_egfr_trend_chart(patient)
                if fig_scr is not None:
                    st.plotly_chart(fig_scr, key=f"chart_scr_{patient.uhid}", width="stretch")
                else:
                    st.info("No SCr points.")
        with c_right:
            with st.container(border=True):
                fig_uo = build_uo_kdigo_chart(patient)
                if fig_uo is not None:
                    st.plotly_chart(fig_uo, key=f"chart_uo_{patient.uhid}", width="stretch")
                else:
                    st.markdown(
                        "<div style='height:310px;display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;opacity:0.8;'>"
                        "<strong>Hourly Urine Output Not Recorded</strong>"
                        "<div style='font-size:0.82rem;margin-top:0.35rem;'>Outpatient / interval UO unavailable; SCr KDIGO evaluation active.</div>"
                        "</div>",
                        unsafe_allow_html=True,
                    )

    with tab_io:
        f_left, f_right = st.columns([1.25, 1.0])
        with f_left:
            with st.container(border=True):
                fig_fb = build_fluid_balance_chart(patient)
                if fig_fb is not None:
                    st.plotly_chart(fig_fb, key=f"chart_fb_{patient.uhid}", width="stretch")
                else:
                    st.info("No fluid intervals logged.")

        with f_right:
            can_io = has_action_permission(user, "log_nurse_io")
            can_scr = has_action_permission(user, "record_scr")
            if not can_io and not can_scr:
                with st.container(border=True):
                    st.info(f"Read-Only View — `{user.role}` ({user.clearance_level}) does not enter bedside I/O or lab orders.")
            else:
                t_io, t_scr = st.tabs(["Log Fluid I/O", "Log SCr"])
                with t_io:
                    if not can_io:
                        st.caption("Bedside I/O entry assigned to ICU Nursing / Unit Resident.")
                    else:
                        with st.form("nurse_io_form", clear_on_submit=True):
                            r1c1, r1c2 = st.columns(2)
                            iv_ml = r1c1.number_input("IV (mL)", min_value=0.0, max_value=15000.0, value=120.0, step=10.0)
                            oral_ml = r1c2.number_input("Oral/Feed (mL)", min_value=0.0, max_value=5000.0, value=30.0, step=10.0)
                            r2c1, r2c2 = st.columns(2)
                            blood_ml = r2c1.number_input("Blood (mL)", min_value=0.0, max_value=5000.0, value=0.0, step=50.0)
                            uo_ml = r2c2.number_input("Urine (mL)", min_value=0.0, max_value=5000.0, value=45.0, step=5.0)
                            r3c1, r3c2 = st.columns(2)
                            uf_ml = r3c1.number_input("UF (mL)", min_value=0.0, max_value=10000.0, value=0.0, step=25.0)
                            drain_ml = r3c2.number_input("Drain (mL)", min_value=0.0, max_value=5000.0, value=0.0, step=10.0)
                            duration_h = st.number_input("UO Duration (h)", min_value=0.25, max_value=24.0, value=1.0, step=0.25)

                            if st.form_submit_button("Save Flowsheet Interval", type="primary", width="stretch"):
                                try:
                                    now_dt = datetime.now(IST)
                                    uo_pt = validate_urine_output_input(uo_ml, duration_h, now_dt)
                                    entry = validate_fluid_entry(
                                        intake_iv_ml=iv_ml,
                                        intake_oral_feed_ml=oral_ml,
                                        intake_blood_ml=blood_ml,
                                        output_urine_ml=uo_ml,
                                        output_uf_ml=uf_ml,
                                        output_drain_ml=drain_ml,
                                        timestamp=now_dt,
                                        recorded_by_role=user.role,
                                    )
                                    add_fluid_and_uo(patient.uhid, entry, uo_pt, actor_role=user.role)
                                    st.success("Flowsheet saved.")
                                    st.rerun()
                                except Exception as exc:
                                    st.error(str(exc))

                with t_scr:
                    if not can_scr:
                        st.caption("Lab SCr verification requires Physician clearance (L3 Resident / L4 Nephrologist).")
                    else:
                        with st.form("manual_scr_form", clear_on_submit=True):
                            new_scr = st.number_input("Serum Creatinine (mg/dL)", min_value=0.05, max_value=30.0, value=1.50, step=0.05)
                            src_label = st.text_input("Lab Source", value="Manual Clinical Lab Entry")
                            if st.form_submit_button("Record SCr Value", type="primary", width="stretch"):
                                try:
                                    pt = validate_creatinine_input(new_scr, datetime.now(IST))
                                    pt.source = src_label.strip() or "Manual Entry"
                                    add_scr_measurement(patient.uhid, pt, actor_role=user.role)
                                    st.success(f"Recorded {pt.value_mg_dl} mg/dL.")
                                    st.rerun()
                                except Exception as exc:
                                    st.error(str(exc))

    with tab_labs:
        if not patient.electrolytes:
            st.info("No electrolytes recorded.")
        else:
            erows = [
                {
                    "Timestamp": e.timestamp.strftime("%Y-%m-%d %H:%M"),
                    "K+ (mEq/L)": fmt_value(e.potassium_meq_l, 1),
                    "HCO3- (mEq/L)": fmt_value(e.bicarbonate_meq_l, 1),
                    "pH": fmt_value(e.arterial_ph, 2),
                    "Lactate": fmt_value(e.lactate_mmol_l, 1),
                    "uACR": fmt_value(e.uacr_mg_g, 1),
                    "Albumin": fmt_value(e.albumin_g_dl, 1),
                    "Calcium": fmt_value(e.calcium_mg_dl, 1),
                    "Phosphorus": fmt_value(e.phosphorus_mg_dl, 1),
                }
                for e in sorted(patient.electrolytes, key=lambda x: to_ist_aware(x.timestamp), reverse=True)
            ]
            render_clinical_table(erows)

    with tab_tel:
        tel = get_simulated_bedside_telemetry(patient)
        st.markdown(
            f"<div style='display:flex;align-items:center;gap:0.75rem;margin-bottom:0.6rem;'>"
            f"{live_waveform_svg('#1B4965', 96, 18)}"
            f"<span class='rc-chip rc-chip-demo'>{html.escape(tel['vendor_profile'])}</span>"
            f"<span class='rc-warn-pill'>Simulated Adapter · Hardware Unconfigured</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        t1, t2, t3, t4, t5 = st.columns(5)
        with t1:
            render_metric_card("Heart Rate", f"{tel['heart_rate_bpm']} bpm", "Simulated ECG", "#166534")
        with t2:
            render_metric_card("BP (Sys/Dia)", f"{tel['bp_mmhg']}", "mmHg", "#1B4965")
        with t3:
            render_metric_card("MAP", f"{tel['map_mmhg']} mmHg", "Perfusion target", "#33658A")
        with t4:
            render_metric_card("SpO2", f"{tel['spo2_pct']}%", "Pulse ox", "#0F766E")
        with t5:
            render_metric_card("Temp", f"{tel['temp_c']} °C", "Core probe", "#B45309")

        if tel["rrt_telemetry"]:
            st.markdown("<div style='height:0.55rem;'></div>", unsafe_allow_html=True)
            rt = tel["rrt_telemetry"]
            render_clinical_table(
                [
                    {
                        "Machine": rt["machine_label"],
                        "Modality": rt["modality"],
                        "Blood Flow (Qb)": f"{rt['blood_flow_qb_ml_min']} mL/min",
                        "TMP": f"{rt['tmp_mmhg']} mmHg",
                        "Runtime": f"{rt['filter_runtime_h']} h",
                        "Anticoag": rt["anticoagulation"],
                    }
                ]
            )

        bundle = build_fhir_r4_bundle(patient)
        st.markdown("<div style='height:0.55rem;'></div>", unsafe_allow_html=True)
        st.download_button(
            f"Export FHIR R4 Bundle ({len(bundle['entry'])} resources)",
            data=json.dumps(bundle, indent=2).encode("utf-8"),
            file_name=f"{patient.uhid}_fhir_r4.json",
            mime="application/json",
            icon=":material/download:",
        )


if __name__ == "__main__":
    main()
