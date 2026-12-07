"""Tests for PyMuPDF/OpenCV OCR pipeline, headless Pillow fallback, and LangGraph HITL workflow."""

import io

from PIL import Image
import pytest

import services.ocr_service as ocr_service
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


def _make_blank_png_bytes(width: int = 400, height: int = 300) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(245, 245, 245)).save(buf, format="PNG")
    return buf.getvalue()


def test_unknown_image_never_fabricates_values():
    res = analyze_clinical_document("unknown_photo.png", _make_blank_png_bytes(), "Doctor Slip / Prescription")
    assert any("Integration not configured" in w for w in res.extraction.warnings)
    for f in res.extraction.fields:
        assert "Information unavailable" in f.extracted_value


def test_pillow_fallback_when_opencv_unavailable(monkeypatch):
    monkeypatch.setattr(ocr_service, "cv2", None)

    pdf_name, pdf_bytes = load_demo_asset_bytes("data/demo/sample_lab_report.pdf")
    pdf_res = analyze_clinical_document(pdf_name, pdf_bytes, "Printed Lab Report")
    assert pdf_res.annotated_image_bytes is not None
    assert any(f.field_name == "UHID" and f.extracted_value == "MIMIC-10006053" for f in pdf_res.extraction.fields)

    png_name, png_bytes = load_demo_asset_bytes("data/demo/sample_doctor_slip.png")
    png_res = analyze_clinical_document(png_name, png_bytes, "Doctor Slip / Prescription")
    assert png_res.extraction.image_width == 920
    assert png_res.extraction.image_height == 620
    assert png_res.extraction.sharpness_score > 35.0
    assert len(png_res.detected_regions_xywh) >= 2
    assert "Pillow+NumPy" in png_res.extraction.engine_used
    assert any("Vancomycin" in d for d in png_res.extraction.matched_renal_drugs)

    blank_res = analyze_clinical_document("unknown_photo.png", _make_blank_png_bytes(), "Doctor Slip / Prescription")
    assert any("Integration not configured" in w for w in blank_res.extraction.warnings)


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
