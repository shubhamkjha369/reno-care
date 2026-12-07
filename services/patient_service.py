"""Persistent synthetic clinical store & append-only NABH 6th Ed audit log."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from models.schemas import (
    AuditEvent,
    FluidBalanceEntry,
    MedicationOrder,
    PatientRecord,
    RRTSessionOrder,
    SerumCreatininePoint,
    UrineOutputPoint,
)
from utils.configuration import PROJECT_ROOT
from utils.formatting import mask_uhid_for_log

DEMO_JSON = PROJECT_ROOT / "data" / "demo" / "clinical_records.json"
DB_PATH = PROJECT_ROOT / "data" / "demo" / "prototype_state.db"
IST = timezone(timedelta(hours=5, minutes=30))
_DB_LOCK = threading.RLock()


def _ist_now_str() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=20.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=20000")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_storage(force_reset: bool = False) -> None:
    """Initialize SQLite tables for synthetic patients, consults, and append-only audit trail."""
    with _DB_LOCK:
        conn = _connect()
        try:
            cur = conn.cursor()
            if force_reset:
                cur.execute("DROP TABLE IF EXISTS patients")
                cur.execute("DROP TABLE IF EXISTS audit_events")
                cur.execute("DROP TABLE IF EXISTS consult_requests")

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS patients (
                    uhid TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    event_id TEXT PRIMARY KEY,
                    timestamp_ist TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    action_type TEXT NOT NULL,
                    uhid_masked TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    nabh_chapter TEXT NOT NULL,
                    provenance TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS consult_requests (
                    consult_id TEXT PRIMARY KEY,
                    uhid TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    requested_by TEXT NOT NULL,
                    urgency TEXT NOT NULL,
                    clinical_summary TEXT NOT NULL,
                    status TEXT NOT NULL,
                    reviewed_by TEXT,
                    reviewed_at TEXT,
                    response_note TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS immutable_clinical_ledger (
                    ledger_id TEXT PRIMARY KEY,
                    recorded_utc TEXT NOT NULL,
                    uhid TEXT NOT NULL,
                    record_type TEXT NOT NULL,
                    actor_role TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS prevent_ledger_update
                BEFORE UPDATE ON immutable_clinical_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'Immutable clinical ledger records cannot be updated.');
                END;
                """
            )
            cur.execute(
                """
                CREATE TRIGGER IF NOT EXISTS prevent_ledger_delete
                BEFORE DELETE ON immutable_clinical_ledger
                BEGIN
                    SELECT RAISE(ABORT, 'Immutable clinical ledger records cannot be deleted.');
                END;
                """
            )

            # Upgrade legacy synthetic DEMO-UHID-* seed rows to real open-access showcase records automatically
            cur.execute("SELECT COUNT(*) FROM patients WHERE uhid LIKE 'DEMO-UHID-%'")
            if cur.fetchone()[0] > 0:
                cur.execute("DELETE FROM patients WHERE uhid LIKE 'DEMO-UHID-%'")
                cur.execute("DELETE FROM consult_requests WHERE consult_id = 'CONS-DEMO-001'")
                cur.execute("DELETE FROM audit_events WHERE event_id = 'AUD-SEED-001'")

            # Seed curated open-access patients when table has no active cohort
            cur.execute("SELECT COUNT(*) FROM patients")
            count = cur.fetchone()[0]
            if count == 0 and DEMO_JSON.exists():
                raw_list = json.loads(DEMO_JSON.read_text(encoding="utf-8"))
                for p_dict in raw_list:
                    p = PatientRecord.model_validate(p_dict)
                    cur.execute(
                        "INSERT OR IGNORE INTO patients (uhid, payload_json, updated_at) VALUES (?, ?, ?)",
                        (p.uhid, p.model_dump_json(), _ist_now_str()),
                    )

                cur.execute(
                    """
                    INSERT OR IGNORE INTO consult_requests
                    (consult_id, uhid, created_at, requested_by, urgency, clinical_summary, status)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "CONS-MIMIC-001",
                        "MIMIC-10025612",
                        "2026-12-06 11:10:00 IST",
                        "ICU Resident / Intensivist",
                        "Urgent (<2h)",
                        "Surgical ICU SCr rose from 0.9 to 1.8 mg/dL (KDIGO Stage 2) post-procedural hemorrhage; nephrology review requested.",
                        "Pending Nephrologist Review",
                    ),
                )
                cur.execute(
                    """
                    INSERT OR IGNORE INTO audit_events
                    (event_id, timestamp_ist, actor_role, action_type, uhid_masked, summary, nabh_chapter, provenance)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "AUD-SEED-001",
                        "2026-12-06 10:00:00 IST",
                        "System Seed (Open Data)",
                        "OPEN_BENCHMARK_COHORT_INITIALIZED",
                        "******5612",
                        "Initialized curated open-access showcase (PhysioNet MIMIC-IV Demo v2.2 & UCI CKD India).",
                        "CQI",
                        "OPEN CLINICAL DATA — PhysioNet MIMIC-IV Demo v2.2 & UCI CKD",
                    ),
                )
            conn.commit()
        finally:
            conn.close()


def list_patients() -> list[PatientRecord]:
    init_storage()
    conn = _connect()
    try:
        rows = conn.execute("SELECT payload_json FROM patients ORDER BY uhid").fetchall()
        return [PatientRecord.model_validate_json(r["payload_json"]) for r in rows]
    finally:
        conn.close()


def get_patient(uhid: str) -> PatientRecord | None:
    init_storage()
    conn = _connect()
    try:
        row = conn.execute("SELECT payload_json FROM patients WHERE uhid = ?", (uhid,)).fetchone()
        if not row:
            return None
        return PatientRecord.model_validate_json(row["payload_json"])
    finally:
        conn.close()


def save_patient(patient: PatientRecord) -> None:
    init_storage()
    conn = _connect()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO patients (uhid, payload_json, updated_at) VALUES (?, ?, ?)",
            (patient.uhid, patient.model_dump_json(), _ist_now_str()),
        )
        conn.commit()
    finally:
        conn.close()


def log_audit_event(
    actor_role: str,
    action_type: str,
    uhid: str,
    summary: str,
    nabh_chapter: str = "MOM / CQI",
    provenance: str = "PROTOTYPE WORKFLOW LOG",
) -> AuditEvent:
    init_storage()
    evt = AuditEvent(
        event_id=f"AUD-{uuid.uuid4().hex[:8].upper()}",
        timestamp_ist=_ist_now_str(),
        actor_role=actor_role,
        action_type=action_type,
        uhid_masked=mask_uhid_for_log(uhid),
        summary=summary,
        nabh_chapter=nabh_chapter,
        provenance=provenance,
    )
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO audit_events
            (event_id, timestamp_ist, actor_role, action_type, uhid_masked, summary, nabh_chapter, provenance)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                evt.event_id,
                evt.timestamp_ist,
                evt.actor_role,
                evt.action_type,
                evt.uhid_masked,
                evt.summary,
                evt.nabh_chapter,
                evt.provenance,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return evt


def list_audit_events(limit: int = 200) -> list[AuditEvent]:
    init_storage()
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT * FROM audit_events ORDER BY timestamp_ist DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [AuditEvent(**dict(r)) for r in rows]
    finally:
        conn.close()


def _append_immutable_ledger(uhid: str, record_type: str, actor_role: str, payload_json: str) -> str:
    lid = f"LED-{uuid.uuid4().hex[:10].upper()}"
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO immutable_clinical_ledger
            (ledger_id, recorded_utc, uhid, record_type, actor_role, payload_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (lid, datetime.now(timezone.utc).isoformat(), uhid, record_type, actor_role, payload_json),
        )
        conn.commit()
    finally:
        conn.close()
    return lid


def list_immutable_ledger(uhid: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    init_storage()
    conn = _connect()
    try:
        if uhid:
            rows = conn.execute(
                "SELECT * FROM immutable_clinical_ledger WHERE uhid = ? ORDER BY recorded_utc DESC LIMIT ?",
                (uhid, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM immutable_clinical_ledger ORDER BY recorded_utc DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def admit_new_patient(patient: PatientRecord, actor_role: str) -> PatientRecord:
    """Persist a new patient record and write an immutable admission ledger entry."""
    init_storage()
    if get_patient(patient.uhid) is not None:
        raise ValueError(f"Patient UHID '{patient.uhid}' already exists.")
    save_patient(patient)
    _append_immutable_ledger(patient.uhid, "PATIENT_ADMITTED", actor_role, patient.model_dump_json())
    log_audit_event(
        actor_role=actor_role,
        action_type="PATIENT_ADMITTED",
        uhid=patient.uhid,
        summary=f"Admitted {patient.display_name} into {patient.unit} ({patient.bed_number}).",
        nabh_chapter="COP / AAC",
        provenance=patient.data_provenance,
    )
    return patient


def add_scr_measurement(uhid: str, point: SerumCreatininePoint, actor_role: str) -> PatientRecord:
    p = get_patient(uhid)
    if p is None:
        raise ValueError(f"Patient {uhid} not found.")
    p.scr_series.append(point)
    save_patient(p)
    _append_immutable_ledger(uhid, "SCR_READ", actor_role, point.model_dump_json())
    log_audit_event(
        actor_role=actor_role,
        action_type="SCR_RECORDED",
        uhid=uhid,
        summary=f"Recorded Serum Creatinine {point.value_mg_dl} mg/dL (source: {point.source}).",
        nabh_chapter="CQI",
    )
    return p


def add_fluid_and_uo(
    uhid: str,
    entry: FluidBalanceEntry,
    uo_point: UrineOutputPoint | None,
    actor_role: str,
) -> PatientRecord:
    p = get_patient(uhid)
    if p is None:
        raise ValueError(f"Patient {uhid} not found.")
    p.fluid_entries.append(entry)
    if uo_point is not None:
        p.uo_series.append(uo_point)
    save_patient(p)
    _append_immutable_ledger(
        uhid,
        "FLUID_AND_UO_READ",
        actor_role,
        json.dumps({"fluid": entry.model_dump(mode="json"), "uo": uo_point.model_dump(mode="json") if uo_point else None}),
    )
    log_audit_event(
        actor_role=actor_role,
        action_type="FLUID_BALANCE_LOGGED",
        uhid=uhid,
        summary=f"Logged IV={entry.intake_iv_ml}mL, UO={entry.output_urine_ml}mL, UF={entry.output_uf_ml}mL.",
        nabh_chapter="CQI",
    )
    return p


def add_rrt_order(uhid: str, order: RRTSessionOrder, actor_role: str) -> PatientRecord:
    p = get_patient(uhid)
    if p is None:
        raise ValueError(f"Patient {uhid} not found.")
    p.rrt_orders.append(order)
    save_patient(p)
    log_audit_event(
        actor_role=actor_role,
        action_type="RRT_ORDER_LOGGED",
        uhid=uhid,
        summary=f"Logged {order.modality} order ({order.anticoagulation}; access {order.access_site}).",
        nabh_chapter="CQI",
    )
    return p


def sign_off_medication(uhid: str, med_id: str, actor_role: str, note: str) -> PatientRecord:
    p = get_patient(uhid)
    if p is None:
        raise ValueError(f"Patient {uhid} not found.")
    updated = False
    for m in p.medications:
        if m.med_id == med_id:
            m.pharmacist_checked = True
            m.checked_by = actor_role
            m.checked_at = datetime.now(IST)
            m.review_note = note
            updated = True
            break
    if not updated:
        raise ValueError(f"Medication {med_id} not found.")
    save_patient(p)
    log_audit_event(
        actor_role=actor_role,
        action_type="MEDICATION_RENAL_CHECK",
        uhid=uhid,
        summary=f"Signed renal dosing check on {med_id}: {note}",
        nabh_chapter="MOM",
    )
    return p


def add_medication_order(uhid: str, med: MedicationOrder, actor_role: str) -> PatientRecord:
    p = get_patient(uhid)
    if p is None:
        raise ValueError(f"Patient {uhid} not found.")
    p.medications.append(med)
    save_patient(p)
    log_audit_event(
        actor_role=actor_role,
        action_type="MEDICATION_ADDED_HITL",
        uhid=uhid,
        summary=f"Confirmed medication {med.drug_name} {med.dose} {med.route} {med.frequency}.",
        nabh_chapter="MOM",
    )
    return p


def remove_medication_order(
    uhid: str,
    med_id: str,
    actor_role: str,
    reason: str = "Discontinued / held per renal review",
) -> PatientRecord:
    """Discontinue/remove a medication order while archiving the action in the immutable ledger."""
    init_storage()
    clean_reason = reason.strip() or "Discontinued / held per renal review"
    with _DB_LOCK:
        p = get_patient(uhid)
        if p is None:
            raise ValueError(f"Patient {uhid} not found.")
        target_idx = next((i for i, m in enumerate(p.medications) if m.med_id == med_id), None)
        if target_idx is None:
            raise ValueError(f"Medication {med_id} not found.")
        removed = p.medications.pop(target_idx)
        save_patient(p)
        _append_immutable_ledger(
            uhid,
            "MEDICATION_REMOVED",
            actor_role,
            json.dumps({"reason": clean_reason, "removed_medication": removed.model_dump(mode="json")}),
        )
        log_audit_event(
            actor_role=actor_role,
            action_type="MEDICATION_DISCONTINUED",
            uhid=uhid,
            summary=f"Removed medication {removed.drug_name} ({removed.med_id}). Reason: {clean_reason}",
            nabh_chapter="MOM",
        )
        return p


def list_consults() -> list[dict[str, Any]]:
    init_storage()
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM consult_requests ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_consult(uhid: str, requested_by: str, urgency: str, clinical_summary: str) -> str:
    init_storage()
    cid = f"CONS-{uuid.uuid4().hex[:6].upper()}"
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO consult_requests
            (consult_id, uhid, created_at, requested_by, urgency, clinical_summary, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, uhid, _ist_now_str(), requested_by, urgency, clinical_summary, "Pending Nephrologist Review"),
        )
        conn.commit()
    finally:
        conn.close()
    log_audit_event(
        actor_role=requested_by,
        action_type="NEPHROLOGY_CONSULT_CREATED",
        uhid=uhid,
        summary=f"Consult {cid} ({urgency}): {clinical_summary}",
        nabh_chapter="CQI",
    )
    return cid


def resolve_consult(consult_id: str, uhid: str, reviewed_by: str, response_note: str) -> None:
    init_storage()
    conn = _connect()
    try:
        conn.execute(
            """
            UPDATE consult_requests
            SET status = ?, reviewed_by = ?, reviewed_at = ?, response_note = ?
            WHERE consult_id = ?
            """,
            ("Reviewed & Signed", reviewed_by, _ist_now_str(), response_note, consult_id),
        )
        conn.commit()
    finally:
        conn.close()
    log_audit_event(
        actor_role=reviewed_by,
        action_type="NEPHROLOGY_CONSULT_REVIEWED",
        uhid=uhid,
        summary=f"Reviewed consult {consult_id}: {response_note}",
        nabh_chapter="CQI",
    )


HOSPITAL_WARD_REGISTRY: list[dict[str, Any]] = [
    {
        "ward_id": "Ward W1",
        "unit": "Medical ICU",
        "floor": "Floor 3 · North Wing",
        "beds": [f"MICU-{i:02d}" for i in range(1, 9)],
    },
    {
        "ward_id": "Ward W2",
        "unit": "Surgical ICU",
        "floor": "Floor 3 · East Wing",
        "beds": [f"SICU-{i:02d}" for i in range(1, 7)],
    },
    {
        "ward_id": "Ward W3",
        "unit": "Transplant ICU",
        "floor": "Floor 4 · Sterile Wing",
        "beds": [f"TICU-{i:02d}" for i in range(1, 5)],
    },
    {
        "ward_id": "Ward W4",
        "unit": "Nephrology OPD",
        "floor": "Ground · Ambulatory Wing",
        "beds": [f"OPD-CKD-{i:02d}" for i in range(1, 5)],
    },
]


def get_ward_bed_map(
    patients: list[PatientRecord],
    allowed_units: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build deterministic spatial hospital ward/bed map merging occupied patients and empty bays."""
    by_unit_bed: dict[tuple[str, str], PatientRecord] = {}
    for p in patients:
        by_unit_bed[(p.unit, p.bed_number.strip().upper())] = p

    allowed_set = set(allowed_units) if allowed_units else None
    wards_out: list[dict[str, Any]] = []

    for ward in HOSPITAL_WARD_REGISTRY:
        unit_name = ward["unit"]
        if allowed_set is not None and unit_name not in allowed_set:
            continue

        slots: list[dict[str, Any]] = []
        seen_beds: set[str] = set()

        for bed_code in ward["beds"]:
            key_bed = bed_code.upper()
            seen_beds.add(key_bed)
            occ = by_unit_bed.get((unit_name, key_bed))
            slots.append(
                {
                    "bed_id": bed_code,
                    "ward_id": ward["ward_id"],
                    "unit": unit_name,
                    "floor": ward["floor"],
                    "status": "In Use" if occ is not None else "Empty",
                    "patient": occ,
                }
            )

        # Include any newly admitted custom bed numbers assigned to this unit
        for (p_unit, p_bed_up), occ in sorted(by_unit_bed.items()):
            if p_unit == unit_name and p_bed_up not in seen_beds:
                seen_beds.add(p_bed_up)
                slots.append(
                    {
                        "bed_id": occ.bed_number,
                        "ward_id": ward["ward_id"],
                        "unit": unit_name,
                        "floor": ward["floor"],
                        "status": "In Use",
                        "patient": occ,
                    }
                )

        in_use_count = sum(1 for s in slots if s["status"] == "In Use")
        wards_out.append(
            {
                "ward_id": ward["ward_id"],
                "unit": unit_name,
                "floor": ward["floor"],
                "total_beds": len(slots),
                "in_use": in_use_count,
                "empty": len(slots) - in_use_count,
                "slots": slots,
            }
        )

    return wards_out


def transfer_patient_bed(
    uhid: str,
    target_unit: str,
    target_bed: str,
    actor_role: str,
    transfer_note: str = "",
) -> PatientRecord:
    """Transfer an admitted patient to a vacant bed/ward while appending to the immutable ledger."""
    init_storage()
    clean_bed = target_bed.strip()
    if not clean_bed:
        raise ValueError("Target bed identifier cannot be empty.")

    valid_units = {w["unit"] for w in HOSPITAL_WARD_REGISTRY}
    if target_unit not in valid_units:
        raise ValueError(f"Unknown destination ward unit '{target_unit}'.")

    with _DB_LOCK:
        patient = get_patient(uhid)
        if patient is None:
            raise ValueError(f"Patient {uhid} not found.")

        old_unit = patient.unit
        old_bed = patient.bed_number
        if old_unit == target_unit and old_bed.strip().upper() == clean_bed.upper():
            raise ValueError(f"Patient {uhid} is already assigned to {target_unit} ({clean_bed}).")

        for existing in list_patients():
            if existing.uhid != uhid and existing.unit == target_unit and existing.bed_number.strip().upper() == clean_bed.upper():
                raise ValueError(f"Destination bed {clean_bed} in {target_unit} is already occupied by {existing.uhid}.")

        patient.unit = target_unit  # type: ignore[assignment]
        patient.bed_number = clean_bed
        if target_unit == "Nephrology OPD":
            patient.is_discharged_aki_survivor = True

        save_patient(patient)
        _append_immutable_ledger(
            uhid,
            "PATIENT_BED_TRANSFERRED",
            actor_role,
            json.dumps(
                {
                    "from_unit": old_unit,
                    "from_bed": old_bed,
                    "to_unit": target_unit,
                    "to_bed": clean_bed,
                    "note": transfer_note.strip() or "Ward transfer",
                }
            ),
        )
        log_audit_event(
            actor_role=actor_role,
            action_type="BED_TRANSFER",
            uhid=uhid,
            summary=f"Transferred from {old_unit} ({old_bed}) to {target_unit} ({clean_bed}). {transfer_note.strip()}".strip(),
            nabh_chapter="AAC / COP",
        )
        return patient


def discharge_or_remove_from_bed(
    uhid: str,
    actor_role: str,
    reason: str = "Clinical discharge / bed vacated",
) -> str:
    """Remove an active patient assignment from a bed while preserving an immutable ledger archive."""
    init_storage()
    clean_reason = reason.strip() or "Clinical discharge / bed vacated"
    with _DB_LOCK:
        patient = get_patient(uhid)
        if patient is None:
            raise ValueError(f"Patient {uhid} not found.")

        old_unit = patient.unit
        old_bed = patient.bed_number
        _append_immutable_ledger(
            uhid,
            "BED_VACATED_DISCHARGED",
            actor_role,
            json.dumps(
                {
                    "uhid": uhid,
                    "vacated_unit": old_unit,
                    "vacated_bed": old_bed,
                    "reason": clean_reason,
                    "final_snapshot": patient.model_dump(mode="json"),
                }
            ),
        )

        conn = _connect()
        try:
            conn.execute("DELETE FROM patients WHERE uhid = ?", (uhid,))
            conn.commit()
        finally:
            conn.close()

        log_audit_event(
            actor_role=actor_role,
            action_type="BED_VACATED",
            uhid=uhid,
            summary=f"Removed from {old_unit} ({old_bed}). Reason: {clean_reason}",
            nabh_chapter="AAC / COP",
        )
        return f"Vacated {old_bed} ({old_unit}) for {uhid}."
