"""Tests for PyMuPDF/OpenCV OCR pipeline and LangGraph HITL interrupt/resume workflow."""

import numpy as np
import cv2
import pytest

from services.agent_service import resume_ocr_intake_workflow, start_ocr_intake_workflow
from services.ocr_service import analyze_clinical_document, load_demo_asset_bytes
from services.patient_service import get_patient, list_audit_events


def test_pdf_pymupdf_extraction():
    fname, fbytes = load_demo_asset_bytes("data/demo/sample_lab_report.pdf")
    res = analyze_clinical_document(fname, fbytes, "Printed Lab Report")
    field_map = {f.field_name: f.extracted_value for f in res.extraction.fields}
    assert field_map["UHID"] == "MIMIC-10006053"
    assert float(field_map["Serum Creatinine (SCr)"]) == 2.6
    assert field_map["Potassium (K+)"] == "5.4"
    assert res.annotated_image_bytes is not None


def test_png_doctor_slip_opencv_and_drug_matching():
    fname, fbytes = load_demo_asset_bytes("data/demo/sample_doctor_slip.png")
    res = analyze_clinical_document(fname, fbytes, "Doctor Slip / Prescription")
    assert res.extraction.image_width == 920
    assert res.extraction.image_height == 620
    assert res.extraction.sharpness_score > 35.0
    assert len(res.detected_regions_xywh) >= 2
    assert any("Vancomycin" in d for d in res.extraction.matched_renal_drugs)
    assert any("NSAID" in d for d in res.extraction.matched_renal_drugs)


def test_unknown_image_never_fabricates_values():
    blank = np.full((300, 400, 3), 245, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", blank)
    assert ok
    res = analyze_clinical_document("unknown_photo.png", buf.tobytes(), "Doctor Slip / Prescription")
    assert any("Integration not configured" in w for w in res.extraction.warnings)
    for f in res.extraction.fields:
        assert "Information unavailable" in f.extracted_value


def test_unsupported_extension_raises():
    with pytest.raises(ValueError):
        analyze_clinical_document("malware.exe", b"MZ1234", "Doctor Slip / Prescription")


def test_langgraph_hitl_interrupt_and_commit_vs_reject():
    fname, fbytes = load_demo_asset_bytes("data/demo/sample_lab_report.pdf")
    analysis = analyze_clinical_document(fname, fbytes, "Printed Lab Report")

    initial_count = len(get_patient("MIMIC-10006053").scr_series)

    # 1. Start workflow -> must pause BEFORE writing anything
    paused = start_ocr_intake_workflow(analysis, fname, actor_role="ICU Resident / Intensivist")
    assert paused["status"] == "AWAITING_HUMAN_REVIEW"
    assert len(get_patient("MIMIC-10006053").scr_series) == initial_count

    # 2. Reject flow -> still zero writes + audit logged
    rej = resume_ocr_intake_workflow(
        thread_id=paused["thread_id"],
        approved=False,
        corrected_updates=paused["interrupt_payload"]["proposed_updates"],
        reviewer_role="ICU Resident / Intensivist",
        reviewer_note="Wrong patient timestamp",
    )
    assert rej["status"] == "REJECTED_NO_CHART_WRITE"
    assert len(get_patient("MIMIC-10006053").scr_series) == initial_count

    # 3. Approve flow with edited SCr -> writes cleanly + audit event
    paused2 = start_ocr_intake_workflow(analysis, fname, actor_role="ICU Resident / Intensivist")
    edited = dict(paused2["interrupt_payload"]["proposed_updates"])
    edited["scr_mg_dl"] = 2.65
    approved = resume_ocr_intake_workflow(
        thread_id=paused2["thread_id"],
        approved=True,
        corrected_updates=edited,
        reviewer_role="Consultant Nephrologist",
        reviewer_note="Confirmed via LIS",
    )
    assert approved["status"] == "COMMITTED_WITH_HITL_SIGNOFF"
    updated_scr = get_patient("MIMIC-10006053").scr_series[-1].value_mg_dl
    assert updated_scr == 2.65
    assert any(a.action_type == "OCR_HITL_COMMITTED" for a in list_audit_events(limit=10))
