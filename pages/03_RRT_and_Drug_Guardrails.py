"""RRT Orders & Renal Medication Guardrails (Clearance-Gated)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import streamlit as st

st.set_page_config(page_title="RRT & Drug Guardrails — RenalCare OS", page_icon="💊", layout="wide")

from components.charts import build_radial_gauge_chart
from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_authorized_patient,
    get_department_patients,
    kdigo_pill_html,
    render_clinical_table,
    render_page_header,
    require_auth_and_page,
    set_selected_uhid,
)
from models.schemas import MedicationOrder, RRTSessionOrder
from services.auth_service import has_action_permission
from services.clinical_service import (
    compute_rrt_effluent_dose,
    evaluate_kdigo_aki,
    load_renal_drug_reference,
    match_renal_risk_drugs,
)
from services.patient_service import add_medication_order, add_rrt_order, sign_off_medication
from utils.configuration import validate_text_input
from utils.formatting import fmt_value, to_ist_aware

IST = timezone(timedelta(hours=5, minutes=30))


def main() -> None:
    user = require_auth_and_page("rrt_drugs")
    render_shared_sidebar("rrt_drugs")
    render_page_header("RRT & Med Guardrails", f"Department Scope: {user.department_label}")

    dept_patients = get_department_patients(user)
    if not dept_patients:
        st.warning(f"No authorized patients available for scope '{user.department_label}'.")
        return

    with st.container(border=True):
        s_col1, s_col2 = st.columns([1.35, 2.35], vertical_alignment="bottom")
        search_q = s_col1.text_input(
            "Find Patient (ID, Name, or Bed)",
            placeholder="Search UHID, MIMIC ID, name, or bed...",
            key="rrt_patient_search",
        ).strip().lower()

        filtered_pts = [
            p
            for p in dept_patients
            if not search_q
            or search_q in p.uhid.lower()
            or search_q in p.display_name.lower()
            or search_q in p.bed_number.lower()
            or search_q in p.unit.lower()
            or search_q in p.primary_etiology.lower()
        ]
        if not filtered_pts:
            st.info(f"No authorized patients matching '{search_q}' in scope '{user.department_label}'. Showing all authorized patients.")
            filtered_pts = dept_patients

        active_pt = get_authorized_patient(user) or filtered_pts[0]
        opt_uhids = [p.uhid for p in filtered_pts]
        rrt_existing = st.session_state.get("rrt_patient_picker")
        if rrt_existing not in opt_uhids:
            st.session_state["rrt_patient_picker"] = active_pt.uhid if active_pt.uhid in opt_uhids else opt_uhids[0]
        elif st.session_state.get("_rrt_last_uhid") == rrt_existing and active_pt.uhid in opt_uhids:
            st.session_state["rrt_patient_picker"] = active_pt.uhid

        rrt_kwargs = (
            {"index": opt_uhids.index(active_pt.uhid) if active_pt.uhid in opt_uhids else 0}
            if "rrt_patient_picker" not in st.session_state
            else {}
        )
        chosen_uhid = s_col2.selectbox(
            "Select Patient to Track RRT & Medications",
            options=opt_uhids,
            format_func=lambda u: next(
                (f"{p.bed_number} · {p.uhid} — {p.display_name}" for p in filtered_pts if p.uhid == u),
                u,
            ),
            key="rrt_patient_picker",
            **rrt_kwargs,
        )
        st.session_state["_rrt_last_uhid"] = chosen_uhid
        if chosen_uhid != active_pt.uhid:
            set_selected_uhid(chosen_uhid)
            st.rerun()

    patient = next((p for p in dept_patients if p.uhid == chosen_uhid), active_pt)

    kdigo = evaluate_kdigo_aki(patient)
    can_order_rrt = has_action_permission(user, "order_rrt")
    can_add_med = has_action_permission(user, "add_med")
    can_pharm_sign = has_action_permission(user, "pharmacist_sign_off")

    top_l, top_r = st.columns([4.1, 1.1], vertical_alignment="center")
    with top_l:
        st.markdown(
            f"**{patient.display_name}** (`{patient.uhid}` · {patient.unit}) · {fmt_value(patient.admission_weight_kg, 1, 'kg')} · "
            f"SCr `{fmt_value(kdigo.latest_scr_mg_dl, 2, 'mg/dL')}` &nbsp; {kdigo_pill_html(kdigo.overall_stage)}",
            unsafe_allow_html=True,
        )
    with top_r:
        with st.popover("Drug Lexicon", icon=":material/menu_book:", width="stretch"):
            for d in load_renal_drug_reference().get("renal_risk_medications", []):
                st.markdown(f"**{d['generic_name']}** ({d['category']}) — {d['risk_note']}")

    left, right = st.columns(2)

    with left:
        h_l, h_b = st.columns([2.2, 1.2], vertical_alignment="center")
        h_l.markdown("#### Dialysis / RRT")
        if can_order_rrt:
            with h_b.popover("New RRT", icon=":material/add:", width="stretch"):
                with st.form("new_rrt_form", clear_on_submit=True):
                    modality = st.selectbox("Modality", ["CRRT", "SLED", "IHD"])
                    indication = st.text_input("Indication", value="Refractory acidosis / fluid overload")
                    access = st.text_input("Access", value="Right IJV Non-Tunneled Catheter")
                    cath_days = st.number_input("Catheter Age (d)", min_value=0, max_value=365, value=1)
                    dialysate = st.number_input("Qd (mL/h)", min_value=0.0, max_value=60000.0, value=1000.0, step=100.0)
                    repl = st.number_input("Qrf (mL/h)", min_value=0.0, max_value=10000.0, value=800.0, step=100.0)
                    net_uf = st.number_input("Net UF (mL/h)", min_value=0.0, max_value=5000.0, value=100.0, step=25.0)
                    anticoag = st.selectbox("Anticoagulation", ["Regional Citrate (RCA)", "Heparin", "None / Saline Flush"])
                    ica_checked = st.checkbox("iCa / aPTT Checked", value=True)
                    status = st.selectbox("Status", ["Active", "Planned", "Completed"])
                    if st.form_submit_button("Save RRT Order", type="primary", width="stretch"):
                        try:
                            order = RRTSessionOrder(
                                rrt_id=f"RRT-{uuid.uuid4().hex[:6].upper()}",
                                modality=modality,  # type: ignore[arg-type]
                                indication_note=validate_text_input(indication, 500),
                                access_site=validate_text_input(access, 200),
                                catheter_age_days=int(cath_days),
                                dialysate_ml_h=float(dialysate),
                                replacement_ml_h=float(repl),
                                net_uf_ml_h=float(net_uf),
                                anticoagulation=anticoag,  # type: ignore[arg-type]
                                ica_or_aptt_checked=bool(ica_checked),
                                filter_hours=0.0,
                                ordered_at=datetime.now(IST),
                                status=status,  # type: ignore[arg-type]
                            )
                            add_rrt_order(patient.uhid, order, actor_role=user.role)
                            st.success(f"Saved {order.rrt_id}")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

        if not patient.rrt_orders:
            st.info("No RRT orders on chart.")
        else:
            for r in patient.rrt_orders:
                dose_val, dose_note = compute_rrt_effluent_dose(r, patient.admission_weight_kg)
                with st.container(border=True):
                    c_info, c_gauge = st.columns([1.3, 1.0])
                    with c_info:
                        st.markdown(f"**{r.modality}** · `{r.rrt_id}` · `{r.status}`")
                        st.caption(f"{r.indication_note} · {r.access_site}")
                        st.markdown(
                            f"<div class='rc-metric-row' style='grid-template-columns:repeat(2,minmax(0,1fr));'>"
                            f"<div class='rc-micro'><div class='rc-micro-k'>Filter</div><div class='rc-micro-v'>{r.filter_hours:.0f} h</div></div>"
                            f"<div class='rc-micro'><div class='rc-micro-k'>Line Age</div><div class='rc-micro-v'>{r.catheter_age_days} d</div></div>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                        st.caption(f"{r.anticoagulation} · {'iCa/aPTT Verified' if r.ica_or_aptt_checked else 'Check Pending'}")
                    with c_gauge:
                        if dose_val is not None:
                            max_scale = max(50.0, dose_val * 1.25) if r.modality != "CRRT" else 50.0
                            band = (20.0, 35.0) if r.modality == "CRRT" else None
                            st.plotly_chart(
                                build_radial_gauge_chart(
                                    min(dose_val, max_scale),
                                    "Effluent Dose",
                                    max_scale,
                                    " mL/kg/h",
                                    bar_color="#10B981" if (r.modality != "CRRT" or dose_val >= 20.0) else "#F59E0B",
                                    green_band=band,
                                    height=175,
                                ),
                                width="stretch",
                            )
                        else:
                            st.caption(dose_note)

    with right:
        m_l, m_b = st.columns([2.2, 1.2], vertical_alignment="center")
        m_l.markdown("#### Med Guardrails")
        if can_add_med:
            with m_b.popover("Add Drug", icon=":material/add:", width="stretch"):
                with st.form("add_med_form", clear_on_submit=True):
                    d_name = st.text_input("Drug", placeholder="Vancomycin / Diclofenac")
                    d_dose = st.text_input("Dose", value="1000 mg")
                    d_route = st.text_input("Route", value="IV")
                    d_freq = st.text_input("Freq", value="BD")
                    if st.form_submit_button("Add Order", type="primary", width="stretch"):
                        try:
                            clean_name = validate_text_input(d_name, 200)
                            lex_hits = match_renal_risk_drugs([clean_name])
                            med = MedicationOrder(
                                med_id=f"MED-{uuid.uuid4().hex[:6].upper()}",
                                drug_name=clean_name,
                                dose=validate_text_input(d_dose, 80),
                                route=validate_text_input(d_route, 40),
                                frequency=validate_text_input(d_freq, 40),
                                started_at=datetime.now(IST),
                                is_nephrotoxic_flagged=len(lex_hits) > 0,
                                pharmacist_checked=False,
                            )
                            add_medication_order(patient.uhid, med, actor_role=user.role)
                            st.success(f"Added {clean_name}")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

        if not patient.medications:
            st.info("No medications recorded.")
        else:
            sorted_meds = sorted(
                patient.medications,
                key=lambda m: (
                    not (m.is_nephrotoxic_flagged or bool(match_renal_risk_drugs([m.drug_name]))),
                    m.pharmacist_checked,
                    to_ist_aware(m.started_at),
                ),
            )
            for med in sorted_meds:
                hits = match_renal_risk_drugs([med.drug_name])
                is_risk = med.is_nephrotoxic_flagged or bool(hits)
                pill = (
                    "<span class='rc-pill' style='background:rgba(239,68,68,0.18);color:#EF4444;border:1px solid rgba(239,68,68,0.45);'>Renal-Risk</span>"
                    if is_risk
                    else "<span class='rc-pill' style='background:rgba(148,163,184,0.15);'>Standard</span>"
                )
                with st.container(border=True):
                    st.markdown(f"**{med.drug_name}** · {med.dose} {med.route} {med.frequency} &nbsp; {pill}", unsafe_allow_html=True)
                    for h in hits:
                        st.caption(f"{h['category']}: {h['risk_note']}")
                    if med.pharmacist_checked:
                        st.success(f"Signed by {med.checked_by} · {med.review_note or 'Reviewed'}")
                    elif can_pharm_sign:
                        c_in, c_btn = st.columns([1.75, 1.05])
                        note_val = c_in.text_input(
                            "Note",
                            key=f"mom_note_{med.med_id}",
                            value="Adjust per eGFR/RRT" if hits else "Verified",
                            label_visibility="collapsed",
                        )
                        if c_btn.button("Sign Off Renal Check", key=f"mom_btn_{med.med_id}", type="primary", icon=":material/verified:", width="stretch"):
                            try:
                                clean_note = validate_text_input(note_val, 500)
                                sign_off_medication(patient.uhid, med.med_id, actor_role=user.role, note=clean_note)
                                st.success("Signed off.")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))
                    else:
                        st.caption("Pending Clinical Pharmacist MOM sign-off.")

    st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)
    with st.container(border=True):
        pending_cnt = sum(1 for m in patient.medications if m.is_nephrotoxic_flagged and not m.pharmacist_checked)
        st.markdown("#### Chronological Therapy & Administration Tracker")
        st.caption(
            f"{len(patient.rrt_orders)} RRT sessions · {len(patient.medications)} medication orders · "
            f"{pending_cnt} renal-risk medication(s) awaiting pharmacist sign-off"
        )
        timeline_items: list[tuple[datetime, dict[str, str]]] = []
        for r in patient.rrt_orders:
            ts_ist = to_ist_aware(r.ordered_at)
            eff = f"Qd {r.dialysate_ml_h:.0f} / Qrf {r.replacement_ml_h:.0f} / UF {r.net_uf_ml_h:.0f} mL/h" if r.modality == "CRRT" else f"Session {r.filter_hours:.0f}h"
            timeline_items.append(
                (
                    ts_ist,
                    {
                        "Timestamp (IST)": ts_ist.strftime("%Y-%m-%d %H:%M"),
                        "Category": "Dialysis / RRT",
                        "Therapy / Agent": f"{r.modality} ({r.rrt_id})",
                        "Dose / Settings": eff,
                        "Route / Access": r.access_site,
                        "Guardrail Status": f"{r.status} · {r.anticoagulation}",
                    },
                )
            )
        for m in patient.medications:
            ts_ist = to_ist_aware(m.started_at)
            hits = match_renal_risk_drugs([m.drug_name])
            is_risk = m.is_nephrotoxic_flagged or bool(hits)
            if m.pharmacist_checked:
                g_status = f"Verified ({m.checked_by or 'Pharmacist'})"
            elif is_risk:
                g_status = "Renal-Risk · Pending MOM Sign-Off"
            else:
                g_status = "Standard Order"
            timeline_items.append(
                (
                    ts_ist,
                    {
                        "Timestamp (IST)": ts_ist.strftime("%Y-%m-%d %H:%M"),
                        "Category": "Medication",
                        "Therapy / Agent": m.drug_name,
                        "Dose / Settings": f"{m.dose} ({m.frequency})".strip(),
                        "Route / Access": m.route,
                        "Guardrail Status": g_status,
                    },
                )
            )

        if not timeline_items:
            st.info("No RRT sessions or medication administrations recorded yet for this patient.")
        else:
            timeline_items.sort(key=lambda pair: pair[0], reverse=True)
            render_clinical_table([row for _, row in timeline_items])


if __name__ == "__main__":
    main()
