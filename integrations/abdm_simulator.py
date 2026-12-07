"""ABDM consent/health-record, n8n webhook dispatcher, live port probes & MLLP gateway status."""

from __future__ import annotations

import hashlib
import hmac
import json
import socket
from datetime import datetime, timezone
from typing import Any

import httpx

from integrations.mllp_gateway import get_mllp_status
from models.schemas import PatientRecord
from services.clinical_service import evaluate_kdigo_aki
from utils.configuration import AppConfig


def _tcp_open(host: str, port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe_local_services() -> dict[str, dict[str, Any]]:
    """Run fast non-blocking TCP probes for local VLM, n8n, and HL7 MLLP runtimes."""
    cfg = AppConfig.load()
    mllp = get_mllp_status()
    return {
        "lm_studio_vlm": {"endpoint": "127.0.0.1:1234", "reachable": _tcp_open("127.0.0.1", 1234)},
        "ollama_local": {"endpoint": "127.0.0.1:11434", "reachable": _tcp_open("127.0.0.1", 11434)},
        "n8n_local": {"endpoint": "127.0.0.1:5678", "reachable": _tcp_open("127.0.0.1", 5678)},
        "hl7_mllp_tcp": {
            "endpoint": mllp["endpoint"] or f"{cfg.hl7_mllp_host}:{cfg.hl7_mllp_port}",
            "reachable": bool(mllp["active"] or _tcp_open(cfg.hl7_mllp_host, cfg.hl7_mllp_port)),
        },
    }


def get_integration_status() -> dict[str, dict[str, str]]:
    """Inspect runtime .env configuration and active TCP listeners honestly."""
    cfg = AppConfig.load()
    mllp = get_mllp_status()
    return {
        "cloud_vlm_ocr": {
            "status": "Configured" if cfg.is_cloud_vlm_configured else "Integration not configured",
            "detail": cfg.cloud_vlm_base_url if cfg.is_cloud_vlm_configured else "Configure CLOUD_VLM_BASE_URL in Settings tab (OpenAI/Qwen3-VL/LM Studio).",
        },
        "abdm_hie_cm": {
            "status": "Configured (Sandbox URL set)" if cfg.is_abdm_configured else "Integration not configured (Simulated preview only)",
            "detail": cfg.abdm_base_url if cfg.is_abdm_configured else "Requires NHA Sandbox ABDM_CLIENT_ID & ABDM_BASE_URL in Settings.",
        },
        "n8n_workflow": {
            "status": "Configured" if cfg.is_n8n_configured else "Integration not configured (Payload preview only)",
            "detail": cfg.n8n_webhook_url if cfg.is_n8n_configured else "Configure N8N_WEBHOOK_URL or launch local n8n on port 5678.",
        },
        "bedside_hl7_gateway": {
            "status": (
                f"Configured (MLLP TCP {mllp['endpoint']})"
                if mllp["active"]
                else "Integration not configured (Click Start MLLP TCP Listener in Interoperability)"
            ),
            "detail": (
                f"Active MLLP TCP server at {mllp['endpoint']} ({len(mllp['recent_messages'])} received)."
                if mllp["active"]
                else f"Paste HL7 active; start local MLLP TCP listener on {cfg.hl7_mllp_host}:{cfg.hl7_mllp_port} in Interop tab."
            ),
        },
    }


def build_abdm_consent_preview(patient: PatientRecord) -> dict[str, Any]:
    cfg = AppConfig.load()
    return {
        "mode": "ABDM CONFIGURED" if cfg.is_abdm_configured else "DEMO / SIMULATED DATA (ABDM Integration Not Configured)",
        "requestId": f"demo-abdm-req-{patient.uhid.lower()}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "consent": {
            "purpose": {"text": "Critical Care Nephrology & Longitudinal CKD Follow-Up", "code": "CAREMGT"},
            "patient": {"id": patient.abha_id or "Information unavailable — ABHA not linked"},
            "hiTypes": ["DiagnosticReport", "Prescription", "OPConsultation", "DischargeSummary"],
            "permission": {"accessMode": "VIEW", "frequency": {"unit": "HOUR", "value": 1, "repeats": 0}},
        },
    }


def build_n8n_event_payload(patient: PatientRecord, event_name: str = "kdigo_stage_escalation_check") -> dict[str, Any]:
    kdigo = evaluate_kdigo_aki(patient)
    unchecked_meds = [m.drug_name for m in patient.medications if m.is_nephrotoxic_flagged and not m.pharmacist_checked]
    body = {
        "event": event_name,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "uhid": patient.uhid,
        "unit": patient.unit,
        "bed": patient.bed_number,
        "kdigo_stage": kdigo.overall_stage,
        "kdigo_label": kdigo.status_note,
        "unchecked_nephrotoxic_meds": unchecked_meds,
        "opd_30d_due": patient.opd_30d_due,
        "opd_90d_due": patient.opd_90d_due,
        "provenance": "DEMO / SIMULATED DATA" if "DEMO" in patient.data_provenance else "CLINICAL WORKFLOW",
    }

    cfg = AppConfig.load()
    secret = cfg.n8n_hmac_secret or "demo-preview-secret-only"
    serialized = json.dumps(body, sort_keys=True)
    sig = hmac.new(secret.encode("utf-8"), serialized.encode("utf-8"), hashlib.sha256).hexdigest()

    return {
        "n8n_configured": cfg.is_n8n_configured,
        "target_url": cfg.n8n_webhook_url or "Integration not configured (preview only)",
        "headers": {
            "Content-Type": "application/json",
            "X-RenalCare-Signature": f"sha256={sig}",
            "X-RenalCare-Mode": "LIVE" if cfg.is_n8n_configured else "PREVIEW_ONLY",
        },
        "payload": body,
    }


def dispatch_n8n_webhook_if_configured(patient: PatientRecord, event_name: str = "kdigo_stage_escalation_check") -> dict[str, Any]:
    packet = build_n8n_event_payload(patient, event_name=event_name)
    if not packet["n8n_configured"]:
        return {
            "dispatched": False,
            "status": "Integration not configured",
            "detail": "Set N8N_WEBHOOK_URL in Interoperability -> Settings to dispatch webhooks.",
            "packet": packet,
        }
    try:
        is_local = "127.0.0.1" in packet["target_url"] or "localhost" in packet["target_url"]
        with httpx.Client(trust_env=not is_local, timeout=6.0) as client:
            resp = client.post(packet["target_url"], headers=packet["headers"], json=packet["payload"])
        return {
            "dispatched": True,
            "status": f"HTTP {resp.status_code}",
            "detail": resp.text[:300],
            "packet": packet,
        }
    except Exception as exc:
        return {
            "dispatched": False,
            "status": "Delivery failed",
            "detail": f"{type(exc).__name__}: {exc}",
            "packet": packet,
        }
