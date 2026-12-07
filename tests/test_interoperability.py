"""Tests for HL7 v2 ORU^R01 parsing, FHIR R4 Bundle generation, ABDM/n8n previews & FastAPI routes."""

from fastapi.testclient import TestClient

from api.main import app
from integrations.abdm_simulator import build_abdm_consent_preview, build_n8n_event_payload, get_integration_status
from integrations.fhir_builder import build_fhir_r4_bundle, validate_fhir_bundle_structure
from integrations.hl7_parser import build_hl7_ack, ingest_hl7_oru_to_patient, parse_hl7_message
from services.ocr_service import load_demo_asset_bytes
from services.patient_service import get_patient, list_patients


def test_hl7_oru_parse_ack_and_ingest():
    _, hl7_bytes = load_demo_asset_bytes("data/demo/sample_hl7_oru.txt")
    res = parse_hl7_message(hl7_bytes.decode("utf-8"))
    assert res.valid is True
    assert res.message_type == "ORU^R01"
    assert res.patient_uhid == "MIMIC-10025612"
    assert len(res.observations) == 3
    assert res.observations[0].mapped_target == "scr_mg_dl"
    assert res.observations[0].numeric_value == 2.45

    ack = build_hl7_ack(res, "AA")
    assert "MSA|AA|MSG1001" in ack

    before_count = len(get_patient("MIMIC-10025612").scr_series)
    ingest_hl7_oru_to_patient(res, actor_role="ICU Resident / Intensivist")
    after_count = len(get_patient("MIMIC-10025612").scr_series)
    assert after_count == before_count + 1


def test_hl7_invalid_header():
    bad = parse_hl7_message("PID|1||NO_MSH")
    assert bad.valid is False
    assert bad.errors


def test_fhir_r4_bundle_valid_across_all_patients():
    for p in list_patients():
        bundle = build_fhir_r4_bundle(p)
        ok, issues = validate_fhir_bundle_structure(bundle)
        assert ok is True, f"FHIR issues for {p.uhid}: {issues}"


def test_integration_status_and_n8n_preview():
    st_map = get_integration_status()
    assert "Integration not configured" in st_map["abdm_hie_cm"]["status"]
    p = get_patient("MIMIC-10025612")
    consent = build_abdm_consent_preview(p)
    assert "DEMO / SIMULATED DATA" in consent["mode"]
    pkt = build_n8n_event_payload(p)
    assert pkt["headers"]["X-RenalCare-Signature"].startswith("sha256=")


def test_fastapi_endpoints():
    client = TestClient(app)
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_pts = client.get("/patients")
    assert r_pts.status_code == 200
    assert len(r_pts.json()) >= 12

    r_fhir = client.get("/patients/MIMIC-10025612/fhir")
    assert r_fhir.status_code == 200
    assert r_fhir.json()["valid_structure"] is True

    r_404 = client.get("/patients/NON-EXISTENT")
    assert r_404.status_code == 404
