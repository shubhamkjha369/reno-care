"""Tests for PBKDF2 RBAC clearance, department isolation, immutable SQLite triggers, and HL7 MLLP."""

from datetime import datetime, timezone
import sqlite3
import uuid
import pytest

from integrations.abdm_simulator import get_integration_status
from integrations.mllp_gateway import get_mllp_status, send_hl7_over_mllp, start_mllp_gateway, stop_mllp_gateway
from models.schemas import MedicationOrder, PatientRecord, SerumCreatininePoint
from services.auth_service import (
    authenticate_user,
    can_access_patient,
    filter_patients_for_user,
    get_account_by_username,
    has_action_permission,
    has_page_access,
)
from services.ocr_service import load_demo_asset_bytes
import services.patient_service as ps
from services.patient_service import (
    add_medication_order,
    admit_new_patient,
    discharge_or_remove_from_bed,
    get_patient,
    get_ward_bed_map,
    list_immutable_ledger,
    list_patients,
    remove_medication_order,
    transfer_patient_bed,
)


def test_rbac_pin_auth_and_rejection():
    u = authenticate_user("rn_priya_micu", "2222")
    assert u is not None
    assert u.role == "ICU Nurse"
    assert u.clearance_level == "L2"

    assert authenticate_user("rn_priya_micu", "9999") is None
    assert authenticate_user("unknown_user", "0000") is None


def test_department_isolation_and_action_permissions():
    all_pts = list_patients()

    # MICU Nurse strictly sees Medical ICU ONLY and CAN admit patients + log reads
    nurse = get_account_by_username("rn_priya_micu")
    nurse_pts = filter_patients_for_user(all_pts, nurse)
    assert nurse_pts and all(p.unit == "Medical ICU" for p in nurse_pts)
    assert not has_page_access(nurse, "nabh_audit")
    assert not has_page_access(nurse, "rrt_drugs")
    assert has_action_permission(nurse, "admit_patient")
    assert has_action_permission(nurse, "log_nurse_io")
    assert not has_action_permission(nurse, "pharmacist_sign_off")

    # SICU Resident strictly sees Surgical ICU ONLY
    sicu = get_account_by_username("dr_nair_sicu")
    sicu_pts = filter_patients_for_user(all_pts, sicu)
    assert sicu_pts and all(p.unit == "Surgical ICU" for p in sicu_pts)
    assert has_action_permission(sicu, "admit_patient")
    assert not has_action_permission(sicu, "resolve_consult")

    # Transplant Coordinator strictly sees Transplant ICU ONLY and CANNOT admit ICU patients or log nurse reads
    tx_coord = get_account_by_username("coord_kapoor")
    tx_pts = filter_patients_for_user(all_pts, tx_coord)
    assert len(tx_pts) == 2 and all(p.unit == "Transplant ICU" for p in tx_pts)
    assert not has_action_permission(tx_coord, "admit_patient")
    assert not has_action_permission(tx_coord, "update_opd")

    # Clinical Pharmacist ONLY signs off renal drugs
    pharm = get_account_by_username("pharm_verma")
    assert has_action_permission(pharm, "pharmacist_sign_off")
    assert not has_action_permission(pharm, "admit_patient")
    assert not has_action_permission(pharm, "order_rrt")

    # NABH Quality Lead blocked from identified bedside charts and patient admission
    nabh = get_account_by_username("nabh_rao")
    assert has_page_access(nabh, "nabh_audit")
    assert not has_page_access(nabh, "patient_chart")
    assert not has_action_permission(nabh, "admit_patient")
    assert not can_access_patient(nabh, all_pts[0])

    # Developer ONLY sees Interoperability & Dev Settings (no ward patients, no clinical modules)
    dev = get_account_by_username("dev_admin")
    assert dev is not None and dev.role == "Developer / System Admin"
    assert has_page_access(dev, "interoperability")
    assert has_action_permission(dev, "manage_integrations")
    assert not has_page_access(dev, "overview")
    assert not has_page_access(dev, "patient_chart")
    assert filter_patients_for_user(all_pts, dev) == []
    assert not can_access_patient(dev, all_pts[0])

    # Clinical / Quality accounts CANNOT access Interoperability or Dev API settings
    for uname in ("dr_mehta", "dr_nair_sicu", "rn_priya_micu", "pharm_verma", "coord_kapoor", "nabh_rao"):
        acct = get_account_by_username(uname)
        assert acct is not None
        assert not has_page_access(acct, "interoperability")
        assert not has_action_permission(acct, "manage_integrations")


def test_admit_patient_and_immutable_sqlite_triggers():
    now_dt = datetime.now(timezone.utc)
    unique_uhid = f"HOSP-UHID-{uuid.uuid4().hex[:6].upper()}"
    new_pt = PatientRecord(
        uhid=unique_uhid,
        display_name="Ward Admission (55M)",
        age_years=55,
        sex="M",
        admission_weight_kg=71.0,
        unit="Medical ICU",
        bed_number="MICU-09",
        primary_etiology="Acute Sepsis Evaluation",
        admitted_at=now_dt,
        scr_series=[SerumCreatininePoint(timestamp=now_dt, value_mg_dl=1.35, source="Admission Read (ICU Nurse)")],
    )
    admit_new_patient(new_pt, actor_role="ICU Nurse")

    # Duplicate admission must be rejected cleanly
    with pytest.raises(ValueError, match="already exists"):
        admit_new_patient(new_pt, actor_role="ICU Nurse")

    ledger = list_immutable_ledger(unique_uhid)
    assert len(ledger) == 1
    assert ledger[0]["record_type"] == "PATIENT_ADMITTED"

    # SQLite BEFORE UPDATE / BEFORE DELETE triggers must abort tampering!
    conn = sqlite3.connect(str(ps.DB_PATH))
    try:
        with pytest.raises(sqlite3.DatabaseError, match="Immutable clinical ledger"):
            conn.execute("UPDATE immutable_clinical_ledger SET actor_role = 'TAMPERED' WHERE ledger_id = ?", (ledger[0]["ledger_id"],))
        with pytest.raises(sqlite3.DatabaseError, match="Immutable clinical ledger"):
            conn.execute("DELETE FROM immutable_clinical_ledger WHERE ledger_id = ?", (ledger[0]["ledger_id"],))
    finally:
        conn.close()


def test_real_hl7_mllp_tcp_loopback():
    try:
        host, port = start_mllp_gateway("127.0.0.1", 0)
        status_on = get_integration_status()
        assert "MLLP TCP" in status_on["bedside_hl7_gateway"]["status"]

        _, sample = load_demo_asset_bytes("data/demo/sample_hl7_oru.txt")
        ack = send_hl7_over_mllp(host, port, sample.decode("utf-8"))
        assert "MSA|AA|MSG1001" in ack
        assert len(get_mllp_status()["recent_messages"]) >= 1
    finally:
        stop_mllp_gateway()


def test_spatial_ward_bed_map_department_scoping():
    all_pts = list_patients()
    # Hospital-wide view shows all 4 wards with occupied + empty beds cleanly separated
    all_wards = get_ward_bed_map(all_pts)
    assert len(all_wards) == 4
    total = sum(w["total_beds"] for w in all_wards)
    in_use = sum(w["in_use"] for w in all_wards)
    empty = sum(w["empty"] for w in all_wards)
    assert total >= 22
    assert in_use == len(all_pts)
    assert empty == total - in_use

    # Medical ICU Nurse sees Ward W1 ONLY (8 bays: 4 In Use, 4 Empty)
    micu_nurse = get_account_by_username("rn_priya_micu")
    micu_wards = get_ward_bed_map(filter_patients_for_user(all_pts, micu_nurse), allowed_units=micu_nurse.allowed_units)
    assert len(micu_wards) == 1
    assert micu_wards[0]["ward_id"] == "Ward W1"
    assert micu_wards[0]["in_use"] == 4
    assert micu_wards[0]["empty"] == 4


def test_bed_transfer_and_vacate_preserves_immutable_ledger():
    now_dt = datetime.now(timezone.utc)
    uhid = f"XFER-UHID-{uuid.uuid4().hex[:6].upper()}"
    pt = PatientRecord(
        uhid=uhid,
        display_name="Transfer Candidate (61F)",
        age_years=61,
        sex="F",
        admission_weight_kg=64.0,
        unit="Medical ICU",
        bed_number="MICU-01",
        primary_etiology="Post-sepsis renal surveillance",
        admitted_at=now_dt,
        scr_series=[SerumCreatininePoint(timestamp=now_dt, value_mg_dl=1.4, source="Ward Admission")],
    )
    admit_new_patient(pt, actor_role="ICU Nurse")

    # Cannot transfer into an occupied bay
    with pytest.raises(ValueError, match="already occupied"):
        transfer_patient_bed(uhid, "Medical ICU", "MICU-04", actor_role="Consultant Nephrologist")

    # Valid cross-ward transfer into empty bay SICU-01
    moved = transfer_patient_bed(uhid, "Surgical ICU", "SICU-01", actor_role="Consultant Nephrologist", transfer_note="Surgical consult")
    assert moved.unit == "Surgical ICU"
    assert moved.bed_number == "SICU-01"

    # Vacate / remove patient from SICU-01 -> bed becomes available while ledger preserves full history
    discharge_or_remove_from_bed(uhid, actor_role="Consultant Nephrologist", reason="Discharged home")
    assert get_patient(uhid) is None

    ledger_types = {row["record_type"] for row in list_immutable_ledger(uhid)}
    assert {"PATIENT_ADMITTED", "PATIENT_BED_TRANSFERRED", "BED_VACATED_DISCHARGED"}.issubset(ledger_types)


def test_add_and_remove_medication_preserves_immutable_ledger():
    pt = get_patient("MIMIC-10018081")
    assert pt is not None
    med_id = f"MED-{uuid.uuid4().hex[:6].upper()}"
    new_med = MedicationOrder(
        med_id=med_id,
        drug_name="Ketorolac",
        dose="15 mg",
        route="IV",
        frequency="STAT",
        started_at=datetime.now(timezone.utc),
        is_nephrotoxic_flagged=True,
        pharmacist_checked=False,
    )
    added = add_medication_order(pt.uhid, new_med, actor_role="ICU Resident / Intensivist")
    assert any(m.med_id == med_id for m in added.medications)

    updated = remove_medication_order(pt.uhid, med_id, actor_role="Clinical Pharmacist", reason="Contraindicated NSAID in AKI")
    assert all(m.med_id != med_id for m in updated.medications)

    with pytest.raises(ValueError, match="not found"):
        remove_medication_order(pt.uhid, med_id, actor_role="Clinical Pharmacist")

    ledger_types = {row["record_type"] for row in list_immutable_ledger(pt.uhid)}
    assert "MEDICATION_REMOVED" in ledger_types
