"""Labelled simulated bedside ICU monitor & dialysis machine telemetry generator."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from models.schemas import PatientRecord
from services.clinical_service import evaluate_kdigo_aki


def get_simulated_bedside_telemetry(patient: PatientRecord) -> dict[str, Any]:
    """Return explicitly simulated Philips/Mindray vitals and dialysis status when hardware gateway is unconfigured."""
    seed = int(hashlib.sha256(patient.uhid.encode("utf-8")).hexdigest()[:8], 16)
    active_rrt = next((r for r in patient.rrt_orders if r.status == "Active"), None)

    kdigo = evaluate_kdigo_aki(patient)

    # Deterministic, clinically coherent simulated waveforms keyed to patient KDIGO severity
    if (kdigo.overall_stage or 0) >= 3 or active_rrt is not None:
        hr, sbp, dbp, spo2, temp = 110, 94, 58, 94, 38.0
    elif kdigo.overall_stage == 2:
        hr, sbp, dbp, spo2, temp = 96, 108, 66, 96, 37.4
    elif kdigo.overall_stage == 0:
        hr, sbp, dbp, spo2, temp = 76, 122, 76, 99, 36.8
    else:
        hr = 74 + (seed % 22)
        sbp = 112 + (seed % 18)
        dbp = 66 + (seed % 12)
        spo2 = 96 + (seed % 4)
        temp = round(36.7 + (seed % 7) * 0.1, 1)

    map_mmhg = round((sbp + 2 * dbp) / 3.0)

    rrt_telemetry: dict[str, Any] | None = None
    if active_rrt is not None:
        rrt_telemetry = {
            "machine_label": "Fresenius / Renalyx Simulated Telemetry Interface",
            "modality": active_rrt.modality,
            "blood_flow_qb_ml_min": 150 if active_rrt.modality == "CRRT" else 220,
            "tmp_mmhg": 145 if active_rrt.filter_hours > 24 else 88,
            "filter_runtime_h": active_rrt.filter_hours,
            "anticoagulation": active_rrt.anticoagulation,
            "status_note": "DEMO / SIMULATED TELEMETRY — Not connected to physical machine.",
        }

    return {
        "provenance": "DEMO / SIMULATED DATA — Integration not configured (No live Philips IntelliVue / Mindray HL7 bridge)",
        "vendor_profile": "Philips IntelliVue / Mindray BeneView (Simulated Adapter)",
        "bed_number": patient.bed_number,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "heart_rate_bpm": hr,
        "bp_mmhg": f"{sbp}/{dbp}",
        "map_mmhg": map_mmhg,
        "spo2_pct": spo2,
        "temp_c": temp,
        "rrt_telemetry": rrt_telemetry,
    }
