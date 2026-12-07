"""Developer-Only Interoperability Console, MLLP TCP Gateway & .env API Settings."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import streamlit as st

st.set_page_config(page_title="Interoperability & Dev Settings — RenalCare OS", page_icon="🔗", layout="wide")

from components.sidebar import render_shared_sidebar
from components.ui_helpers import (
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
from integrations.hl7_parser import build_hl7_ack, parse_hl7_message
from integrations.mllp_gateway import get_mllp_status, send_hl7_over_mllp, start_mllp_gateway, stop_mllp_gateway
from models.schemas import PatientRecord, SerumCreatininePoint
from services.auth_service import has_action_permission
from services.ocr_service import load_demo_asset_bytes
from utils.configuration import AppConfig, save_env_settings


def _build_protocol_sandbox_patient() -> PatientRecord:
    """Synthetic de-identified payload solely for protocol schema & webhook testing."""
    now_dt = datetime.now(timezone.utc)
    return PatientRecord(
        uhid="DEV-SANDBOX-001",
        abha_id="91-0000-0000-0001 (SANDBOX)",
        display_name="Protocol Test Fixture",
        age_years=50,
        sex="M",
        admission_weight_kg=70.0,
        unit="Medical ICU",
        bed_number="DEV-SIM",
        primary_etiology="Synthetic Integration Schema Fixture",
        admitted_at=now_dt,
        baseline_scr_mg_dl=1.0,
        scr_series=[
            SerumCreatininePoint(timestamp=now_dt, value_mg_dl=1.8, source="SANDBOX TEST FIXTURE")
        ],
        data_provenance="SYNTHETIC PROTOCOL FIXTURE",
    )


def main() -> None:
    user = require_auth_and_page("interoperability")
    if not has_action_permission(user, "manage_integrations"):
        st.error("403 · Developer integration clearance required.")
        st.stop()

    render_shared_sidebar("interoperability")
    render_page_header(
        "Interoperability & Dev Settings",
        f"API Configuration, MLLP Gateway & Protocol Sandbox · {user.role}",
        data_badge="DEVELOPER CONSOLE",
    )

    statuses = get_integration_status()
    pills = " ".join(
        f"<span class='rc-chip'>{k.replace('_', ' ').upper()}: {v['status'].split('(')[0].strip()}</span>"
        for k, v in statuses.items()
    )
    st.markdown(f"<div style='margin-bottom:0.75rem;'>{pills}</div>", unsafe_allow_html=True)

    tab_cfg, tab_proto = st.tabs(["Dev API & Gateway Settings", "Protocol Sandbox (HL7 / FHIR / n8n)"])

    with tab_cfg:
        cfg = AppConfig.load()
        env_col, mllp_col = st.columns([1.3, 1.0])

        with env_col:
            with st.container(border=True):
                st.markdown("#### API & Integration Settings (`.env`)")
                with st.form("integration_env_form"):
                    vlm_url = st.text_input("Cloud / Local VLM URL", value=cfg.cloud_vlm_base_url, placeholder="http://127.0.0.1:1234/v1")
                    vlm_key = st.text_input("VLM API Key", value=cfg.cloud_vlm_api_key, type="password")
                    vlm_mod = st.text_input("VLM Model", value=cfg.cloud_vlm_model)
                    n8n_url = st.text_input("n8n Webhook URL", value=cfg.n8n_webhook_url, placeholder="http://127.0.0.1:5678/webhook/renalcare-escalation")
                    n8n_sec = st.text_input("n8n HMAC Secret", value=cfg.n8n_hmac_secret, type="password")
                    abdm_url = st.text_input("ABDM Gateway URL", value=cfg.abdm_base_url, placeholder="https://dev.abdm.gov.in/gateway")
                    abdm_id = st.text_input("ABDM Client ID", value=cfg.abdm_client_id)
                    abdm_sec = st.text_input("ABDM Client Secret", value=cfg.abdm_client_secret, type="password")
                    c_host, c_port = st.columns(2)
                    mllp_host = c_host.text_input("HL7 MLLP Host", value=cfg.hl7_mllp_host)
                    mllp_port = c_port.text_input("HL7 MLLP Port", value=str(cfg.hl7_mllp_port))

                    if st.form_submit_button("Save Settings", type="primary", icon=":material/save:", width="stretch"):
                        try:
                            port_num = int(str(mllp_port).strip() or "2575")
                            if not (1 <= port_num <= 65535):
                                raise ValueError("HL7 MLLP Port must be between 1 and 65535.")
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
                                    "HL7_MLLP_HOST": mllp_host,
                                    "HL7_MLLP_PORT": str(port_num),
                                }
                            )
                            st.success("Saved settings and reloaded runtime configuration.")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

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

    with tab_proto:
        sandbox_pt = _build_protocol_sandbox_patient()
        hl7_col, api_col = st.columns([1.05, 1.15])

        with hl7_col:
            with st.container(border=True):
                st.markdown("#### HL7 v2 ORU^R01 Parser & ACK Validator")
                _, sample_bytes = load_demo_asset_bytes("data/demo/sample_hl7_oru.txt")
                raw_hl7 = st.text_area("HL7 Payload", value=sample_bytes.decode("utf-8"), height=145, label_visibility="collapsed")

                if st.button("Parse & Validate HL7 Message", type="primary", icon=":material/code:", width="stretch"):
                    try:
                        st.session_state["hl7_parse_result"] = parse_hl7_message(raw_hl7)
                    except Exception as exc:
                        st.error(str(exc))

                parsed = st.session_state.get("hl7_parse_result")
                if parsed is not None:
                    if parsed.valid:
                        st.success(f"Valid `{parsed.message_type}` (`{parsed.message_control_id}`)")
                    else:
                        st.error("; ".join(parsed.errors))

                    if parsed.observations:
                        obs_rows = [
                            {
                                "Set": o.set_id,
                                "Code": o.code,
                                "Observation": o.label,
                                "Value": f"{o.value_raw} {o.unit}".strip(),
                                "Target": o.mapped_target or "Unmapped",
                            }
                            for o in parsed.observations
                        ]
                        render_clinical_table(obs_rows)

                    ack_str = build_hl7_ack(parsed, "AA" if parsed.valid else "AE")
                    st.download_button(
                        "Download HL7 ACK (.hl7)",
                        data=ack_str.encode("utf-8"),
                        file_name="ack_r01.hl7",
                        mime="text/plain",
                        width="stretch",
                    )

        with api_col:
            with st.container(border=True):
                st.markdown("#### Synthetic Schema & Webhook Tester (`DEV-SANDBOX-001`)")
                bundle = build_fhir_r4_bundle(sandbox_pt)
                valid, issues = validate_fhir_bundle_structure(bundle)
                if valid:
                    st.success(f"FHIR R4 Schema Valid ({len(bundle['entry'])} test resources)")
                else:
                    st.error(f"FHIR issues: {issues}")

                consent_obj = build_abdm_consent_preview(sandbox_pt)
                event_name = st.selectbox(
                    "Webhook Event Type",
                    ["kdigo_stage_escalation_check", "nephrotoxin_pharmacist_alert", "post_aki_90d_reminder"],
                )
                pkt = build_n8n_event_payload(sandbox_pt, event_name=event_name)
                render_clinical_table(
                    [
                        {"Adapter": "FHIR R4", "Detail": f"{len(bundle['entry'])} resources validated"},
                        {"Adapter": "ABDM Consent", "Detail": consent_obj["requestId"]},
                        {"Adapter": "n8n Target", "Detail": pkt["target_url"]},
                        {"Adapter": "HMAC Header", "Detail": pkt["headers"]["X-RenalCare-Signature"][:26] + "..."},
                    ]
                )
                b_fhir, b_n8n = st.columns(2)
                b_fhir.download_button(
                    "Download Sample FHIR JSON",
                    data=json.dumps(bundle, indent=2).encode("utf-8"),
                    file_name="dev_sandbox_fhir_r4.json",
                    mime="application/json",
                    width="stretch",
                )
                if b_n8n.button("Test n8n Webhook", type="primary", icon=":material/bolt:", width="stretch"):
                    res = dispatch_n8n_webhook_if_configured(sandbox_pt, event_name=event_name)
                    if res["dispatched"]:
                        st.success(res["status"])
                    else:
                        st.warning(f"{res['status']}: {res['detail']}")


if __name__ == "__main__":
    main()
