"""Tests for RenalCare Clinical & Security Knowledge Graph hallucination guards."""

from services.agent_service import start_ocr_intake_workflow
from services.knowledge_graph_service import (
    get_kg_summary,
    query_knowledge_graph,
    verify_clinical_proposal_with_kg,
)
from services.ocr_service import analyze_clinical_document, load_demo_asset_bytes
from services.patient_service import get_patient


def test_knowledge_graph_summary_and_queries():
    summary = get_kg_summary()
    assert summary["triple_count"] >= 60
    assert summary["node_count"] >= 40
    assert "medication" in summary["categories"]
    assert "security" in summary["categories"]

    vanco = query_knowledge_graph("Vancomycin", limit=12)
    assert any("Glycopeptide Antibiotic" in t.object for t in vanco)
    assert any(t.predicate == "additive_nephrotoxicity_with" for t in vanco)

    rbac = query_knowledge_graph("Developer / System Admin", limit=4)
    assert any("interoperability" in t.object for t in rbac)


def test_knowledge_graph_blocks_hallucinated_out_of_range_values():
    pt = get_patient("MIMIC-10006053")
    report = verify_clinical_proposal_with_kg(
        proposed_updates={"scr_mg_dl": 85.0, "potassium_meq_l": 18.0},
        matched_drugs=[],
        patient=pt,
    )
    assert report.is_grounded is False
    assert len(report.hallucination_or_range_alerts) == 2
    assert any("(SCr)=85.0" in a for a in report.hallucination_or_range_alerts)
    assert any("Potassium (K+)=18.0" in a for a in report.hallucination_or_range_alerts)


def test_knowledge_graph_catches_vancomycin_piptaz_synergy_in_aki():
    pt = get_patient("MIMIC-10018081")
    report = verify_clinical_proposal_with_kg(
        proposed_updates={"scr_mg_dl": 1.6},
        matched_drugs=[
            "Vancomycin (Glycopeptide Antibiotic)",
            "Piperacillin-Tazobactam (Beta-Lactam Antibiotic)",
        ],
        patient=pt,
    )
    assert report.is_grounded is True
    assert any("Synergy Alert" in a for a in report.drug_contraindication_alerts)
    assert any("additive_nephrotoxicity_with" in c for c in report.grounded_triples)


def test_hitl_workflow_attaches_kg_grounding_citations():
    fname, fbytes = load_demo_asset_bytes("data/demo/sample_doctor_slip.png")
    analysis = analyze_clinical_document(fname, fbytes, "Doctor Slip / Prescription")
    sess = start_ocr_intake_workflow(analysis, fname, actor_role="ICU Resident / Intensivist")
    payload = sess["interrupt_payload"]
    assert payload.get("kg_grounded_facts")
    assert any("RENAL_DRUG_LEXICON" in f for f in payload["kg_grounded_facts"])
