"""Deterministic Clinical & Architectural Knowledge Graph for hallucination reduction and proposal verification."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from models.schemas import PatientRecord
from services.clinical_service import compute_ckd_epi_2021_egfr, evaluate_kdigo_aki, load_renal_drug_reference
from utils.configuration import PROJECT_ROOT


@dataclass(frozen=True)
class KnowledgeTriple:
    subject: str
    predicate: str
    object: str
    source_id: str
    category: str = "clinical"

    def format_citation(self) -> str:
        return f"{self.subject} --[{self.predicate}]--> {self.object} [{self.source_id}]"


@dataclass
class KGVerificationReport:
    is_grounded: bool
    grounded_triples: list[str] = field(default_factory=list)
    hallucination_or_range_alerts: list[str] = field(default_factory=list)
    drug_contraindication_alerts: list[str] = field(default_factory=list)


# Physiological plausibility ranges aligned with PatientRecord / SerumCreatininePoint / ElectrolyteReading schemas
_LAB_BOUNDS_KG: dict[str, tuple[str, float, float, str, str]] = {
    "scr_mg_dl": ("Serum Creatinine (SCr)", 0.05, 30.0, "mg/dL", "SCHEMA_BOUNDS + KDIGO_AKI_2012"),
    "potassium_meq_l": ("Potassium (K+)", 1.0, 10.5, "mEq/L", "CRITICAL_CARE_ELECTROLYTE_BOUNDS"),
    "bicarbonate_meq_l": ("Bicarbonate (HCO3-)", 4.0, 48.0, "mEq/L", "CRITICAL_CARE_ELECTROLYTE_BOUNDS"),
    "uacr_mg_g": ("Urine ACR (uACR)", 0.0, 20000.0, "mg/g", "TANGRI_KFRE_2016"),
    "uo_ml_h": ("Urine Output Rate", 0.0, 5000.0, "mL/h", "KDIGO_AKI_2012"),
}


class RenalKnowledgeGraph:
    """In-memory deterministic knowledge graph grounded strictly in verified guidelines & repo RBAC rules."""

    def __init__(self, triples: list[KnowledgeTriple]) -> None:
        self.triples = list(triples)
        self.nodes: set[str] = set()
        self._adj: dict[str, list[KnowledgeTriple]] = {}
        for t in self.triples:
            self.nodes.add(t.subject)
            self.nodes.add(t.object)
            self._adj.setdefault(t.subject.lower(), []).append(t)
            self._adj.setdefault(t.object.lower(), []).append(t)

    def query(self, term: str, limit: int = 12) -> list[KnowledgeTriple]:
        needle = (term or "").strip().lower()
        if not needle:
            return self.triples[:limit]
        exact = self._adj.get(needle, [])
        seen = set(exact)
        results = list(exact)
        for t in self.triples:
            if t in seen:
                continue
            if needle in t.subject.lower() or needle in t.predicate.lower() or needle in t.object.lower():
                results.append(t)
                seen.add(t)
            if len(results) >= limit:
                break
        return results[:limit]

    def summary(self) -> dict[str, Any]:
        mnem_dir = PROJECT_ROOT / ".mnem"
        return {
            "node_count": len(self.nodes),
            "triple_count": len(self.triples),
            "categories": sorted({t.category for t in self.triples}),
            "mnem_indexed": (mnem_dir / "config.toml").exists(),
        }


@lru_cache(maxsize=1)
def get_renal_knowledge_graph() -> RenalKnowledgeGraph:
    """Build deterministic Knowledge Graph from verified drug lexicon, KDIGO rules, and RBAC policy."""
    triples: list[KnowledgeTriple] = []
    ref = load_renal_drug_reference()

    # 1. Guideline provenance nodes
    for src in ref.get("metadata", {}).get("sources", []):
        sid = str(src.get("id", "REF"))
        triples.append(
            KnowledgeTriple(sid, "cites_guideline", str(src.get("title", "")), sid, category="guideline")
        )

    # 2. Renal-risk drug taxonomy, aliases & trigger conditions
    for drug in ref.get("renal_risk_medications", []):
        gname = str(drug["generic_name"])
        cat = str(drug["category"])
        trig = str(drug["trigger_condition"])
        note = str(drug["risk_note"])
        triples.append(KnowledgeTriple(gname, "belongs_to_class", cat, "RENAL_DRUG_LEXICON", "medication"))
        triples.append(KnowledgeTriple(gname, "triggered_by", trig, "RENAL_DRUG_LEXICON", "medication"))
        triples.append(KnowledgeTriple(gname, "requires_guardrail", note, "RENAL_DRUG_LEXICON", "medication"))
        for alias in drug.get("aliases", []):
            triples.append(KnowledgeTriple(str(alias), "alias_of", gname, "RENAL_DRUG_LEXICON", "medication"))

    # Known ICU double-whammy interaction encoded explicitly
    triples.append(
        KnowledgeTriple(
            "Vancomycin",
            "additive_nephrotoxicity_with",
            "Piperacillin-Tazobactam",
            "RENAL_DRUG_LEXICON",
            "medication_interaction",
        )
    )

    # 3. KDIGO AKI & CKD-EPI / KFRE deterministic rules & physiological bounds
    kdigo_rules = [
        ("KDIGO Stage 1 AKI", "defined_as", "SCr rise >= 1.5x baseline OR +0.3 mg/dL in 48h OR UO < 0.5 mL/kg/h for 6-12h", "KDIGO_AKI_2012"),
        ("KDIGO Stage 2 AKI", "defined_as", "SCr rise 2.0-2.9x baseline OR UO < 0.5 mL/kg/h >= 12h", "KDIGO_AKI_2012"),
        ("KDIGO Stage 3 AKI", "defined_as", "SCr rise >= 3.0x baseline OR SCr >= 4.0 mg/dL OR RRT initiated OR UO < 0.3 mL/kg/h >= 24h", "KDIGO_AKI_2012"),
        ("CKD-EPI 2021 eGFR", "requires", "Valid adult age >= 18, SCr > 0, and sex in {M, F} (returns None otherwise)", "CKD_EPI_2021"),
        ("Tangri KFRE 2016", "gated_to", "Adult CKD with valid eGFR < 60 mL/min/1.73m2 and measured urine ACR", "TANGRI_KFRE_2016"),
    ]
    for s, p, o, src_id in kdigo_rules:
        triples.append(KnowledgeTriple(s, p, o, src_id, "clinical_rule"))

    for key, (label, lo, hi, unit, src_id) in _LAB_BOUNDS_KG.items():
        triples.append(
            KnowledgeTriple(label, "valid_physiological_range", f"[{lo}, {hi}] {unit} (field={key})", src_id, "schema_bounds")
        )

    # 4. THOTA forms & RBAC security isolation triples
    for tf in ref.get("thota_forms", []):
        triples.append(KnowledgeTriple(str(tf["form"]), "governs", str(tf["purpose"]), "THOTA_2014", "compliance"))

    rbac_triples = [
        ("Developer / System Admin", "owns_exclusive_access", "interoperability (Dev API Settings, MLLP & Protocol Sandbox)", "RBAC_POLICY"),
        ("Clinical Roles", "denied_access_to", "interoperability and Dev API Settings", "RBAC_POLICY"),
        ("Clinical Pharmacist", "owns_action", "pharmacist_sign_off (MOM nephrotoxin stewardship)", "RBAC_POLICY"),
        ("OCR & Agent Intake", "requires_gate", "Clinician HITL approval before EHR write", "LANGGRAPH_HITL"),
    ]
    for s, p, o, src_id in rbac_triples:
        triples.append(KnowledgeTriple(s, p, o, src_id, "security"))

    return RenalKnowledgeGraph(triples)


def query_knowledge_graph(term: str, limit: int = 12) -> list[KnowledgeTriple]:
    return get_renal_knowledge_graph().query(term, limit=limit)


def get_kg_summary() -> dict[str, Any]:
    return get_renal_knowledge_graph().summary()


def verify_clinical_proposal_with_kg(
    proposed_updates: dict[str, Any],
    matched_drugs: list[str],
    patient: PatientRecord | None = None,
) -> KGVerificationReport:
    """Ground proposed OCR/VLM values & drug lists against the Knowledge Graph to block hallucinations."""
    kg = get_renal_knowledge_graph()
    grounded_triples: list[str] = []
    range_alerts: list[str] = []
    drug_alerts: list[str] = []

    # 1. Verify numeric lab proposals against grounded physiological bounds + patient trajectory
    for key, (label, lo, hi, unit, _src) in _LAB_BOUNDS_KG.items():
        raw_val = proposed_updates.get(key)
        if raw_val is None or str(raw_val).strip() == "":
            continue
        try:
            num = float(raw_val)
        except (TypeError, ValueError):
            range_alerts.append(f"Hallucination/parse guard: {label} value '{raw_val}' is non-numeric.")
            continue

        if not (lo <= num <= hi):
            range_alerts.append(
                f"Range violation caught by KG: {label}={num} {unit} is outside valid bounds [{lo}, {hi}] {unit}."
            )
            continue

        for t in kg.query(label, limit=2):
            grounded_triples.append(t.format_citation())

        # Cross-check proposed SCr jump against patient baseline/latest chart value
        if key == "scr_mg_dl" and patient is not None:
            kdigo_now = evaluate_kdigo_aki(patient)
            ref_scr = kdigo_now.latest_scr_mg_dl or patient.baseline_scr_mg_dl
            if ref_scr is not None and abs(num - ref_scr) >= 2.5:
                range_alerts.append(
                    f"Delta guard: Proposed SCr {num:.2f} mg/dL shifts sharply from chart SCr {ref_scr:.2f} mg/dL — verify specimen & units before committing."
                )

    # 2. Evaluate medications against Patient renal context using Knowledge Graph triples
    aki_stage = 0
    egfr_val: float | None = None
    active_rrt = False
    if patient is not None:
        kdigo_ev = evaluate_kdigo_aki(patient)
        aki_stage = int(kdigo_ev.overall_stage or 0)
        egfr_val = compute_ckd_epi_2021_egfr(
            kdigo_ev.latest_scr_mg_dl, patient.age_years, patient.sex
        )
        active_rrt = any(r.status == "Active" for r in patient.rrt_orders)

    lower_drugs = " ".join(matched_drugs).lower()
    for drug_txt in matched_drugs:
        drug_head = drug_txt.split("(")[0].strip()
        triples = kg.query(drug_head, limit=4)
        for t in triples:
            grounded_triples.append(t.format_citation())
        if aki_stage >= 1 or (egfr_val is not None and egfr_val < 60.0) or active_rrt:
            ctx = f"AKI Stage {aki_stage}" if aki_stage >= 1 else (
                f"Active RRT" if active_rrt else f"eGFR {egfr_val} mL/min/1.73m2"
            )
            drug_alerts.append(
                f"KG Renal Guardrail ({drug_head} + {ctx}): verify dose/hold rule per RENAL_DRUG_LEXICON."
            )

    if "vancomycin" in lower_drugs and ("piperacillin" in lower_drugs or "tazobactam" in lower_drugs):
        pair_triples = [
            t.format_citation()
            for t in kg.triples
            if t.predicate == "additive_nephrotoxicity_with"
        ]
        grounded_triples.extend(pair_triples)
        drug_alerts.append(
            "KG Synergy Alert: Concurrent Vancomycin + Piperacillin-Tazobactam increases additive AKI risk [RENAL_DRUG_LEXICON]."
        )

    # Deduplicate cleanly while preserving order
    grounded_unique = list(dict.fromkeys(grounded_triples))
    return KGVerificationReport(
        is_grounded=(len(range_alerts) == 0),
        grounded_triples=grounded_unique,
        hallucination_or_range_alerts=range_alerts,
        drug_contraindication_alerts=drug_alerts,
    )
