"""FHIR R4 Bundle builder and structural validator aligned to ABDM / HL7 R4 resource schemas."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from models.schemas import PatientRecord
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki
from utils.formatting import to_ist_aware


def _fhir_gender(sex: str) -> str:
    if sex == "M":
        return "male"
    if sex == "F":
        return "female"
    return "unknown"


def _resource_entry(resource: dict[str, Any]) -> dict[str, Any]:
    rtype = resource["resourceType"]
    rid = resource["id"]
    return {
        "fullUrl": f"urn:uuid:{rtype.lower()}-{rid}",
        "resource": resource,
    }


def build_fhir_r4_bundle(patient: PatientRecord) -> dict[str, Any]:
    """Construct an offline FHIR R4 Bundle representing the patient's current renal record."""
    entries: list[dict[str, Any]] = []
    patient_ref = f"Patient/{patient.uhid}"
    encounter_id = f"enc-{patient.uhid.lower()}"
    encounter_ref = f"Encounter/{encounter_id}"

    # 1. Patient resource
    identifiers = [
        {
            "system": "urn:renalcare:demo:uhid",
            "value": patient.uhid,
        }
    ]
    if patient.abha_id:
        identifiers.append(
            {
                "system": "https://abdm.gov.in/abha",
                "value": patient.abha_id,
            }
        )

    entries.append(
        _resource_entry(
            {
                "resourceType": "Patient",
                "id": patient.uhid,
                "meta": {
                    "tag": [
                        {
                            "system": "urn:renalcare:provenance",
                            "code": "MANUAL_ENTRY" if "MANUAL" in patient.data_provenance.upper() else "OPEN_PUBLIC_CLINICAL_DATA",
                            "display": patient.data_provenance,
                        }
                    ]
                },
                "identifier": identifiers,
                "name": [{"text": patient.display_name}],
                "gender": _fhir_gender(patient.sex),
                "extension": [
                    {
                        "url": "urn:renalcare:ageYears",
                        "valueInteger": patient.age_years,
                    }
                ],
            }
        )
    )

    # 2. Encounter resource
    entries.append(
        _resource_entry(
            {
                "resourceType": "Encounter",
                "id": encounter_id,
                "status": "finished" if patient.is_discharged_aki_survivor else "in-progress",
                "class": {
                    "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
                    "code": "AMB" if "OPD" in patient.unit.upper() else "IMP",
                    "display": patient.unit,
                },
                "subject": {"reference": patient_ref},
                "period": {"start": patient.admitted_at.isoformat()},
                "location": [{"location": {"display": f"{patient.unit} / Bed {patient.bed_number}"}}],
            }
        )
    )

    # 3. Latest Serum Creatinine & CKD-EPI 2021 eGFR Observations
    kdigo = evaluate_kdigo_aki(patient)
    if patient.scr_series:
        latest_scr = sorted(patient.scr_series, key=lambda x: to_ist_aware(x.timestamp))[-1]
        entries.append(
            _resource_entry(
                {
                    "resourceType": "Observation",
                    "id": f"obs-scr-{patient.uhid.lower()}",
                    "status": "final",
                    "category": [
                        {
                            "coding": [
                                {
                                    "system": "http://terminology.hl7.org/CodeSystem/observation-category",
                                    "code": "laboratory",
                                }
                            ]
                        }
                    ],
                    "code": {
                        "coding": [
                            {
                                "system": "http://loinc.org",
                                "code": "2160-0",
                                "display": "Creatinine [Mass/volume] in Serum or Plasma",
                            }
                        ]
                    },
                    "subject": {"reference": patient_ref},
                    "encounter": {"reference": encounter_ref},
                    "effectiveDateTime": latest_scr.timestamp.isoformat(),
                    "valueQuantity": {
                        "value": latest_scr.value_mg_dl,
                        "unit": "mg/dL",
                        "system": "http://unitsofmeasure.org",
                        "code": "mg/dL",
                    },
                }
            )
        )

        egfr, _ = compute_ckd_epi_2021_egfr(latest_scr.value_mg_dl, patient.age_years, patient.sex)
        if egfr is not None:
            entries.append(
                _resource_entry(
                    {
                        "resourceType": "Observation",
                        "id": f"obs-egfr-{patient.uhid.lower()}",
                        "status": "final",
                        "code": {
                            "coding": [
                                {
                                    "system": "http://loinc.org",
                                    "code": "98979-8",
                                    "display": "Glomerular filtration rate/1.73 sq M.predicted by Creatinine-based formula (CKD-EPI 2021)",
                                }
                            ]
                        },
                        "subject": {"reference": patient_ref},
                        "encounter": {"reference": encounter_ref},
                        "effectiveDateTime": latest_scr.timestamp.isoformat(),
                        "valueQuantity": {
                            "value": egfr,
                            "unit": "mL/min/1.73m2",
                            "system": "http://unitsofmeasure.org",
                            "code": "mL/min/{1.73_m2}",
                        },
                    }
                )
            )

    # 4. Condition summarizing KDIGO AKI evaluation
    kdigo_display = (
        f"KDIGO Stage {kdigo.overall_stage}"
        if kdigo.overall_stage is not None
        else "Incomplete Data"
    )
    entries.append(
        _resource_entry(
            {
                "resourceType": "Condition",
                "id": f"cond-kdigo-{patient.uhid.lower()}",
                "clinicalStatus": {
                    "coding": [
                        {
                            "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                            "code": "active" if (kdigo.overall_stage or 0) > 0 else "inactive",
                        }
                    ]
                },
                "code": {
                    "coding": [
                        {
                            "system": "urn:renalcare:kdigo-2012",
                            "code": f"KDIGO-AKI-STAGE-{kdigo.overall_stage if kdigo.overall_stage is not None else 'UNKNOWN'}",
                            "display": kdigo_display,
                        }
                    ],
                    "text": f"{patient.primary_etiology} ({kdigo_display})",
                },
                "subject": {"reference": patient_ref},
                "encounter": {"reference": encounter_ref},
                "note": [{"text": kdigo.status_note}],
            }
        )
    )

    # 5. MedicationRequest entries
    for med in patient.medications:
        entries.append(
            _resource_entry(
                {
                    "resourceType": "MedicationRequest",
                    "id": med.med_id.lower(),
                    "status": "active",
                    "intent": "order",
                    "medicationCodeableConcept": {"text": f"{med.drug_name} {med.dose} {med.route} {med.frequency}"},
                    "subject": {"reference": patient_ref},
                    "encounter": {"reference": encounter_ref},
                    "authoredOn": med.started_at.isoformat(),
                    "note": [
                        {
                            "text": (
                                f"Renal-risk flagged={med.is_nephrotoxic_flagged}; "
                                f"Pharmacist checked={med.pharmacist_checked}"
                            )
                        }
                    ],
                }
            )
        )

    return {
        "resourceType": "Bundle",
        "id": f"bundle-{patient.uhid.lower()}",
        "type": "collection",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "meta": {"tag": [{"system": "urn:renalcare:mode", "code": "PROTOTYPE_OFFLINE_FHIR_R4"}]},
        "entry": entries,
    }


def validate_fhir_bundle_structure(bundle: dict[str, Any]) -> tuple[bool, list[str]]:
    """Run local structural checks against mandatory FHIR R4 Bundle & Resource attributes."""
    issues: list[str] = []
    if bundle.get("resourceType") != "Bundle":
        issues.append("Root resourceType must be 'Bundle'.")
    if not bundle.get("type"):
        issues.append("Bundle.type is required.")
    entries = bundle.get("entry")
    if not isinstance(entries, list) or not entries:
        issues.append("Bundle.entry must be a non-empty array.")
        return False, issues

    has_patient = False
    for idx, item in enumerate(entries):
        res = item.get("resource") if isinstance(item, dict) else None
        if not isinstance(res, dict):
            issues.append(f"Entry #{idx} missing 'resource' object.")
            continue
        rtype = res.get("resourceType")
        if not rtype or not res.get("id"):
            issues.append(f"Entry #{idx} missing resourceType or id.")
            continue
        if rtype == "Patient":
            has_patient = True
            if not res.get("gender"):
                issues.append("Patient.gender missing.")
        elif rtype == "Observation":
            if not res.get("status") or not res.get("code") or not res.get("subject"):
                issues.append(f"Observation/{res.get('id')} missing status, code, or subject.")
        elif rtype == "Condition":
            if not res.get("code") or not res.get("subject"):
                issues.append(f"Condition/{res.get('id')} missing code or subject.")
        elif rtype == "MedicationRequest":
            if not res.get("status") or not res.get("intent") or not res.get("subject"):
                issues.append(f"MedicationRequest/{res.get('id')} missing status, intent, or subject.")

    if not has_patient:
        issues.append("Bundle must include a Patient resource.")

    return len(issues) == 0, issues
