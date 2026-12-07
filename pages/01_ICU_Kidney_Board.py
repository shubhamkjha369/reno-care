"""Spatial Hospital Ward & Bed Grid — Minimal Outside View, Click-to-Inspect Modals."""

from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

import streamlit as st

st.set_page_config(page_title="ICU Board — RenalCare OS", page_icon="🩺", layout="wide")

from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_department_patients,
    kdigo_pill_html,
    render_clinical_table,
    render_metric_card,
    render_page_header,
    require_auth_and_page,
    set_selected_uhid,
    t_label,
)
from models.schemas import PatientRecord
from services.auth_service import ClinicalUserAccount, has_action_permission
from services.clinical_service import compute_ckd_epi_2021_egfr, compute_fluid_balance_summary, evaluate_kdigo_aki
from services.patient_service import (
    admit_new_patient,
    create_consult,
    discharge_or_remove_from_bed,
    get_ward_bed_map,
    list_consults,
    list_patients,
    resolve_consult,
    transfer_patient_bed,
)
from services.validation_service import validate_creatinine_input
from utils.configuration import validate_text_input
from utils.formatting import fmt_pct, fmt_value

IST = timezone(timedelta(hours=5, minutes=30))


@st.dialog("Bed Inspection", width="large")
def _inspect_occupied_bed_modal(slot: dict, user: ClinicalUserAccount) -> None:
    p: PatientRecord = slot["patient"]
    ev = evaluate_kdigo_aki(p)
    egfr, _ = compute_ckd_epi_2021_egfr(ev.latest_scr_mg_dl, p.age_years, p.sex)
    fb = compute_fluid_balance_summary(p)
    active_rrt = next((r for r in p.rrt_orders if r.status == "Active"), None)
    unchecked = [m for m in p.medications if m.is_nephrotoxic_flagged and not m.pharmacist_checked]

    st.markdown(
        f"<div style='display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:0.5rem;'>"
        f"<div><strong style='font-size:1.15rem;'>{html.escape(slot['bed_id'])} · {html.escape(p.display_name)}</strong>"
        f"<div style='font-size:0.82rem;opacity:0.78;'><code>{html.escape(p.uhid)}</code> · {html.escape(slot['ward_id'])} · {html.escape(p.unit)} · {p.age_years}{'' if p.sex == 'Unknown' else p.sex} · {fmt_value(p.admission_weight_kg, 1, 'kg')}</div>"
        f"</div>{kdigo_pill_html(ev.overall_stage)}</div>",
        unsafe_allow_html=True,
    )
    st.caption(f"{p.primary_etiology} · {ev.status_note}")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        render_metric_card("Latest SCr", fmt_value(ev.latest_scr_mg_dl, 2, "mg/dL"), f"48h Δ {fmt_value(ev.scr_48h_delta, 2)}", "#1B4965")
    with k2:
        render_metric_card("Baseline SCr", fmt_value(ev.baseline_scr_mg_dl, 2, "mg/dL"), f"Ratio {fmt_value(ev.scr_ratio, 2, 'x')}", "#33658A")
    with k3:
        render_metric_card("2021 eGFR", fmt_value(egfr, 1, "mL/min"), "CKD-EPI (race-free)", "#0F766E")
    with k4:
        render_metric_card("Fluid Overload", fmt_pct(fb["fluid_overload_pct"], 1), f"Net {fmt_value(fb['net_balance_ml'], 0, 'mL')}", "#B45309")

    detail_rows = [
        {"Domain": "Active RRT", "Status": f"{active_rrt.modality} ({active_rrt.anticoagulation}, {active_rrt.filter_hours:.0f}h)" if active_rrt else "None"},
        {"Domain": "Lowest UO Window", "Status": fmt_value(ev.lowest_uo_window_ml_kg_h, 2, "mL/kg/h")},
        {"Domain": "Pending Renal Meds", "Status": ", ".join(m.drug_name for m in unchecked) if unchecked else "None pending"},
        {"Domain": "ABHA Identifier", "Status": p.abha_id or "Unavailable"},
    ]
    st.markdown("<div style='height:0.45rem;'></div>", unsafe_allow_html=True)
    render_clinical_table(detail_rows)

    st.markdown("<div style='height:0.55rem;'></div>", unsafe_allow_html=True)
    b1, b2 = st.columns(2)
    with b1:
        if st.button("Open Full Patient Chart", type="primary", icon=":material/monitoring:", width="stretch"):
            set_selected_uhid(p.uhid)
            st.switch_page("pages/02_Patient_Renal_Chart.py")
    with b2:
        if has_action_permission(user, "create_consult"):
            if st.button("Request Urgent Consult", icon=":material/add_alert:", width="stretch"):
                cid = create_consult(p.uhid, requested_by=user.role, urgency="Urgent (<2h)", clinical_summary=f"Bedside review requested from {slot['bed_id']}: {ev.status_note}")
                st.success(f"Consult {cid} logged.")

    if has_action_permission(user, "admit_patient"):
        with st.expander("Transfer Bed / Ward or Remove from Bed", icon=":material/swap_horiz:"):
            all_scoped_wards = get_ward_bed_map(list_patients(), allowed_units=list(user.allowed_units))
            vacant_targets = [
                (w["ward_id"], s["unit"], s["bed_id"])
                for w in all_scoped_wards
                for s in w["slots"]
                if s["status"] == "Empty"
            ]
            t_col, r_col = st.columns(2, gap="medium")
            with t_col:
                st.markdown("**Transfer to Vacant Bed**")
                if not vacant_targets:
                    st.caption("No vacant bays available in your assigned department scope.")
                else:
                    dest_choice = st.selectbox(
                        "Destination Bay",
                        options=vacant_targets,
                        format_func=lambda item: f"{item[0]} · {item[1]} — {item[2]}",
                        key=f"xfer_dest_{p.uhid}",
                    )
                    xfer_note = st.text_input("Transfer Note", placeholder="e.g. Step-down to OPD / Post-op transfer", key=f"xfer_note_{p.uhid}")
                    if st.button("Transfer Patient", icon=":material/move_up:", width="stretch", key=f"xfer_btn_{p.uhid}"):
                        try:
                            transfer_patient_bed(
                                uhid=p.uhid,
                                target_unit=dest_choice[1],
                                target_bed=dest_choice[2],
                                actor_role=user.role,
                                transfer_note=xfer_note,
                            )
                            set_selected_uhid(p.uhid)
                            st.success(f"Transferred {p.uhid} to {dest_choice[2]} ({dest_choice[1]}).")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))
            with r_col:
                st.markdown("**Remove / Discharge from Bed**")
                vacate_reason = st.text_input(
                    "Discharge / Removal Reason",
                    value="Clinical discharge / bed vacated",
                    key=f"vac_reason_{p.uhid}",
                )
                confirm_vacate = st.checkbox(
                    "Confirm vacating bed & archiving to immutable ledger",
                    key=f"vac_confirm_{p.uhid}",
                )
                if st.button(
                    "Remove from Current Bed",
                    icon=":material/person_remove:",
                    width="stretch",
                    disabled=not confirm_vacate,
                    key=f"vac_btn_{p.uhid}",
                ):
                    try:
                        msg = discharge_or_remove_from_bed(p.uhid, actor_role=user.role, reason=vacate_reason)
                        st.session_state.pop("selected_uhid", None)
                        st.success(msg)
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))


@st.dialog("Available Bay")
def _inspect_empty_bed_modal(slot: dict, user: ClinicalUserAccount) -> None:
    st.markdown(
        f"**{slot['bed_id']}** · `{slot['ward_id']}` · **{slot['unit']}** ({slot['floor']})\n\n"
        "Status: **EMPTY / AVAILABLE**"
    )
    if not has_action_permission(user, "admit_patient"):
        st.caption("Bedside patient admission requires Nursing (`L2`), Resident (`L3`), or Nephrologist (`L4`) clearance.")
        return

    with st.form("admit_into_bed_form"):
        c1, c2 = st.columns(2)
        uhid = c1.text_input("Patient UHID", placeholder="e.g. HOSP-UHID-2010")
        name = c2.text_input("Display Label", placeholder="e.g. ICU Admission (60M)")
        c3, c4, c5 = st.columns(3)
        age = c3.number_input("Age", min_value=18, max_value=110, value=58)
        sex = c4.selectbox("Sex", ["M", "F"])
        wt = c5.number_input("Weight (kg)", min_value=10.0, max_value=250.0, value=68.0, step=0.5)
        etiology = st.text_input("Primary Etiology", placeholder="Acute kidney injury observation")
        c6, c7 = st.columns(2)
        base_scr = c6.text_input("Baseline SCr (optional mg/dL)", value="")
        init_scr = c7.number_input("Initial SCr (mg/dL)", min_value=0.05, max_value=30.0, value=1.10, step=0.05)

        if st.form_submit_button(f"Admit to {slot['bed_id']}", type="primary", width="stretch"):
            try:
                now_dt = datetime.now(IST)
                pt_scr = validate_creatinine_input(init_scr, now_dt)
                pt_scr.source = f"Bedside Admission ({user.role})"
                parsed_base = float(base_scr.strip()) if base_scr.strip() else None
                rec = PatientRecord(
                    uhid=validate_text_input(uhid, 40).upper(),
                    display_name=validate_text_input(name, 80),
                    age_years=int(age),
                    sex=sex,  # type: ignore[arg-type]
                    admission_weight_kg=float(wt),
                    unit=slot["unit"],
                    bed_number=slot["bed_id"],
                    primary_etiology=validate_text_input(etiology, 200),
                    admitted_at=now_dt,
                    baseline_scr_mg_dl=parsed_base,
                    scr_series=[pt_scr],
                    data_provenance=f"MANUAL ENTRY ({user.role} · Immutable SQL Ledger)",
                )
                admit_new_patient(rec, actor_role=user.role)
                set_selected_uhid(rec.uhid)
                st.success(f"Admitted {rec.uhid} into {slot['bed_id']}.")
                st.rerun()
            except Exception as exc:
                st.error(str(exc))


@st.dialog("Urgent Nephrology Consult")
def _board_consult_modal(patients_ids: list[str], role: str) -> None:
    c_uhid = st.selectbox("Patient", options=patients_ids)
    c_urg = st.segmented_control("Urgency", ["STAT (<30m)", "Urgent (<2h)", "Same-Day"], default="STAT (<30m)")
    c_note = st.text_area("Clinical Question", placeholder="Rising SCr / oliguria / RRT initiation...")
    if st.button("Dispatch Consult", type="primary", icon=":material/send:", width="stretch"):
        try:
            cid = create_consult(c_uhid, requested_by=role, urgency=c_urg or "STAT (<30m)", clinical_summary=validate_text_input(c_note, 1500))
            st.success(f"Logged {cid}")
            st.rerun()
        except Exception as exc:
            st.error(str(exc))


def main() -> None:
    user = require_auth_and_page("icu_board")
    render_shared_sidebar("icu_board")
    render_page_header(
        t_label("Ward & Bed Matrix", "Mappa Reparti e Posti Letto"),
        f"{user.department_label} · Click any bay for clinical summary",
    )

    patients = get_department_patients(user)
    wards = get_ward_bed_map(patients, allowed_units=list(user.allowed_units))
    allowed_uhids = {p.uhid for p in patients}
    consults = [c for c in list_consults() if c["uhid"] in allowed_uhids]
    pending_count = sum(1 for c in consults if c["status"] != "Reviewed & Signed")

    total_bays = sum(w["total_beds"] for w in wards)
    in_use_bays = sum(w["in_use"] for w in wards)
    empty_bays = sum(w["empty"] for w in wards)

    tab_beds, tab_consults = st.tabs([f"Ward Map ({in_use_bays}/{total_bays} In Use)", f"Consults ({pending_count} pending)"])

    with tab_beds:
        c_seg, c_unit, c_search, c_btn = st.columns([1.8, 1.1, 1.3, 0.9], vertical_alignment="center")
        with c_seg:
            occ_filter = st.segmented_control("Status", options=["All", "In Use", "Empty"], default="All", label_visibility="collapsed")
        with c_unit:
            ward_opts = ["All Wards"] + [f"{w['ward_id']} · {w['unit']}" for w in wards]
            ward_filter = st.selectbox("Ward", ward_opts, label_visibility="collapsed")
        with c_search:
            query = st.text_input("Search", placeholder="Search Bed ID or UHID...", label_visibility="collapsed")
        with c_btn:
            if has_action_permission(user, "create_consult") and patients:
                if st.button("Consult", icon=":material/add_alert:", width="stretch"):
                    _board_consult_modal([p.uhid for p in patients], user.role)

        st.markdown(
            f"<div style='margin:0.35rem 0 0.5rem 0;display:flex;gap:0.45rem;flex-wrap:wrap;'>"
            f"<span class='rc-chip'>Bays: {total_bays}</span>"
            f"<span class='rc-chip rc-chip-demo'>In Use: {in_use_bays}</span>"
            f"<span class='rc-chip'>Available: {empty_bays}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )

        any_rendered = False
        visible_wards: list[tuple[dict, list[dict]]] = []
        for ward in wards:
            ward_label = f"{ward['ward_id']} · {ward['unit']}"
            if ward_filter != "All Wards" and ward_filter != ward_label:
                continue

            filtered_slots = []
            for slot in ward["slots"]:
                if occ_filter != "All" and slot["status"] != occ_filter:
                    continue
                if query.strip():
                    q = query.strip().lower()
                    occ_p_chk: PatientRecord | None = slot["patient"]
                    hay = f"{slot['bed_id']} {slot['ward_id']} {slot['unit']} {occ_p_chk.uhid if occ_p_chk else ''}".lower()
                    if q not in hay:
                        continue
                filtered_slots.append(slot)

            if filtered_slots:
                visible_wards.append((ward, filtered_slots))

        for w_idx, (ward, filtered_slots) in enumerate(visible_wards):
            any_rendered = True
            high_acuity = sum(
                1
                for s in filtered_slots
                if s["patient"] is not None and (evaluate_kdigo_aki(s["patient"]).overall_stage or 0) >= 2
            )
            acuity_note = f" · {high_acuity} Stage 2–3 AKI" if high_acuity else ""
            expander_label = (
                f"{ward['ward_id']} · {ward['unit']} ({ward['floor']}) — "
                f"{ward['in_use']} In Use · {ward['empty']} Empty{acuity_note}"
            )
            should_expand = (
                len(visible_wards) == 1
                or ward_filter != "All Wards"
                or bool(query.strip())
                or w_idx == 0
            )
            with st.expander(expander_label, expanded=should_expand):
                cols = st.columns(4)
                for idx, slot in enumerate(filtered_slots):
                    occ_p = slot["patient"]
                    with cols[idx % 4]:
                        if occ_p is None:
                            st.markdown(
                                f"<div class='rc-bed-box rc-bed-empty'>"
                                f"<div style='display:flex;justify-content:space-between;align-items:center;'>"
                                f"<span class='rc-bed-id'>{html.escape(slot['bed_id'])}</span>"
                                f"<span style='font-size:0.70rem;font-weight:700;letter-spacing:0.04em;'>AVAILABLE</span>"
                                f"</div>"
                                f"<div class='rc-bed-meta'>{html.escape(slot['ward_id'])} · {html.escape(slot['unit'])}</div>"
                                f"<div class='rc-bed-status' style='opacity:0.65;'>Unoccupied Bay</div>"
                                f"</div>",
                                unsafe_allow_html=True,
                            )
                            if st.button(f"{slot['bed_id']} · Empty", key=f"bed_{slot['unit']}_{slot['bed_id']}", width="stretch"):
                                _inspect_empty_bed_modal(slot, user)
                        else:
                            ev = evaluate_kdigo_aki(occ_p)
                            has_rrt = any(r.status == "Active" for r in occ_p.rrt_orders)
                            has_meds = any(m.is_nephrotoxic_flagged and not m.pharmacist_checked for m in occ_p.medications)

                            if ev.overall_stage == 3:
                                border_accent, stage_code = "#B91C1C", "◆ S3"
                            elif ev.overall_stage == 2:
                                border_accent, stage_code = "#B45309", "▲ S2"
                            elif ev.overall_stage == 1:
                                border_accent, stage_code = "#1E40AF", "● S1"
                            elif ev.overall_stage is None:
                                border_accent, stage_code = "#6B7280", "○ INC"
                            else:
                                border_accent, stage_code = "#166534", "✓ OK"

                            flags = [stage_code]
                            if has_meds:
                                flags.append("Rx")
                            if has_rrt:
                                flags.append("RRT")
                            flag_str = "·".join(flags)

                            st.markdown(
                                f"<div class='rc-bed-box' style='border-left:4px solid {border_accent};'>"
                                f"<div style='display:flex;justify-content:space-between;align-items:center;gap:0.3rem;flex-wrap:wrap;'>"
                                f"<span class='rc-bed-id'>{html.escape(slot['bed_id'])}</span>"
                                f"<span style='font-family:IBM Plex Mono,monospace;font-size:0.68rem;font-weight:600;color:{border_accent};white-space:nowrap;'>{flag_str}</span>"
                                f"</div>"
                                f"<div class='rc-bed-meta'>{html.escape(slot['ward_id'])} · {html.escape(slot['unit'])}</div>"
                                f"<div class='rc-bed-status'>IN USE · {html.escape(occ_p.uhid)}</div>"
                                f"</div>",
                                unsafe_allow_html=True,
                            )
                            if st.button(f"{slot['bed_id']} · Inspect", key=f"bed_{slot['unit']}_{slot['bed_id']}", width="stretch"):
                                _inspect_occupied_bed_modal(slot, user)

        if not any_rendered:
            st.info("No beds match current filters.")

    with tab_consults:
        q_left, q_right = st.columns([1.0, 1.45])
        with q_left:
            with st.container(border=True):
                st.markdown("#### Request Consult")
                if not has_action_permission(user, "create_consult"):
                    st.caption("Read-only consult view for this role.")
                else:
                    with st.form("new_consult_form", clear_on_submit=True):
                        c_uhid = st.selectbox("Patient", options=[p.uhid for p in patients])
                        c_urg = st.selectbox("Urgency", ["STAT (<30 min)", "Urgent (<2h)", "Routine Same-Day"])
                        c_summary = st.text_area("Clinical Question", placeholder="Rising SCr / hyperkalemia / RRT eval...")
                        if st.form_submit_button("Submit Consult Request", type="primary", width="stretch"):
                            try:
                                clean_note = validate_text_input(c_summary, max_chars=2000)
                                cid = create_consult(c_uhid, requested_by=user.role, urgency=c_urg, clinical_summary=clean_note)
                                st.success(f"Logged {cid}")
                                st.rerun()
                            except Exception as exc:
                                st.error(str(exc))

        with q_right:
            if not consults:
                st.info("No consults logged for your unit.")
            else:
                for item in consults:
                    with st.container(border=True):
                        st.markdown(f"**{item['consult_id']}** · `{item['uhid']}` · **{item['urgency']}** · `{item['status']}`")
                        st.write(item["clinical_summary"])
                        if item["status"] != "Reviewed & Signed":
                            if has_action_permission(user, "resolve_consult"):
                                note = st.text_input("Sign-off plan", key=f"consult_resp_{item['consult_id']}", placeholder="Enter response...")
                                if st.button(f"Mark Reviewed & Signed ({user.role})", key=f"sign_cons_{item['consult_id']}", icon=":material/check_circle:"):
                                    try:
                                        clean_resp = validate_text_input(note, max_chars=2000)
                                        resolve_consult(item["consult_id"], item["uhid"], reviewed_by=user.role, response_note=clean_resp)
                                        st.success(f"Signed {item['consult_id']}")
                                        st.rerun()
                                    except Exception as exc:
                                        st.error(str(exc))
                            else:
                                st.caption("Awaiting Consultant Nephrologist sign-off.")
                        else:
                            st.caption(f"Signed by {item['reviewed_by']} · {item['response_note']}")


if __name__ == "__main__":
    main()
