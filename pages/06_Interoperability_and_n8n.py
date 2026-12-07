"""HL7 v2, FHIR R4, ABDM, n8n & Real Integration Configurator (Role-Scoped)."""

from __future__ import annotations

import json
from pathlib import Path
import streamlit as st

st.set_page_config(page_title="Interoperability — RenalCare OS", page_icon="🔗", layout="wide")

from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
    get_department_patients,
    get_selected_uhid,
    render_clinical_table,
    render_page_header,
    require_auth_and_page,
)
from integrations.abdm_simulator import (
    build_abdm_consent_preview,
    build_n8n_event_payload,
    dispatch_n8n_webhook_if_configured,
    get_integration_status,
    probe_local_services,
)
from integrations.fhir_builder import build_fhir_r4_bundle, validate_fhir_bundle_structure
from integrations.hl7_parser import build_hl7_ack, ingest_hl7_oru_to_patient, parse_hl7_message
from integrations.mllp_gateway import get_mllp_status, send_hl7_over_mllp, start_mllp_gateway, stop_mllp_gateway
from services.auth_service import has_action_permission
from services.ocr_service import load_demo_asset_bytes
from utils.configuration import AppConfig, save_env_settings


def main() -> None:
    user = require_auth_and_page("interoperability")
    render_shared_sidebar("interoperability")
    render_page_header("Interoperability", f"HL7 v2, FHIR R4 & Integration Adapters · {user.role}")

    patients = get_department_patients(user) if user.identified_chart_access else []
    uhid = get_selected_uhid(patients)
    patient = next((p for p in patients if p.uhid == uhid), None)
    can_hl7_commit = has_action_permission(user, "hl7_commit")

    statuses = get_integration_status()
    pills = " ".join(
        f"<span class='rc-chip'>{k.replace('_', ' ').upper()}: {v['status'].split('(')[0].strip()}</span>"
        for k, v in statuses.items()
    )
    st.markdown(f"<div style='margin-bottom:0.75rem;'>{pills}</div>", unsafe_allow_html=True)

    tab_hl7, tab_fhir, tab_abdm, tab_cfg = st.tabs(["HL7 v2 ORU^R01", "FHIR R4 Bundle", "ABDM & n8n", "MLLP & Settings"])

    with tab_hl7:
        _, sample_bytes = load_demo_asset_bytes("data/demo/sample_hl7_oru.txt")
        raw_hl7 = st.text_area("HL7 Payload", value=sample_bytes.decode("utf-8"), height=145, label_visibility="collapsed")

        p_col, c_col = st.columns(2)
        if p_col.button("Parse & Validate HL7 Message", type="primary", icon=":material/code:", width="stretch"):
            try:
                st.session_state["hl7_parse_result"] = parse_hl7_message(raw_hl7)
            except Exception as exc:
                st.error(str(exc))

        parsed = st.session_state.get("hl7_parse_result")
        if parsed is not None:
            if parsed.valid:
                st.success(f"Valid `{parsed.message_type}` (`{parsed.message_control_id}`) · UHID `{parsed.patient_uhid}`")
            else:
                st.error("; ".join(parsed.errors))

            if can_hl7_commit:
                if c_col.button("Commit OBX Labs to Chart", icon=":material/publish:", width="stretch"):
                    try:
                        out = ingest_hl7_oru_to_patient(parsed, actor_role=user.role)
                        st.success(f"Committed to {out['uhid']}: {', '.join(out['applied'])}")
                    except Exception as exc:
                        st.error(str(exc))
            else:
                c_col.caption("HL7 chart commit requires L4 Consultant Nephrologist clearance.")

            if parsed.observations:
                obs_rows = [
                    {
                        "Set": o.set_id,
                        "Code": o.code,
                        "Observation": o.label,
                        "Value": f"{o.value_raw} {o.unit}".strip(),
                        "Reference": o.reference_range,
                        "Flag": o.abnormal_flag or "N",
                        "Target": o.mapped_target or "Unmapped",
                    }
                    for o in parsed.observations
                ]
                render_clinical_table(obs_rows)

            ack_str = build_hl7_ack(parsed, "AA" if parsed.valid else "AE")
            st.download_button("Download HL7 ACK (.hl7)", data=ack_str.encode("utf-8"), file_name="ack_r01.hl7", mime="text/plain")

    with tab_fhir:
        if patient is None:
            st.info("Select an authorized clinical patient chart to generate FHIR R4 Bundle.")
        else:
            bundle = build_fhir_r4_bundle(patient)
            valid, issues = validate_fhir_bundle_structure(bundle)
            c1, c2 = st.columns([2.2, 1.0])
            if valid:
                c1.success(f"Valid FHIR R4 Bundle ({len(bundle['entry'])} resources)")
            else:
                c1.error(f"FHIR issues: {issues}")
            c2.download_button(
                "Download FHIR R4 Bundle",
                data=json.dumps(bundle, indent=2).encode("utf-8"),
                file_name=f"{patient.uhid}_fhir_r4_bundle.json",
                mime="application/json",
                width="stretch",
            )
            res_rows = [
                {
                    "Resource": item["resource"]["resourceType"],
                    "ID": item["resource"]["id"],
                    "Summary": (
                        item["resource"].get("code", {}).get("coding", [{}])[0].get("display")
                        or item["resource"].get("medicationCodeableConcept", {}).get("text")
                        or item["resource"].get("status")
                        or item["resource"].get("gender")
                        or "—"
                    ),
                }
                for item in bundle["entry"]
            ]
            render_clinical_table(res_rows)

    with tab_abdm:
        if patient is None:
            st.info("Quality governance roles do not inspect identified ABDM consent objects.")
        else:
            left, right = st.columns(2)
            with left:
                with st.container(border=True):
                    st.markdown("#### ABDM HIU Consent Request")
                    consent_obj = build_abdm_consent_preview(patient)
                    st.caption(consent_obj["mode"])
                    consent = consent_obj["consent"]
                    render_clinical_table(
                        [
                            {"Field": "Request ID", "Value": consent_obj["requestId"]},
                            {"Field": "Purpose", "Value": f"{consent['purpose']['text']} ({consent['purpose']['code']})"},
                            {"Field": "Patient ABHA", "Value": consent["patient"]["id"]},
                            {"Field": "HI Types", "Value": ", ".join(consent["hiTypes"])},
                            {"Field": "Access Mode", "Value": consent["permission"]["accessMode"]},
                        ]
                    )
                    st.download_button(
                        "Export Consent Packet",
                        data=json.dumps(consent_obj, indent=2).encode("utf-8"),
                        file_name=f"{patient.uhid}_abdm_consent.json",
                        mime="application/json",
                    )

            with right:
                with st.container(border=True):
                    st.markdown("#### n8n Escalation Trigger")
                    event_name = st.selectbox(
                        "Event",
                        ["kdigo_stage_escalation_check", "nephrotoxin_pharmacist_alert", "post_aki_90d_reminder"],
                        label_visibility="collapsed",
                    )
                    pkt = build_n8n_event_payload(patient, event_name=event_name)
                    payload = pkt["payload"]
                    render_clinical_table(
                        [
                            {"Property": "Endpoint", "Value": pkt["target_url"]},
                            {"Property": "Mode", "Value": pkt["headers"]["X-RenalCare-Mode"]},
                            {"Property": "Event", "Value": payload["event"]},
                            {"Property": "Patient / Bed", "Value": f"{payload['uhid']} ({payload['bed']})"},
                            {"Property": "KDIGO Summary", "Value": payload["kdigo_label"]},
                        ]
                    )
                    if st.button("Dispatch n8n Webhook", type="primary", icon=":material/bolt:", width="stretch"):
                        res = dispatch_n8n_webhook_if_configured(patient, event_name=event_name)
                        if res["dispatched"]:
                            st.success(res["status"])
                        else:
                            st.warning(f"{res['status']}: {res['detail']}")

    with tab_cfg:
        cfg = AppConfig.load()
        mllp_col, env_col = st.columns([1.0, 1.35])

        with mllp_col:
            with st.container(border=True):
                st.markdown("#### Bedside HL7 MLLP TCP Gateway")
                m_stat = get_mllp_status()
                if m_stat["active"]:
                    st.success(f"MLLP Active on `{m_stat['endpoint']}`")
                else:
                    st.info("MLLP TCP Gateway Stopped")

                b1, b2, b3 = st.columns(3)
                if b1.button("Start MLLP", type="primary", width="stretch"):
                    ep = start_mllp_gateway(cfg.hl7_mllp_host, cfg.hl7_mllp_port)
                    st.success(f"Listening on {ep[0]}:{ep[1]}")
                    st.rerun()
                if b2.button("Stop MLLP", width="stretch"):
                    stop_mllp_gateway()
                    st.rerun()
                if b3.button("Test Loopback", width="stretch"):
                    try:
                        ep = start_mllp_gateway(cfg.hl7_mllp_host, cfg.hl7_mllp_port)
                        _, s_bytes = load_demo_asset_bytes("data/demo/sample_hl7_oru.txt")
                        ack = send_hl7_over_mllp(ep[0], ep[1], s_bytes.decode("utf-8"))
                        st.session_state["mllp_last_ack"] = ack
                    except Exception as exc:
                        st.error(str(exc))

                if st.session_state.get("mllp_last_ack"):
                    st.success("MLLP TCP ACK received successfully.")

                st.divider()
                st.markdown("#### Local Port Diagnostics")
                probes = probe_local_services()
                probe_rows = [
                    {
                        "Service": name,
                        "Endpoint": info["endpoint"],
                        "Status": "Reachable" if info["reachable"] else "Offline",
                    }
                    for name, info in probes.items()
                ]
                render_clinical_table(probe_rows)

                wf_path = Path("integrations/n8n_renalcare_workflow.json")
                if wf_path.exists():
                    st.markdown("<div style='height:0.45rem;'></div>", unsafe_allow_html=True)
                    st.download_button(
                        "Download n8n Workflow Template",
                        data=wf_path.read_bytes(),
                        file_name="n8n_renalcare_workflow.json",
                        mime="application/json",
                        width="stretch",
                    )

        with env_col:
            with st.container(border=True):
                st.markdown("#### Integration Configuration")
                with st.form("integration_env_form"):
                    vlm_url = st.text_input("Cloud / Local VLM URL", value=cfg.cloud_vlm_base_url, placeholder="http://127.0.0.1:1234/v1")
                    vlm_key = st.text_input("VLM API Key", value=cfg.cloud_vlm_api_key, type="password")
                    vlm_mod = st.text_input("VLM Model", value=cfg.cloud_vlm_model)
                    n8n_url = st.text_input("n8n Webhook URL", value=cfg.n8n_webhook_url, placeholder="http://127.0.0.1:5678/webhook/renalcare-escalation")
                    n8n_sec = st.text_input("n8n HMAC Secret", value=cfg.n8n_hmac_secret, type="password")
                    abdm_url = st.text_input("ABDM Gateway URL", value=cfg.abdm_base_url, placeholder="https://dev.abdm.gov.in/gateway")
                    abdm_id = st.text_input("ABDM Client ID", value=cfg.abdm_client_id)
                    abdm_sec = st.text_input("ABDM Client Secret", value=cfg.abdm_client_secret, type="password")
                    if st.form_submit_button("Save Settings", type="primary", width="stretch"):
                        try:
                            save_env_settings(
                                {
                                    "CLOUD_VLM_BASE_URL": vlm_url,
                                    "CLOUD_VLM_API_KEY": vlm_key,
                                    "CLOUD_VLM_MODEL": vlm_mod,
                                    "N8N_WEBHOOK_URL": n8n_url,
                                    "N8N_WEBHOOK_HMAC_SECRET": n8n_sec,
                                    "ABDM_BASE_URL": abdm_url,
                                    "ABDM_CLIENT_ID": abdm_id,
                                    "ABDM_CLIENT_SECRET": abdm_sec,
                                }
                            )
                            st.success("Saved settings and reloaded runtime configuration.")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))


if __name__ == "__main__":
    main()
