"""Generate real open-access ward records (MIMIC-IV Demo v2.2 & UCI CKD) and parser test fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

from data.public_benchmarks.build_real_showcase import build_real_showcase_records

DEMO_DIR = Path(__file__).resolve().parent


def generate_sample_lab_pdf(output_path: Path) -> Path:
    """Create a selectable-text PDF lab report fixture referencing real MIMIC-10006053."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    lines = [
        ("NEPHROLOGY & CRITICAL CARE LAB REPORT (OCR TEST FIXTURE)", 48, 52, 14),
        ("Based on Open Public Case: PhysioNet MIMIC-IV Demo v2.2 (De-Identified)", 48, 72, 9),
        ("UHID: MIMIC-10006053   |   Unit: Medical ICU (Bed MICU-07)", 48, 92, 10),
        ("Specimen Collection: 06-12-2026 11:30 IST   |   Sample ID: LAB-2026-88412", 48, 110, 10),
        ("-" * 78, 48, 130, 10),
        ("TEST PARAMETER                 RESULT       UNIT        REFERENCE RANGE", 48, 152, 10),
        ("-" * 78, 48, 168, 10),
        ("Serum Creatinine (SCr)         2.60         mg/dL       0.70 - 1.30", 48, 192, 11),
        ("Serum Potassium (K+)           5.4          mEq/L       3.50 - 5.10", 48, 214, 11),
        ("Serum Bicarbonate (HCO3-)      18.5         mEq/L       22.0 - 28.0", 48, 236, 11),
        ("Blood Urea (BUN)               44.0         mg/dL       7.0 - 20.0", 48, 258, 11),
        ("Estimated Glomerular Filt.     Information unavailable (Confirm baseline/weight)", 48, 286, 10),
        ("-" * 78, 48, 310, 10),
        ("Note: OCR parser fixture — requires clinician HITL verification before chart commit.", 48, 336, 9),
    ]
    for text, x, y, size in lines:
        page.insert_text((x, y), text, fontsize=size, fontname="helv")
    doc.save(str(output_path))
    doc.close()
    return output_path


def generate_sample_doctor_slip_png(output_path: Path) -> Path:
    """Render a crisp 920x620 clinical progress slip PNG referencing MIMIC-10018081."""
    img = Image.new("RGB", (920, 620), color=(250, 252, 255))
    draw = ImageDraw.Draw(img)
    font_lg = ImageFont.load_default(size=22)
    font_md = ImageFont.load_default(size=16)

    draw.rectangle([20, 20, 900, 110], outline=(14, 116, 144), width=3, fill=(240, 249, 255))
    draw.text((38, 32), "CRITICAL CARE NEPHROLOGY PROGRESS SLIP (OCR FIXTURE)", fill=(15, 41, 66), font=font_lg)
    draw.text((40, 66), "UHID: MIMIC-10018081   Bed: SICU-04   Date: 06-12-2026 13:15 IST", fill=(30, 41, 59), font=font_md)

    draw.rectangle([20, 130, 900, 310], outline=(51, 65, 85), width=2)
    draw.text((38, 148), "Serum Creatinine: 1.5 mg/dL   |   Potassium: 4.9 mEq/L", fill=(15, 23, 42), font=font_md)
    draw.text((38, 185), "HCO3: 21.0 mEq/L   |   Urine Output (6h): 42 mL/hr", fill=(15, 23, 42), font=font_md)
    draw.text((38, 222), "Diagnosis: Trauma SICU — Post-Operative Nephrotoxin Stewardship", fill=(15, 23, 42), font=font_md)
    draw.text((38, 259), "Stage: KDIGO Stage 1 AKI (+0.3 mg/dL 48h rise)", fill=(15, 23, 42), font=font_md)

    draw.rectangle([20, 330, 900, 580], outline=(180, 83, 9), width=2, fill=(255, 251, 235))
    draw.text((38, 348), "RX ORDERS (REVIEW FOR RENAL TOXICITY):", fill=(146, 64, 14), font=font_lg)
    draw.text((42, 392), "1. Inj. Vancomycin 750 mg IV [RENAL TROUGH & DOSE CHECK]", fill=(15, 23, 42), font=font_md)
    draw.text((42, 430), "2. Inj. Piperacillin-Tazobactam 4.5 g IV Q8H [ADJUST PER eGFR]", fill=(15, 23, 42), font=font_md)
    draw.text((42, 468), "3. Inj. Ketorolac (NSAID) 15 mg IV [HOLD IN AKI / STEP-DOWN]", fill=(185, 28, 28), font=font_md)
    draw.text((42, 512), "Signature: Surgical ICU Resident  |  Ref: PhysioNet MIMIC-IV 10018081", fill=(71, 85, 105), font=font_md)

    img.save(str(output_path))
    return output_path


def generate_sample_hl7_oru(output_path: Path) -> Path:
    """Create a valid HL7 v2.5 ORU^R01 fixture referencing real MIMIC-10025612."""
    msg = (
        "MSH|^~\\&|LIS|RENAL_HOSP|RENALCARE|SICU|20261206143000||ORU^R01|MSG1001|P|2.5\r\n"
        "PID|1||MIMIC-10025612^^^MIMIC_IV_DEMO||MIMIC^SUBJECT_10025612||19430101|M\r\n"
        "OBR|1||ORD9001|RENAL^Renal Metabolic Panel|||20261206142500\r\n"
        "OBX|1|NM|2160-0^Serum Creatinine^LN||2.45|mg/dL|0.70-1.30|H|||F\r\n"
        "OBX|2|NM|2823-3^Serum Potassium^LN||5.3|mEq/L|3.5-5.1|H|||F\r\n"
        "OBX|3|NM|1963-8^Serum Bicarbonate^LN||18.2|mEq/L|22.0-28.0|L|||F\r\n"
    )
    output_path.write_text(msg, encoding="utf-8")
    return output_path


def seed_all() -> Path:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    records = build_real_showcase_records()
    payload = [p.model_dump(mode="json") for p in records]
    out_json = DEMO_DIR / "clinical_records.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    generate_sample_lab_pdf(DEMO_DIR / "sample_lab_report.pdf")
    generate_sample_doctor_slip_png(DEMO_DIR / "sample_doctor_slip.png")
    generate_sample_hl7_oru(DEMO_DIR / "sample_hl7_oru.txt")
    return out_json


if __name__ == "__main__":
    p = seed_all()
    print(f"Generated real-world clinical records -> {p}")
