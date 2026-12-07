"""OCR Extraction, Region Detection & LangGraph HITL Intake (Department-Scoped)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

st.set_page_config(page_title="OCR & HITL Intake — RenalCare OS", page_icon="📄", layout="wide")

from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_department_patients,
    get_selected_uhid,
    render_clinical_table,
    render_page_header,
    render_pipeline_stepper,
    require_auth_and_page,
    t_label,
)
from services.agent_service import resume_ocr_intake_workflow, start_ocr_intake_workflow
from services.auth_service import has_action_permission
from services.ocr_service import analyze_clinical_document, load_demo_asset_bytes


def main() -> None:
    user = require_auth_and_page("ocr_hitl")
    render_shared_sidebar("ocr_hitl")
    render_page_header(
        t_label("Clinical Document Intake & Verification", "Acquisizione Documenti e Verifica Clinica"),
        f"{user.department_label}",
    )

    dept_patients = get_department_patients(user)
    active_uhid = get_selected_uhid(dept_patients) or ""
    can_commit_hitl = has_action_permission(user, "ocr_hitl_commit")

    analysis = st.session_state.get("ocr_last_analysis")
    hitl_sess = st.session_state.get("ocr_hitl_session")
    hitl_res = st.session_state.get("ocr_hitl_result")

    step = 1
    if analysis is not None:
        step = 2
    if hitl_sess is not None:
        step = 3
    if hitl_res is not None and hitl_res.get("status") == "COMMITTED_WITH_HITL_SIGNOFF":
        step = 4
    render_pipeline_stepper(step)

    c_src, c_cat, c_act = st.columns([2.2, 1.4, 1.3], vertical_alignment="center")
    with c_src:
        src_mode = st.segmented_control(
            "Source",
            options=["Demo Slip PNG", "Demo Lab PDF", "Upload File"],
            default="Demo Slip PNG",
            label_visibility="collapsed",
        )
    default_doc_type = "Doctor Slip / Prescription" if src_mode == "Demo Slip PNG" else "Printed Lab Report"
    with c_cat:
        doc_type = st.selectbox(
            "Document Type",
            ["Doctor Slip / Prescription", "Printed Lab Report", "ICU Flowsheet Photo"],
            index=["Doctor Slip / Prescription", "Printed Lab Report", "ICU Flowsheet Photo"].index(default_doc_type),
            label_visibility="collapsed",
        )

    file_name: str | None = None
    file_bytes: bytes | None = None
    if src_mode == "Demo Slip PNG":
        file_name, file_bytes = load_demo_asset_bytes("data/demo/sample_doctor_slip.png")
    elif src_mode == "Demo Lab PDF":
        file_name, file_bytes = load_demo_asset_bytes("data/demo/sample_lab_report.pdf")
    else:
        up = st.file_uploader("Upload PNG / JPG / PDF", type=["png", "jpg", "jpeg", "webp", "pdf"])
        if up is not None:
            file_name = up.name
            file_bytes = up.getvalue()

    with st.expander("Optional Manual / Transcribed Text"):
        manual_override = st.text_area(
            "Transcript",
            placeholder="UHID: MIMIC-10006053\nSerum Creatinine: 2.60 mg/dL\nPotassium: 5.4 mEq/L",
            height=75,
            label_visibility="collapsed",
        )

    with c_act:
        if st.button("Run Quality Check & Extract", type="primary", icon=":material/document_scanner:", width="stretch"):
            if not file_name or not file_bytes:
                st.error("Select a fixture or upload a document first.")
            else:
                try:
                    analysis = analyze_clinical_document(
                        filename=file_name,
                        file_bytes=file_bytes,
                        document_type=doc_type,  # type: ignore[arg-type]
                        manual_transcript_override=manual_override.strip() or None,
                    )
                    st.session_state["ocr_last_analysis"] = analysis
                    st.session_state["ocr_last_filename"] = file_name
                    st.session_state.pop("ocr_hitl_session", None)
                    st.session_state.pop("ocr_hitl_result", None)
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))

    analysis = st.session_state.get("ocr_last_analysis")
    last_name = st.session_state.get("ocr_last_filename")

    if analysis is not None:
        ext = analysis.extraction
        st.markdown(
            f"<div style='margin:0.4rem 0 0.7rem 0;'>"
            f"<span class='rc-chip'>{ext.image_width}×{ext.image_height} px</span> "
            f"<span class='rc-chip'>Sharpness {ext.sharpness_score:.0f}</span> "
            f"<span class='rc-chip'>{len(ext.fields)} fields</span> "
            f"<span class='rc-chip rc-chip-demo'>{ext.engine_used}</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        for w in ext.warnings:
            st.caption(f"Note: {w}")

        img_col, data_col = st.columns([1.0, 1.25])
        with img_col:
            with st.container(border=True):
                if analysis.annotated_image_bytes:
                    st.image(analysis.annotated_image_bytes, caption=last_name, width="stretch")
                else:
                    st.info("No preview image.")

        with data_col:
            with st.container(border=True):
                st.markdown("#### Extracted Fields")
                if ext.fields:
                    rows = [
                        {
                            "Field": f.field_name,
                            "Value": f.extracted_value,
                            "Unit": f.unit,
                            "Conf": f"{f.confidence:.2f}",
                            "Review": f.needs_review,
                        }
                        for f in ext.fields
                    ]
                    render_clinical_table(rows)
                if ext.matched_renal_drugs:
                    st.error("Renal-Risk Drugs: " + ", ".join(ext.matched_renal_drugs))

                if not can_commit_hitl:
                    st.caption(f"Inspection only — `{user.role}` cannot commit extracted physician labs to EHR.")
                elif dept_patients:
                    t_col, b_col = st.columns([1.4, 1.2])
                    target_choice = t_col.selectbox(
                        "Target Patient",
                        options=[p.uhid for p in dept_patients],
                        index=[p.uhid for p in dept_patients].index(active_uhid) if active_uhid in [p.uhid for p in dept_patients] else 0,
                        label_visibility="collapsed",
                    )
                    if b_col.button("Start LangGraph HITL Proposal", type="primary", icon=":material/smart_toy:", width="stretch"):
                        try:
                            sess = start_ocr_intake_workflow(
                                analysis=analysis,
                                filename=last_name or "document",
                                actor_role=user.role,
                                target_uhid_override=target_choice,
                            )
                            st.session_state["ocr_hitl_session"] = sess
                            st.session_state.pop("ocr_hitl_result", None)
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

    hitl_sess = st.session_state.get("ocr_hitl_session")
    if hitl_sess is not None and can_commit_hitl:
        payload = hitl_sess.get("interrupt_payload", {})
        proposals = payload.get("proposed_updates", {})
        st.info(f"Thread `{hitl_sess['thread_id']}` · {hitl_sess['status']} — {payload.get('reasoning_summary', '')}")
        kg_alerts = payload.get("kg_alerts", [])
        kg_facts = payload.get("kg_grounded_facts", [])
        if kg_alerts:
            for alert in kg_alerts:
                st.warning(alert)
        if kg_facts:
            with st.expander(f"Knowledge Graph Grounding ({len(kg_facts)} verified citations)"):
                for fact in kg_facts:
                    st.markdown(f"- `{fact}`")
        with st.container(border=True):
            st.markdown("#### Clinician HITL Sign-Off")
            with st.form("hitl_confirm_form"):
                c1, c2, c3, c4 = st.columns([1, 1, 1, 1.4])
                edit_scr = c1.text_input("SCr (mg/dL)", value="" if proposals.get("scr_mg_dl") is None else str(proposals.get("scr_mg_dl")))
                edit_k = c2.text_input("K+ (mEq/L)", value="" if proposals.get("potassium_meq_l") is None else str(proposals.get("potassium_meq_l")))
                edit_hco3 = c3.text_input("HCO3- (mEq/L)", value="" if proposals.get("bicarbonate_meq_l") is None else str(proposals.get("bicarbonate_meq_l")))
                reviewer_note = c4.text_input("Note", value="Verified against slip")

                b_approve, b_reject = st.columns(2)
                approve_btn = b_approve.form_submit_button("Approve & Commit to Patient Chart", type="primary", width="stretch")
                reject_btn = b_reject.form_submit_button("Reject Proposal", width="stretch")

                if approve_btn or reject_btn:
                    try:
                        corrected = {
                            "uhid": proposals.get("uhid") or active_uhid,
                            "scr_mg_dl": float(edit_scr) if edit_scr.strip() else None,
                            "potassium_meq_l": float(edit_k) if edit_k.strip() else None,
                            "bicarbonate_meq_l": float(edit_hco3) if edit_hco3.strip() else None,
                        }
                        res = resume_ocr_intake_workflow(
                            thread_id=hitl_sess["thread_id"],
                            approved=bool(approve_btn),
                            corrected_updates=corrected,
                            reviewer_role=user.role,
                            reviewer_note=reviewer_note,
                        )
                        st.session_state["ocr_hitl_result"] = res
                    except Exception as exc:
                        st.error(str(exc))

    hitl_res = st.session_state.get("ocr_hitl_result")
    if hitl_res is not None:
        if hitl_res["status"] == "COMMITTED_WITH_HITL_SIGNOFF":
            st.success(f"{hitl_res['status']} — {hitl_res['reasoning_summary']}")
        else:
            st.warning(f"{hitl_res['status']} — {hitl_res['reasoning_summary']}")


if __name__ == "__main__":
    main()
