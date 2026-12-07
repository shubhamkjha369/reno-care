"""Post-AKI CKD Follow-Up, Radial KFRE & Transplant Workup (Role-Scoped)."""

from __future__ import annotations

import streamlit as st

st.set_page_config(page_title="CKD & Transplant — RenalCare OS", page_icon="🩺", layout="wide")

from components.benchmark_panel import render_public_benchmark_explorer
from components.charts import build_radial_gauge_chart
from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_department_patients,
    render_metric_card,
    render_page_header,
    render_patient_selector,
    require_auth_and_page,
    t_label,
)
from services.auth_service import has_action_permission
from services.clinical_service import (
    classify_ckd_g_stage,
    compute_ckd_epi_2021_egfr,
    compute_kfre_non_north_american,
    evaluate_kdigo_aki,
    load_renal_drug_reference,
)
from services.patient_service import log_audit_event, save_patient
from utils.formatting import fmt_pct, fmt_value


def main() -> None:
    user = require_auth_and_page("ckd_transplant")
    render_shared_sidebar("ckd_transplant")
    render_page_header(
        t_label("Post-AKI Follow-Up, CKD Risk & Transplant", "Follow-Up Post-AKI, Rischio MRC e Trapianto"),
        f"{user.department_label}",
    )

    dept_patients = get_department_patients(user)
    patient = render_patient_selector(user, dept_patients, key_prefix="ckd", select_label="Select Patient for CKD & Transplant")
    if patient is None:
        st.warning(f"No authorized patients available for scope '{user.department_label}'.")
        return

    can_opd = has_action_permission(user, "update_opd")
    can_tx = has_action_permission(user, "update_transplant")

    # Transplant Coordinator sees Transplant workspace exclusively; Nephrologist sees KFRE, Transplant, and Real-World Benchmarks
    if can_opd:
        tab_kfre, tab_tx, tab_bench = st.tabs(["Post-AKI & KFRE", "Transplant & Graft", "Public Benchmarks (MIMIC / UCI)"])
    else:
        tab_kfre = None
        tab_bench = None
        tab_tx = st.container()

    if tab_kfre is not None:
        with tab_kfre:
            kdigo = evaluate_kdigo_aki(patient)
            latest_egfr, _ = compute_ckd_epi_2021_egfr(kdigo.latest_scr_mg_dl, patient.age_years, patient.sex)

            c_left, c_right = st.columns([1.0, 1.3])
            with c_left:
                with st.container(border=True):
                    st.markdown("#### Discharged AKI OPD Queue")
                    opd_list = [p for p in dept_patients if p.is_discharged_aki_survivor]
                    if not opd_list:
                        st.info("No OPD survivors flagged.")
                    else:
                        for sp in opd_list:
                            sp_ev = evaluate_kdigo_aki(sp)
                            sp_gfr, _ = compute_ckd_epi_2021_egfr(sp_ev.latest_scr_mg_dl, sp.age_years, sp.sex)
                            st.markdown(
                                f"**{sp.uhid}** · {sp.display_name} · eGFR {fmt_value(sp_gfr, 0)} ({classify_ckd_g_stage(sp_gfr)}) · "
                                f"30d `{sp.opd_30d_due or '—'}` / 90d `{sp.opd_90d_due or '—'}`"
                            )

                with st.container(border=True):
                    st.markdown(f"#### OPD Schedule · `{patient.uhid}`")
                    with st.form("opd_sched_form"):
                        is_opd = st.checkbox("Discharged AKI Survivor", value=patient.is_discharged_aki_survivor)
                        d1, d2 = st.columns(2)
                        d30 = d1.text_input("30d Due", value=patient.opd_30d_due or "")
                        d90 = d2.text_input("90d Due", value=patient.opd_90d_due or "")
                        if st.form_submit_button("Save Schedule", type="primary", width="stretch"):
                            patient.is_discharged_aki_survivor = bool(is_opd)
                            patient.opd_30d_due = d30.strip() or None
                            patient.opd_90d_due = d90.strip() or None
                            save_patient(patient)
                            log_audit_event(user.role, "OPD_FOLLOWUP_UPDATED", patient.uhid, f"Updated OPD dates (30d={patient.opd_30d_due}, 90d={patient.opd_90d_due}).", "COP / CQI")
                            st.success("Saved.")
                            st.rerun()

            with c_right:
                with st.container(border=True):
                    st.markdown("#### KFRE Calculator (Tangri 2016 Non-NA)")
                    latest_e = patient.electrolytes[-1] if patient.electrolytes else None
                    def_egfr = float(latest_egfr) if latest_egfr is not None else 36.0
                    def_uacr = float(latest_e.uacr_mg_g) if (latest_e and latest_e.uacr_mg_g) else 150.0

                    if patient.sex == "Unknown":
                        st.info("Source record omits biological sex (UCI CKD Cohort); select Male or Female sensitivity bound below without inventing patient gender.")
                    i1, i2, i3, i4 = st.columns(4)
                    k_age = i1.number_input("Age", min_value=18, max_value=110, value=int(patient.age_years))
                    k_sex = i2.selectbox("Sex", ["M", "F"], index=0 if patient.sex in ("M", "Unknown") else 1)
                    k_egfr = i3.number_input("eGFR", min_value=1.0, max_value=150.0, value=def_egfr, step=0.5)
                    k_uacr = i4.number_input("uACR (mg/g)", min_value=0.1, max_value=10000.0, value=def_uacr, step=5.0)

                    use_8var = st.checkbox(
                        "Include 8-variable labs",
                        value=bool(latest_e and latest_e.albumin_g_dl and latest_e.phosphorus_mg_dl and latest_e.bicarbonate_meq_l and latest_e.calcium_mg_dl),
                    )
                    alb = phos = bicarb = calc = None
                    if use_8var:
                        l1, l2, l3, l4 = st.columns(4)
                        alb = l1.number_input("Albumin", min_value=1.0, max_value=6.0, value=float(latest_e.albumin_g_dl or 3.8) if latest_e else 3.8, step=0.1)
                        phos = l2.number_input("Phos", min_value=1.0, max_value=15.0, value=float(latest_e.phosphorus_mg_dl or 4.2) if latest_e else 4.2, step=0.1)
                        bicarb = l3.number_input("HCO3-", min_value=5.0, max_value=45.0, value=float(latest_e.bicarbonate_meq_l or 21.0) if latest_e else 21.0, step=0.5)
                        calc = l4.number_input("Calcium", min_value=4.0, max_value=15.0, value=float(latest_e.calcium_mg_dl or 9.0) if latest_e else 9.0, step=0.1)

                    r2 = compute_kfre_non_north_american(k_age, k_sex, k_egfr, k_uacr, years=2, albumin_g_dl=alb, phosphorus_mg_dl=phos, bicarbonate_meq_l=bicarb, calcium_mg_dl=calc)
                    r5 = compute_kfre_non_north_american(k_age, k_sex, k_egfr, k_uacr, years=5, albumin_g_dl=alb, phosphorus_mg_dl=phos, bicarbonate_meq_l=bicarb, calcium_mg_dl=calc)

                    if not r2["valid"]:
                        st.warning(r2["message"])
                    else:
                        g1, g2 = st.columns(2)
                        with g1:
                            col_2y = "#B91C1C" if (r2["risk_pct"] or 0) >= 20 else ("#B45309" if (r2["risk_pct"] or 0) >= 5 else "#1B4965")
                            st.plotly_chart(build_radial_gauge_chart(r2["risk_pct"] or 0.0, "2-Year ESKD Risk", 100.0, "%", bar_color=col_2y, height=200), key=f"kfre_2y_{patient.uhid}", width="stretch")
                        with g2:
                            col_5y = "#B91C1C" if (r5["risk_pct"] or 0) >= 40 else ("#B45309" if (r5["risk_pct"] or 0) >= 15 else "#0F766E")
                            st.plotly_chart(build_radial_gauge_chart(r5["risk_pct"] or 0.0, "5-Year ESKD Risk", 100.0, "%", bar_color=col_5y, height=200), key=f"kfre_5y_{patient.uhid}", width="stretch")
                        st.caption(f"{r2['model_used']} · {r2['message']}")

    with tab_tx:
        tx = patient.transplant
        i1, i2, i3, i4 = st.columns(4)
        with i1:
            render_metric_card("Recipient / Donor ABO", f"{tx.recipient_abo} / {tx.donor_abo}", tx.donor_type, "#1B4965")
        with i2:
            render_metric_card("HLA & DSA", tx.hla_typing_status, f"DSA: {tx.hla_antibody_dsa_status}", "#33658A")
        with i3:
            render_metric_card("CDC / Luminex", tx.crossmatch_cdc_luminex_status, f"Registry: {tx.notto_epratyaropan_ref_id or '—'}", "#4B5563")
        with i4:
            render_metric_card("Tacrolimus / dd-cfDNA", fmt_value(tx.tacrolimus_trough_ng_ml, 1, "ng/mL"), f"dd-cfDNA {fmt_pct(tx.dd_cfdna_pct, 2)} ({tx.dd_cfdna_date or '—'})", "#166534")

        st.markdown("<div style='height:0.65rem;'></div>", unsafe_allow_html=True)

        thota_catalog = load_renal_drug_reference().get("thota_forms", [])
        thota_options = [f"{item['form']}: {item['purpose']}" for item in thota_catalog]
        short_to_full = {item["form"]: f"{item['form']}: {item['purpose']}" for item in thota_catalog}

        with st.container(border=True):
            st.markdown(f"#### Workup & THOTA Checklists · `{patient.uhid}`")
            st.caption(f"CMV/BKV: {tx.cmv_bkv_screen_status} · dd-cfDNA Lab: {tx.dd_cfdna_lab_source or '—'} (factual log only)")

            abo_opts = ["Unknown", "O", "A", "B", "AB"]
            donor_opts = ["Not Applicable", "Living Near-Relative", "Living Spouse", "Living Other", "Deceased Donor"]
            status_opts = ["Not Started", "Pending", "Completed"]

            with st.form("tx_update_form"):
                u1, u2, u3, u4 = st.columns(4)
                notto_ref = u1.text_input("NOTTO Ref ID", value=tx.notto_epratyaropan_ref_id or "")
                donor_type = u2.selectbox("Donor Pathway", donor_opts, index=donor_opts.index(tx.donor_type) if tx.donor_type in donor_opts else 0)
                rec_abo = u3.selectbox("Recipient ABO", abo_opts, index=abo_opts.index(tx.recipient_abo) if tx.recipient_abo in abo_opts else 0)
                don_abo = u4.selectbox("Donor ABO", abo_opts, index=abo_opts.index(tx.donor_abo) if tx.donor_abo in abo_opts else 0)

                s1, s2, s3, s4 = st.columns(4)
                hla_st = s1.selectbox("HLA Typing", status_opts, index=status_opts.index(tx.hla_typing_status) if tx.hla_typing_status in status_opts else 0)
                dsa_st = s2.selectbox("HLA Antibody / DSA", status_opts, index=status_opts.index(tx.hla_antibody_dsa_status) if tx.hla_antibody_dsa_status in status_opts else 0)
                xm_st = s3.selectbox("Crossmatch", status_opts, index=status_opts.index(tx.crossmatch_cdc_luminex_status) if tx.crossmatch_cdc_luminex_status in status_opts else 0)
                tacro = s4.text_input("Tacrolimus (ng/mL)", value="" if tx.tacrolimus_trough_ng_ml is None else str(tx.tacrolimus_trough_ng_ml))

                d1, d2, d3, d4 = st.columns(4)
                dd_val = d1.text_input("dd-cfDNA (%)", value="" if tx.dd_cfdna_pct is None else str(tx.dd_cfdna_pct))
                dd_date = d2.text_input("dd-cfDNA Date", value=tx.dd_cfdna_date or "")
                dd_lab = d3.text_input("dd-cfDNA Lab", value=tx.dd_cfdna_lab_source or "")
                cmv_st = d4.text_input("CMV / BKV Screen", value=tx.cmv_bkv_screen_status or "")

                pre_checked = [short_to_full[f] for f in tx.thota_forms_completed if f in short_to_full]
                selected_forms = st.multiselect("THOTA 2014 Forms Completed", options=thota_options, default=pre_checked)

                if st.form_submit_button("Save Transplant Record", type="primary", width="stretch", disabled=not can_tx):
                    try:
                        patient.transplant.notto_epratyaropan_ref_id = notto_ref.strip() or None
                        patient.transplant.donor_type = donor_type  # type: ignore[assignment]
                        patient.transplant.recipient_abo = rec_abo  # type: ignore[assignment]
                        patient.transplant.donor_abo = don_abo  # type: ignore[assignment]
                        patient.transplant.hla_typing_status = hla_st  # type: ignore[assignment]
                        patient.transplant.hla_antibody_dsa_status = dsa_st  # type: ignore[assignment]
                        patient.transplant.crossmatch_cdc_luminex_status = xm_st  # type: ignore[assignment]
                        patient.transplant.tacrolimus_trough_ng_ml = float(tacro) if tacro.strip() else None
                        patient.transplant.dd_cfdna_pct = float(dd_val) if dd_val.strip() else None
                        patient.transplant.dd_cfdna_date = dd_date.strip() or None
                        patient.transplant.dd_cfdna_lab_source = dd_lab.strip() or None
                        patient.transplant.cmv_bkv_screen_status = cmv_st.strip() or "Information unavailable"
                        patient.transplant.thota_forms_completed = [s.split(":", 1)[0].strip() for s in selected_forms]

                        save_patient(patient)
                        log_audit_event(user.role, "TRANSPLANT_WORKUP_UPDATED", patient.uhid, f"Updated Tx record (NOTTO={patient.transplant.notto_epratyaropan_ref_id}).", "COP / CQI")
                        st.success("Saved.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

    if tab_bench is not None:
        with tab_bench:
            render_public_benchmark_explorer()


if __name__ == "__main__":
    main()
