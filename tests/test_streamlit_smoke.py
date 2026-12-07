"""Headless Streamlit AppTest verification covering RBAC isolation, Light/Dark modes, and all 8 pages."""

from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

from services.patient_service import get_patient, list_audit_events

ROOT = Path(__file__).resolve().parent.parent

CLINICAL_PAGES = [
    ("app.py", "dr_mehta"),
    ("pages/01_ICU_Kidney_Board.py", "dr_mehta"),
    ("pages/02_Patient_Renal_Chart.py", "dr_mehta"),
    ("pages/03_RRT_and_Drug_Guardrails.py", "pharm_verma"),
    ("pages/04_OCR_and_Agent_Intake.py", "dr_mehta"),
    ("pages/05_Post_AKI_CKD_and_Transplant.py", "dr_mehta"),
    ("pages/06_Interoperability_and_n8n.py", "dev_admin"),
    ("pages/07_Reports_and_NABH_Audit.py", "nabh_rao"),
]


def test_unauthenticated_renders_login_portal():
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at.run()
    assert not at.exception
    assert any("Sign in" in b.label for b in at.button)
    joined_md = "\n".join(m.value for m in at.markdown)
    assert "Dr. Kumar Digvijay" in joined_md
    assert "Dr. Tapas Kumar Sahoo" in joined_md
    assert "Shubham Jha" in joined_md


@pytest.mark.parametrize("rel_path,username", CLINICAL_PAGES)
def test_authenticated_page_renders_in_dark_and_light(rel_path: str, username: str):
    for theme in ("Dark", "Light"):
        at = AppTest.from_file(str(ROOT / rel_path), default_timeout=30)
        at.session_state["auth_username"] = username
        at.session_state["ui_theme"] = theme
        at.run()
        assert not at.exception, f"Exception in {rel_path} ({theme} mode): {at.exception}"


def test_rbac_blocks_nurse_from_nabh_audit():
    at = AppTest.from_file(str(ROOT / "pages/07_Reports_and_NABH_Audit.py"), default_timeout=25)
    at.session_state["auth_username"] = "rn_priya_micu"
    at.run()
    assert not at.exception
    assert any("Access Restricted" in m.value for m in at.markdown)
    assert any(a.action_type == "RBAC_ACCESS_DENIED" for a in list_audit_events(limit=10))


def test_sicu_resident_interactive_scr_and_department_scope():
    at = AppTest.from_file(str(ROOT / "pages/02_Patient_Renal_Chart.py"), default_timeout=25)
    at.session_state["auth_username"] = "dr_nair_sicu"
    # Deliberately inject an out-of-department MICU UHID; guard must reject it cleanly back to SICU!
    at.session_state["selected_uhid"] = "MIMIC-10004235"
    at.run()
    assert not at.exception
    assert at.session_state["selected_uhid"] in ("MIMIC-10025612", "MIMIC-10040025", "MIMIC-10018081", "MIMIC-10027602")

    # Verify on-page Patient Search + Dropdown lives on Patient Chart (NOT in sidebar)
    assert not any("Active Patient" in sb.label for sb in at.selectbox)
    chart_search = [ti for ti in at.text_input if "Find Patient" in ti.label]
    chart_picker = [sb for sb in at.selectbox if "Select Patient Chart" in sb.label]
    assert chart_search and chart_picker
    chart_search[0].input("10018081").run()
    assert not at.exception
    assert at.session_state["selected_uhid"] == "MIMIC-10018081"

    target_uhid = at.session_state["selected_uhid"]
    before = len(get_patient(target_uhid).scr_series)
    scr_buttons = [b for b in at.button if b.label == "Record SCr Value"]
    assert scr_buttons
    scr_buttons[0].click().run()
    assert not at.exception
    assert len(get_patient(target_uhid).scr_series) == before + 1


def test_dashboard_admission_and_read_visibility_by_role():
    # MICU Nurse CAN add patients and log bedside reads from Overview
    at_nurse = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at_nurse.session_state["auth_username"] = "rn_priya_micu"
    at_nurse.run()
    assert not at_nurse.exception
    nurse_labels = [b.label for b in at_nurse.button]
    assert "Add Patient" in nurse_labels
    assert "Log Read" in nurse_labels

    # Pharmacist CANNOT admit patients or record nurse I/O / SCr reads
    at_pharm = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at_pharm.session_state["auth_username"] = "pharm_verma"
    at_pharm.run()
    assert not at_pharm.exception
    pharm_labels = [b.label for b in at_pharm.button]
    assert "Add Patient" not in pharm_labels
    assert "Log Read" not in pharm_labels


def test_pharmacist_signoff_and_rrt_patient_search():
    at_pharm = AppTest.from_file(str(ROOT / "pages/03_RRT_and_Drug_Guardrails.py"), default_timeout=25)
    at_pharm.session_state["auth_username"] = "pharm_verma"
    at_pharm.session_state["selected_uhid"] = "MIMIC-10004235"
    at_pharm.run()
    assert not at_pharm.exception

    # Verify Patient Search filters smoothly and Chronological Tracker renders
    assert any("Chronological Therapy & Administration Tracker" in m.value for m in at_pharm.markdown)
    search_inputs = [ti for ti in at_pharm.text_input if "Find Patient" in ti.label]
    assert search_inputs
    search_inputs[0].input("10018081").run()
    assert not at_pharm.exception
    picker = [sb for sb in at_pharm.selectbox if "Select Patient to Track" in sb.label][0]
    assert any("MIMIC-10018081" in opt for opt in picker.options)
    assert at_pharm.session_state["selected_uhid"] == "MIMIC-10018081"

    # Sign off renal-risk medication right on the searched patient (MIMIC-10018081)
    sign_btns = [b for b in at_pharm.button if "Sign Off Renal Check" in b.label]
    assert sign_btns
    sign_btns[0].click().run()
    assert not at_pharm.exception
    p_searched = get_patient("MIMIC-10018081")
    assert any(m.pharmacist_checked for m in p_searched.medications if m.is_nephrotoxic_flagged)

    # Clear search filter and confirm full department list restores cleanly
    search_inputs = [ti for ti in at_pharm.text_input if "Find Patient" in ti.label]
    search_inputs[0].input("").run()
    picker_all = [sb for sb in at_pharm.selectbox if "Select Patient to Track" in sb.label][0]
    assert len(picker_all.options) == 10

    # Render a patient with multiple RRT orders (MIMIC-10029291) and ensure zero duplicate plotly_chart key error
    at_multi_rrt = AppTest.from_file(str(ROOT / "pages/03_RRT_and_Drug_Guardrails.py"), default_timeout=25)
    at_multi_rrt.session_state["auth_username"] = "dr_mehta"
    at_multi_rrt.session_state["selected_uhid"] = "MIMIC-10029291"
    at_multi_rrt.run()
    assert not at_multi_rrt.exception


def test_spatial_bed_grid_for_nurse_isolation_and_click():
    at = AppTest.from_file(str(ROOT / "pages/01_ICU_Kidney_Board.py"), default_timeout=25)
    at.session_state["auth_username"] = "rn_priya_micu"
    at.run()
    assert not at.exception
    labels = [b.label for b in at.button]
    assert "MICU-01 · Empty" in labels
    assert "MICU-04 · Inspect" in labels
    assert "SICU-02 · Inspect" not in labels
    # Clicking occupied bed opens modal cleanly without exception
    inspect_btn = [b for b in at.button if b.label == "MICU-04 · Inspect"][0]
    inspect_btn.click().run()
    assert not at.exception

    at_ocr = AppTest.from_file(str(ROOT / "pages/04_OCR_and_Agent_Intake.py"), default_timeout=25)
    at_ocr.session_state["auth_username"] = "dr_nair_sicu"
    at_ocr.run()
    assert not at_ocr.exception
    extract_btn = [b for b in at_ocr.button if "Run Quality Check" in b.label][0]
    extract_btn.click().run()
    assert not at_ocr.exception
    hitl_btn = [b for b in at_ocr.button if "Start LangGraph HITL Proposal" in b.label][0]
    hitl_btn.click().run()
    assert not at_ocr.exception
    assert any("AWAITING_HUMAN_REVIEW" in i.value for i in at_ocr.info)

    # Clinicians (even L4 Consultant) MUST be blocked from Interoperability & Dev Settings
    at_cli_interop = AppTest.from_file(str(ROOT / "pages/06_Interoperability_and_n8n.py"), default_timeout=25)
    at_cli_interop.session_state["auth_username"] = "dr_mehta"
    at_cli_interop.run()
    assert not at_cli_interop.exception
    assert any("Access Restricted" in m.value for m in at_cli_interop.markdown)

    # Clinician sidebar MUST NOT expose Interoperability nav or Dev Settings
    at_cli_home = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at_cli_home.session_state["auth_username"] = "dr_mehta"
    at_cli_home.run()
    assert not at_cli_home.exception
    assert not any(b.label == "Interoperability" for b in at_cli_home.button)

    # Developer account CAN open Interoperability & Dev Settings and validate HL7 (no patient dropdown)
    at_hl7 = AppTest.from_file(str(ROOT / "pages/06_Interoperability_and_n8n.py"), default_timeout=25)
    at_hl7.session_state["auth_username"] = "dev_admin"
    at_hl7.run()
    assert not at_hl7.exception
    assert not any("Select Patient" in sb.label or "Medical ICU" in sb.label for sb in at_hl7.selectbox)
    parse_btn = [b for b in at_hl7.button if "Parse & Validate HL7 Message" in b.label][0]
    parse_btn.click().run()
    assert not at_hl7.exception
    assert any("ORU^R01" in s.value for s in at_hl7.success)


def test_swiss_design_accessibility_and_italian_locale():
    from components.ui_helpers import kdigo_pill_html

    # WCAG non-color-only semantic status badges always include symbol + text label
    assert "◆ Stage 3 AKI" in kdigo_pill_html(3)
    assert "▲ Stage 2 AKI" in kdigo_pill_html(2)
    assert "● Stage 1 AKI" in kdigo_pill_html(1)
    assert "✓ Stable" in kdigo_pill_html(0)
    assert "○ Incomplete" in kdigo_pill_html(None)

    # Italian clinical localization mode renders cleanly without exceptions
    at_it = AppTest.from_file(str(ROOT / "app.py"), default_timeout=25)
    at_it.session_state["auth_username"] = "dr_mehta"
    at_it.session_state["ui_locale"] = "IT"
    at_it.session_state["ui_theme"] = "Light"
    at_it.run()
    assert not at_it.exception
    assert any("Quadro Clinico Generale" in m.value for m in at_it.markdown)
