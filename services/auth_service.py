"""Prototype Role-Based Access Control (RBAC) & Department Isolation service.

Note: Prototype local authentication uses PBKDF2-HMAC-SHA256 verification against synthetic
demonstration accounts. Production hospital deployments must integrate hospital SSO / OIDC / ABDM HPR.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Literal

from pydantic import BaseModel, Field

from models.schemas import ClinicalRole, PatientRecord

PageKey = Literal[
    "overview",
    "icu_board",
    "patient_chart",
    "rrt_drugs",
    "ocr_hitl",
    "ckd_transplant",
    "interoperability",
    "nabh_audit",
]

ActionKey = Literal[
    "admit_patient",
    "log_nurse_io",
    "record_scr",
    "create_consult",
    "resolve_consult",
    "order_rrt",
    "add_med",
    "pharmacist_sign_off",
    "ocr_hitl_commit",
    "update_opd",
    "update_transplant",
    "hl7_commit",
    "validate_csv",
    "export_deidentified",
    "manage_integrations",
]

UnitName = Literal["Medical ICU", "Surgical ICU", "Transplant ICU", "Nephrology OPD"]

_DEMO_SALT = b"renalcare-prototype-rbac-v1"


def _hash_pin(pin: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), _DEMO_SALT, 12000).hex()


class ClinicalUserAccount(BaseModel):
    username: str
    display_name: str
    staff_title: str
    role: ClinicalRole
    clearance_level: Literal["L2", "L3", "L4"]
    department_label: str
    allowed_units: list[UnitName]
    allowed_pages: list[PageKey]
    allowed_actions: list[ActionKey]
    identified_chart_access: bool = True
    demo_pin_hint: str
    pin_hash: str


# Simulated hospital role matrix aligned strictly to Section 3.1 responsibilities & department scope
_DEMO_ACCOUNTS: list[ClinicalUserAccount] = [
    ClinicalUserAccount(
        username="dr_mehta",
        display_name="Dr. A. Mehta",
        staff_title="Attending Nephrologist",
        role="Consultant Nephrologist",
        clearance_level="L4",
        department_label="All Renal Units & OPD",
        allowed_units=["Surgical ICU", "Medical ICU", "Transplant ICU", "Nephrology OPD"],
        allowed_pages=["overview", "icu_board", "patient_chart", "rrt_drugs", "ocr_hitl", "ckd_transplant"],
        allowed_actions=[
            "admit_patient",
            "log_nurse_io",
            "record_scr",
            "create_consult",
            "resolve_consult",
            "order_rrt",
            "add_med",
            "ocr_hitl_commit",
            "update_opd",
            "update_transplant",
        ],
        identified_chart_access=True,
        demo_pin_hint="0000",
        pin_hash=_hash_pin("0000"),
    ),
    ClinicalUserAccount(
        username="dr_nair_sicu",
        display_name="Dr. R. Nair",
        staff_title="Surgical ICU Resident",
        role="ICU Resident / Intensivist",
        clearance_level="L3",
        department_label="Surgical ICU Only",
        allowed_units=["Surgical ICU"],
        allowed_pages=["overview", "icu_board", "patient_chart", "rrt_drugs", "ocr_hitl"],
        allowed_actions=["admit_patient", "log_nurse_io", "record_scr", "create_consult", "order_rrt", "add_med", "ocr_hitl_commit"],
        identified_chart_access=True,
        demo_pin_hint="1111",
        pin_hash=_hash_pin("1111"),
    ),
    ClinicalUserAccount(
        username="rn_priya_micu",
        display_name="Sr. K. Priya (RN)",
        staff_title="MICU Bedside Nurse",
        role="ICU Nurse",
        clearance_level="L2",
        department_label="Medical ICU Only",
        allowed_units=["Medical ICU"],
        allowed_pages=["overview", "icu_board", "patient_chart"],
        allowed_actions=["admit_patient", "log_nurse_io", "create_consult"],
        identified_chart_access=True,
        demo_pin_hint="2222",
        pin_hash=_hash_pin("2222"),
    ),
    ClinicalUserAccount(
        username="pharm_verma",
        display_name="R. Verma (PharmD)",
        staff_title="Clinical Pharmacist",
        role="Clinical Pharmacist",
        clearance_level="L3",
        department_label="Inpatient ICUs (Medication Stewardship)",
        allowed_units=["Surgical ICU", "Medical ICU", "Transplant ICU"],
        allowed_pages=["overview", "patient_chart", "rrt_drugs", "ocr_hitl"],
        allowed_actions=["pharmacist_sign_off", "add_med"],
        identified_chart_access=True,
        demo_pin_hint="3333",
        pin_hash=_hash_pin("3333"),
    ),
    ClinicalUserAccount(
        username="coord_kapoor",
        display_name="S. Kapoor",
        staff_title="Transplant Coordinator",
        role="Transplant Coordinator",
        clearance_level="L3",
        department_label="Transplant ICU Only",
        allowed_units=["Transplant ICU"],
        allowed_pages=["overview", "patient_chart", "ckd_transplant"],
        allowed_actions=["update_transplant"],
        identified_chart_access=True,
        demo_pin_hint="4444",
        pin_hash=_hash_pin("4444"),
    ),
    ClinicalUserAccount(
        username="nabh_rao",
        display_name="D. Rao",
        staff_title="Hospital Quality Lead",
        role="Hospital Quality / NABH Lead",
        clearance_level="L4",
        department_label="Hospital Quality & Audit (De-Identified)",
        allowed_units=["Surgical ICU", "Medical ICU", "Transplant ICU", "Nephrology OPD"],
        allowed_pages=["overview", "nabh_audit"],
        allowed_actions=["validate_csv", "export_deidentified"],
        identified_chart_access=False,
        demo_pin_hint="5555",
        pin_hash=_hash_pin("5555"),
    ),
    ClinicalUserAccount(
        username="dev_admin",
        display_name="DevOps / Platform",
        staff_title="Platform Developer",
        role="Developer / System Admin",
        clearance_level="L4",
        department_label="System Integrations & APIs",
        allowed_units=[],
        allowed_pages=["interoperability"],
        allowed_actions=["manage_integrations"],
        identified_chart_access=False,
        demo_pin_hint="9999",
        pin_hash=_hash_pin("9999"),
    ),
]

_ACCOUNTS_BY_USERNAME: dict[str, ClinicalUserAccount] = {u.username: u for u in _DEMO_ACCOUNTS}


def list_demo_accounts() -> list[ClinicalUserAccount]:
    return list(_DEMO_ACCOUNTS)


def get_account_by_username(username: str | None) -> ClinicalUserAccount | None:
    if not username:
        return None
    return _ACCOUNTS_BY_USERNAME.get(username.strip())


def authenticate_user(username: str, pin: str) -> ClinicalUserAccount | None:
    """Verify username and PIN using PBKDF2-HMAC + constant-time comparison."""
    acct = get_account_by_username(username)
    if acct is None or not pin:
        return None
    candidate = _hash_pin(pin.strip())
    if hmac.compare_digest(candidate, acct.pin_hash):
        return acct
    return None


def has_page_access(user: ClinicalUserAccount | None, page: PageKey) -> bool:
    if user is None:
        return False
    return page in user.allowed_pages


def has_action_permission(user: ClinicalUserAccount | None, action: ActionKey) -> bool:
    if user is None:
        return False
    return action in user.allowed_actions


def filter_patients_for_user(patients: list[PatientRecord], user: ClinicalUserAccount | None) -> list[PatientRecord]:
    """Strictly scope patients by the authenticated user's department assignment."""
    if user is None or not user.allowed_units:
        return []
    if not user.identified_chart_access:
        # Quality/NABH leads use aggregated metrics & anonymized export rather than identified chart lists
        return list(patients)
    allowed = set(user.allowed_units)
    return [p for p in patients if p.unit in allowed]


def can_access_patient(user: ClinicalUserAccount | None, patient: PatientRecord | None) -> bool:
    if user is None or patient is None:
        return False
    if not user.identified_chart_access:
        return False
    return patient.unit in set(user.allowed_units)
