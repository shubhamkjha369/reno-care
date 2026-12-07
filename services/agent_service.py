"""LangGraph Human-in-the-Loop (HITL) clinical intake & drug guardrail orchestration."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from models.schemas import ElectrolyteReading, SerumCreatininePoint
from services.clinical_service import evaluate_kdigo_aki, match_renal_risk_drugs
from services.knowledge_graph_service import verify_clinical_proposal_with_kg
from services.ocr_service import OCRAnalysisResult
from services.patient_service import add_scr_measurement, get_patient, log_audit_event, save_patient
from services.validation_service import validate_creatinine_input


class RenalIntakeAgentState(TypedDict, total=False):
    thread_id: str
    actor_role: str
    target_uhid: str
    filename: str
    document_type: str
    engine_used: str
    sharpness_score: float
    warnings: list[str]
    extracted_fields: list[dict[str, Any]]
    matched_renal_drugs: list[str]
    proposed_updates: dict[str, Any]
    drug_guardrail_notes: list[str]
    kg_grounded_facts: list[str]
    kg_alerts: list[str]
    human_decision: dict[str, Any]
    commit_status: str
    applied_items: list[str]
    reasoning_summary: str


def _extract_numeric(fields: list[dict[str, Any]], prefix: str) -> float | None:
    for f in fields:
        if str(f.get("field_name", "")).lower().startswith(prefix.lower()):
            try:
                return float(str(f.get("extracted_value", "")).strip())
            except ValueError:
                return None
    return None


def _extract_str(fields: list[dict[str, Any]], prefix: str) -> str | None:
    for f in fields:
        if str(f.get("field_name", "")).lower().startswith(prefix.lower()):
            val = str(f.get("extracted_value", "")).strip()
            if val and "information unavailable" not in val.lower():
                return val
    return None


def prepare_document_node(state: RenalIntakeAgentState) -> dict[str, Any]:
    """Normalize extracted fields into editable numeric proposals without fabricating missing metrics."""
    fields = state.get("extracted_fields", [])
    target_uhid = state.get("target_uhid") or _extract_str(fields, "UHID") or ""

    proposed: dict[str, Any] = {
        "uhid": target_uhid,
        "scr_mg_dl": _extract_numeric(fields, "Serum Creatinine"),
        "potassium_meq_l": _extract_numeric(fields, "Potassium"),
        "bicarbonate_meq_l": _extract_numeric(fields, "Bicarbonate"),
        "uacr_mg_g": _extract_numeric(fields, "Urine ACR"),
        "uo_ml_h": _extract_numeric(fields, "Urine Output"),
        "rrt_mention": _extract_str(fields, "Dialysis / RRT"),
    }

    present_keys = [k for k, v in proposed.items() if k != "uhid" and v is not None]
    patient = get_patient(target_uhid) if target_uhid else None
    kdigo_note = "Target patient not yet selected."
    if patient is not None:
        kdigo = evaluate_kdigo_aki(patient)
        kdigo_note = f"Current chart status: {kdigo.status_note} ({patient.bed_number})."

    summary = (
        f"Prepared {len(present_keys)} structured proposal(s) from '{state.get('filename', 'document')}' "
        f"via {state.get('engine_used', 'OCR pipeline')}. {kdigo_note}"
    )
    return {
        "target_uhid": target_uhid,
        "proposed_updates": proposed,
        "reasoning_summary": summary,
    }


def drug_and_guideline_guardrail_node(state: RenalIntakeAgentState) -> dict[str, Any]:
    """Cross-check detected medication lines & lab proposals against verified Clinical Knowledge Graph."""
    fields = state.get("extracted_fields", [])
    med_texts = [
        str(f.get("extracted_value", ""))
        for f in fields
        if "medication" in str(f.get("field_name", "")).lower()
    ]
    hits = match_renal_risk_drugs(med_texts)
    notes: list[str] = []
    for h in hits:
        notes.append(f"{h['generic_name']} ({h['category']}): {h['risk_note']}")
    if not notes and state.get("matched_renal_drugs"):
        for d in state["matched_renal_drugs"]:
            notes.append(f"Flagged from document: {d} — pharmacist dosing verification required.")

    target_uhid = state.get("target_uhid", "")
    patient = get_patient(target_uhid) if target_uhid else None
    kg_report = verify_clinical_proposal_with_kg(
        proposed_updates=state.get("proposed_updates", {}),
        matched_drugs=list(state.get("matched_renal_drugs", [])),
        patient=patient,
    )
    kg_alerts = list(kg_report.hallucination_or_range_alerts) + list(kg_report.drug_contraindication_alerts)

    prev_summary = state.get("reasoning_summary", "")
    extra = f" Matched {len(notes)} renal-risk drug guardrail(s) and verified {len(kg_report.grounded_triples)} KG triple(s)."
    if kg_report.hallucination_or_range_alerts:
        extra += f" Caught {len(kg_report.hallucination_or_range_alerts)} range/delta alert(s)."
    return {
        "drug_guardrail_notes": notes,
        "kg_grounded_facts": kg_report.grounded_triples,
        "kg_alerts": kg_alerts,
        "reasoning_summary": (prev_summary + extra).strip(),
    }


def hitl_review_interrupt_node(state: RenalIntakeAgentState) -> dict[str, Any]:
    """Native LangGraph HITL interrupt: refuses to write OCR proposals to EHR without human sign-off."""
    decision = interrupt(
        {
            "prompt": "Clinician HITL verification required before committing OCR values to patient chart.",
            "target_uhid": state.get("target_uhid", ""),
            "proposed_updates": state.get("proposed_updates", {}),
            "drug_guardrail_notes": state.get("drug_guardrail_notes", []),
            "kg_grounded_facts": state.get("kg_grounded_facts", []),
            "kg_alerts": state.get("kg_alerts", []),
            "warnings": state.get("warnings", []),
            "reasoning_summary": state.get("reasoning_summary", ""),
        }
    )
    return {"human_decision": decision}


def commit_or_reject_node(state: RenalIntakeAgentState) -> dict[str, Any]:
    """Apply validated HITL-approved updates to patient chart and record NABH audit event."""
    decision = state.get("human_decision") or {}
    approved = bool(decision.get("approved", False))
    reviewer_role = str(decision.get("reviewer_role") or state.get("actor_role") or "ICU Resident / Intensivist")
    reviewer_note = str(decision.get("reviewer_note") or "").strip()
    corrected = dict(decision.get("corrected_updates") or state.get("proposed_updates") or {})
    uhid = str(corrected.get("uhid") or state.get("target_uhid") or "").strip()

    if not approved:
        if uhid:
            log_audit_event(
                actor_role=reviewer_role,
                action_type="OCR_HITL_REJECTED",
                uhid=uhid,
                summary=f"Rejected OCR intake proposal from {state.get('filename', 'document')}. Note: {reviewer_note or 'None'}",
                nabh_chapter="MOM / CQI",
            )
        return {
            "commit_status": "REJECTED_NO_CHART_WRITE",
            "applied_items": [],
            "reasoning_summary": f"Rejected by {reviewer_role}. Zero values written to chart.",
        }

    patient = get_patient(uhid)
    if patient is None:
        raise KeyError(f"Cannot commit OCR intake: UHID '{uhid}' not found.")

    applied: list[str] = []
    now_dt = datetime.now().astimezone()
    source_label = f"OCR HITL Confirmed ({state.get('document_type', 'Slip')})"

    scr_val = corrected.get("scr_mg_dl")
    if scr_val is not None and str(scr_val).strip() != "":
        validated_pt = validate_creatinine_input(float(scr_val), now_dt)
        validated_pt.source = source_label
        add_scr_measurement(
            uhid,
            validated_pt,
            actor_role=reviewer_role,
        )
        applied.append(f"SCr={validated_pt.value_mg_dl:.2f} mg/dL")

    k_val = corrected.get("potassium_meq_l")
    hco3_val = corrected.get("bicarbonate_meq_l")
    parsed_k: float | None = float(k_val) if k_val is not None and str(k_val).strip() != "" else None
    parsed_hco3: float | None = float(hco3_val) if hco3_val is not None and str(hco3_val).strip() != "" else None

    if parsed_k is not None:
        if not (1.0 <= parsed_k <= 10.5):
            raise ValueError(f"Potassium {parsed_k} mEq/L outside physiologic bounds (1.0 - 10.5).")
        applied.append(f"K+={parsed_k:.1f} mEq/L")
    if parsed_hco3 is not None:
        if not (4.0 <= parsed_hco3 <= 48.0):
            raise ValueError(f"Bicarbonate {parsed_hco3} mEq/L outside physiologic bounds (4.0 - 48.0).")
        applied.append(f"HCO3-={parsed_hco3:.1f} mEq/L")

    if parsed_k is not None or parsed_hco3 is not None:
        refreshed = get_patient(uhid)
        if refreshed is not None:
            refreshed.electrolytes.append(
                ElectrolyteReading(timestamp=now_dt, potassium_meq_l=parsed_k, bicarbonate_meq_l=parsed_hco3)
            )
            save_patient(refreshed)

    log_audit_event(
        actor_role=reviewer_role,
        action_type="OCR_HITL_COMMITTED",
        uhid=uhid,
        summary=(
            f"Committed OCR fields [{', '.join(applied) or 'Review note only'}] from "
            f"{state.get('filename', 'document')}. Note: {reviewer_note or 'Confirmed'}"
        ),
        nabh_chapter="COP / MOM / CQI",
    )

    return {
        "commit_status": "COMMITTED_WITH_HITL_SIGNOFF",
        "applied_items": applied,
        "reasoning_summary": (
            f"Approved & committed by {reviewer_role} for {uhid}: {', '.join(applied) or 'No numeric lab values'}."
        ),
    }


_CHECKPOINTER = MemorySaver()


def _build_intake_graph():
    builder = StateGraph(RenalIntakeAgentState)
    builder.add_node("prepare_document", prepare_document_node)
    builder.add_node("drug_guardrail", drug_and_guideline_guardrail_node)
    builder.add_node("hitl_review", hitl_review_interrupt_node)
    builder.add_node("commit_or_reject", commit_or_reject_node)

    builder.add_edge(START, "prepare_document")
    builder.add_edge("prepare_document", "drug_guardrail")
    builder.add_edge("drug_guardrail", "hitl_review")
    builder.add_edge("hitl_review", "commit_or_reject")
    builder.add_edge("commit_or_reject", END)
    return builder.compile(checkpointer=_CHECKPOINTER)


_INTAKE_GRAPH = _build_intake_graph()


def start_ocr_intake_workflow(
    analysis: OCRAnalysisResult,
    filename: str,
    actor_role: str,
    target_uhid_override: str | None = None,
) -> dict[str, Any]:
    """Launch LangGraph workflow and pause safely at the HITL review interrupt."""
    thread_id = f"ocr-hitl-{uuid.uuid4().hex[:10]}"
    serialized_fields = [f.model_dump() for f in analysis.extraction.fields]
    initial_state: RenalIntakeAgentState = {
        "thread_id": thread_id,
        "actor_role": actor_role,
        "target_uhid": (target_uhid_override or "").strip(),
        "filename": filename,
        "document_type": analysis.extraction.document_type,
        "engine_used": analysis.extraction.engine_used,
        "sharpness_score": analysis.extraction.sharpness_score,
        "warnings": list(analysis.extraction.warnings),
        "extracted_fields": serialized_fields,
        "matched_renal_drugs": list(analysis.extraction.matched_renal_drugs),
    }
    config = {"configurable": {"thread_id": thread_id}}
    result = _INTAKE_GRAPH.invoke(initial_state, config=config)
    interrupt_list = result.get("__interrupt__", [])
    interrupt_payload: dict[str, Any] = interrupt_list[0].value if interrupt_list else {}
    if not interrupt_payload:
        snap = _INTAKE_GRAPH.get_state(config)
        for task in getattr(snap, "tasks", ()) or ():
            interrupts = getattr(task, "interrupts", ()) or ()
            if interrupts:
                interrupt_payload = dict(interrupts[0].value)
                break
    return {
        "thread_id": thread_id,
        "status": "AWAITING_HUMAN_REVIEW",
        "interrupt_payload": interrupt_payload,
        "state": result,
    }


def resume_ocr_intake_workflow(
    thread_id: str,
    approved: bool,
    corrected_updates: dict[str, Any],
    reviewer_role: str,
    reviewer_note: str = "",
) -> dict[str, Any]:
    """Resume paused LangGraph HITL thread with human approval or rejection."""
    config = {"configurable": {"thread_id": thread_id}}
    resume_payload = {
        "approved": approved,
        "corrected_updates": corrected_updates,
        "reviewer_role": reviewer_role,
        "reviewer_note": reviewer_note,
    }
    final_state = _INTAKE_GRAPH.invoke(Command(resume=resume_payload), config=config)
    return {
        "thread_id": thread_id,
        "status": final_state.get("commit_status", "UNKNOWN"),
        "applied_items": final_state.get("applied_items", []),
        "reasoning_summary": final_state.get("reasoning_summary", ""),
    }
