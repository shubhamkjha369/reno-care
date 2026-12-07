"""Real HL7 v2.x (ADT / ORU^R01) segment parser and ACK generator."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from models.schemas import ElectrolyteReading, SerumCreatininePoint
from services.patient_service import add_scr_measurement, get_patient, log_audit_event, save_patient
from services.validation_service import ClinicalValidationError, validate_creatinine_input
from utils.configuration import validate_text_input


class HL7ObservationItem(BaseModel):
    set_id: str
    value_type: str
    code: str
    label: str
    value_raw: str
    numeric_value: float | None = None
    unit: str = ""
    reference_range: str = ""
    abnormal_flag: str = ""
    result_status: str = ""
    mapped_target: str | None = None
    validation_warning: str | None = None


class HL7ParseResult(BaseModel):
    valid: bool
    message_type: str
    message_control_id: str
    sending_app: str
    sending_facility: str
    message_timestamp_raw: str
    patient_uhid: str | None = None
    patient_name: str | None = None
    patient_sex: str | None = None
    ward_bed: str | None = None
    observation_datetime_iso: str | None = None
    observations: list[HL7ObservationItem] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


def _parse_hl7_ts(raw_ts: str) -> str | None:
    digits = "".join(ch for ch in (raw_ts or "") if ch.isdigit())
    try:
        if len(digits) >= 14:
            dt = datetime.strptime(digits[:14], "%Y%m%d%H%M%S")
            return dt.strftime("%Y-%m-%dT%H:%M:%S+05:30")
        if len(digits) >= 12:
            dt = datetime.strptime(digits[:12], "%Y%m%d%H%M")
            return dt.strftime("%Y-%m-%dT%H:%M:00+05:30")
        if len(digits) >= 8:
            dt = datetime.strptime(digits[:8], "%Y%m%d")
            return dt.strftime("%Y-%m-%dT00:00:00+05:30")
    except ValueError:
        return None
    return None


def _classify_obx_target(code: str, label: str) -> str | None:
    low_code = (code or "").strip().lower()
    low_label = (label or "").strip().lower()
    if low_code == "2160-0" or "creatinine" in low_label:
        return "scr_mg_dl"
    if low_code == "2823-3" or "potassium" in low_label:
        return "potassium_meq_l"
    if low_code == "1963-8" or "bicarbonate" in low_label or "hco3" in low_label:
        return "bicarbonate_meq_l"
    return None


def parse_hl7_message(raw_message: str) -> HL7ParseResult:
    """Parse and validate an HL7 v2.x ORU^R01 or ADT message without third-party brittle assumptions."""
    cleaned = validate_text_input(raw_message, max_chars=64000)
    lines = [ln.strip() for ln in cleaned.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    if not lines or not lines[0].startswith("MSH"):
        return HL7ParseResult(
            valid=False,
            message_type="UNKNOWN",
            message_control_id="",
            sending_app="",
            sending_facility="",
            message_timestamp_raw="",
            errors=["Missing mandatory MSH header segment."],
        )

    field_sep = lines[0][3] if len(lines[0]) > 3 else "|"
    msh_fields = lines[0].split(field_sep)
    encoding_chars = msh_fields[1] if len(msh_fields) > 1 else "^~\\&"
    comp_sep = encoding_chars[0] if encoding_chars else "^"

    msg_type = msh_fields[8] if len(msh_fields) > 8 else "UNKNOWN"
    ctrl_id = msh_fields[9] if len(msh_fields) > 9 else ""
    sending_app = msh_fields[2] if len(msh_fields) > 2 else ""
    sending_fac = msh_fields[3] if len(msh_fields) > 3 else ""
    msg_ts = msh_fields[6] if len(msh_fields) > 6 else ""

    patient_uhid: str | None = None
    patient_name: str | None = None
    patient_sex: str | None = None
    ward_bed: str | None = None
    obs_iso: str | None = _parse_hl7_ts(msg_ts)
    observations: list[HL7ObservationItem] = []
    errors: list[str] = []

    for line in lines[1:]:
        parts = line.split(field_sep)
        seg = parts[0].strip().upper()
        if seg == "PID":
            pid3 = parts[3] if len(parts) > 3 else ""
            patient_uhid = pid3.split(comp_sep)[0].strip() or None
            pid5 = parts[5] if len(parts) > 5 else ""
            patient_name = " ".join(c for c in pid5.split(comp_sep) if c).strip() or None
            patient_sex = (parts[8].strip() if len(parts) > 8 else "") or None
        elif seg == "PV1":
            pv3 = parts[3] if len(parts) > 3 else ""
            ward_bed = "-".join(c for c in pv3.split(comp_sep) if c).strip() or None
        elif seg == "OBR":
            obr7 = parts[7] if len(parts) > 7 else ""
            parsed_obr = _parse_hl7_ts(obr7)
            if parsed_obr:
                obs_iso = parsed_obr
        elif seg == "OBX":
            set_id = parts[1] if len(parts) > 1 else str(len(observations) + 1)
            val_type = parts[2] if len(parts) > 2 else "ST"
            obx3 = parts[3].split(comp_sep) if len(parts) > 3 else [""]
            code = obx3[0].strip()
            label = obx3[1].strip() if len(obx3) > 1 else code
            raw_val = parts[5].strip() if len(parts) > 5 else ""
            unit = parts[6].strip() if len(parts) > 6 else ""
            ref_range = parts[7].strip() if len(parts) > 7 else ""
            abn_flag = parts[8].strip() if len(parts) > 8 else ""
            status = parts[11].strip() if len(parts) > 11 else ""

            num_val: float | None = None
            val_warn: str | None = None
            target = _classify_obx_target(code, label)
            if val_type in ("NM", "SN") and raw_val:
                try:
                    num_val = float(raw_val)
                    if target == "scr_mg_dl":
                        validate_creatinine_input(num_val, obs_iso or datetime.now())
                except (ValueError, ClinicalValidationError) as exc:
                    val_warn = str(exc)

            observations.append(
                HL7ObservationItem(
                    set_id=set_id,
                    value_type=val_type,
                    code=code,
                    label=label,
                    value_raw=raw_val,
                    numeric_value=num_val,
                    unit=unit,
                    reference_range=ref_range,
                    abnormal_flag=abn_flag,
                    result_status=status,
                    mapped_target=target,
                    validation_warning=val_warn,
                )
            )

    if not patient_uhid:
        errors.append("PID-3 patient identifier (UHID) is missing.")
    if msg_type.startswith("ORU") and not observations:
        errors.append("ORU message contains no OBX observation segments.")

    return HL7ParseResult(
        valid=len(errors) == 0,
        message_type=msg_type,
        message_control_id=ctrl_id,
        sending_app=sending_app,
        sending_facility=sending_fac,
        message_timestamp_raw=msg_ts,
        patient_uhid=patient_uhid,
        patient_name=patient_name,
        patient_sex=patient_sex,
        ward_bed=ward_bed,
        observation_datetime_iso=obs_iso,
        observations=observations,
        errors=errors,
    )


def build_hl7_ack(parse_result: HL7ParseResult, ack_code: str = "AA") -> str:
    """Generate HL7 v2.5 ACK message for an inspected HL7 payload."""
    now_str = datetime.now().strftime("%Y%m%d%H%M%S")
    ctrl = parse_result.message_control_id or "UNKNOWN"
    text_note = "Accepted in prototype parser" if ack_code == "AA" else "; ".join(parse_result.errors)
    return "\n".join(
        [
            f"MSH|^~\\&|RENALCARE|PROTOTYPE|{parse_result.sending_app}|{parse_result.sending_facility}|{now_str}||ACK^R01|ACK-{ctrl}|P|2.5",
            f"MSA|{ack_code}|{ctrl}|{text_note}",
        ]
    )


def ingest_hl7_oru_to_patient(parse_result: HL7ParseResult, actor_role: str) -> dict[str, Any]:
    """Commit validated HL7 ORU^R01 SCr & electrolyte results to an existing patient record."""
    if not parse_result.valid or not parse_result.patient_uhid:
        raise ValueError("Cannot ingest invalid HL7 message or missing UHID.")
    patient = get_patient(parse_result.patient_uhid)
    if patient is None:
        raise KeyError(f"UHID '{parse_result.patient_uhid}' not found in active prototype registry.")

    ts_dt = (
        datetime.fromisoformat(parse_result.observation_datetime_iso)
        if parse_result.observation_datetime_iso
        else datetime.now().astimezone()
    )
    source_tag = f"HL7 v2 {parse_result.message_type} ({parse_result.sending_app or 'LIS'})"
    applied: list[str] = []

    k_val: float | None = None
    hco3_val: float | None = None

    for obs in parse_result.observations:
        if obs.numeric_value is None or obs.validation_warning:
            continue
        if obs.mapped_target == "scr_mg_dl":
            add_scr_measurement(
                patient.uhid,
                SerumCreatininePoint(timestamp=ts_dt, value_mg_dl=obs.numeric_value, source=source_tag),
                actor_role=actor_role,
            )
            applied.append(f"SCr={obs.numeric_value} mg/dL")
        elif obs.mapped_target == "potassium_meq_l":
            k_val = obs.numeric_value
            applied.append(f"K+={k_val} mEq/L")
        elif obs.mapped_target == "bicarbonate_meq_l":
            hco3_val = obs.numeric_value
            applied.append(f"HCO3-={hco3_val} mEq/L")

    if k_val is not None or hco3_val is not None:
        refreshed = get_patient(patient.uhid)
        if refreshed is not None:
            refreshed.electrolytes.append(
                ElectrolyteReading(
                    timestamp=ts_dt,
                    potassium_meq_l=k_val,
                    bicarbonate_meq_l=hco3_val,
                )
            )
            save_patient(refreshed)
            log_audit_event(
                actor_role=actor_role,
                action_type="HL7_ELECTROLYTE_INGEST",
                uhid=patient.uhid,
                summary=f"Ingested electrolytes from HL7 ORU^R01 (MSG {parse_result.message_control_id})",
                nabh_chapter="COP / CQI",
            )

    return {"uhid": patient.uhid, "applied": applied, "ack": build_hl7_ack(parse_result, "AA")}
