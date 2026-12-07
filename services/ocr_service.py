"""Cloud OCR, PDF text extraction, OpenCV region detection, and clinical slip parsing."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
import numpy as np
from PIL import Image, ImageDraw

try:
    import cv2  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - headless container fallback if OpenCV native lib fails
    cv2 = None  # type: ignore[assignment]

try:
    import pymupdf
except Exception:  # pragma: no cover - optional PDF fallback
    pymupdf = None  # type: ignore[assignment]

from models.schemas import ExtractedFieldItem, OCRDocumentExtraction
from services.clinical_service import match_renal_risk_drugs
from utils.configuration import (
    PROJECT_ROOT,
    AppConfig,
    SlidingWindowRateLimiter,
    WorkspaceSandbox,
    validate_text_input,
)

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
ALLOWED_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}

_OCR_RATE_LIMITER = SlidingWindowRateLimiter(max_requests=40, window_seconds=60.0)
_SANDBOX = WorkspaceSandbox(PROJECT_ROOT)
_DEMO_SLIP_PATH = PROJECT_ROOT / "data" / "demo" / "sample_doctor_slip.png"

# Exact fixture text rendered onto data/demo/sample_doctor_slip.png by seed_generator.py
_DEMO_SLIP_CANONICAL_TEXT = "\n".join(
    [
        "CRITICAL CARE NEPHROLOGY PROGRESS SLIP (OCR FIXTURE)",
        "UHID: MIMIC-10018081 Bed: SICU-04 Date: 06-12-2026 13:15 IST",
        "Serum Creatinine: 1.5 mg/dL | Potassium: 4.9 mEq/L",
        "HCO3: 21.0 mEq/L | Urine Output (6h): 42 mL/hr",
        "1. Inj. Vancomycin 750 mg IV [RENAL TROUGH & DOSE CHECK]",
        "2. Inj. Piperacillin-Tazobactam 4.5 g IV Q8H [ADJUST PER eGFR]",
        "3. Inj. Ketorolac (NSAID) 15 mg IV [HOLD IN AKI / STEP-DOWN]",
    ]
)


@dataclass
class OCRAnalysisResult:
    """Bundled extraction metadata, annotated preview PNG bytes, and parsed text."""

    extraction: OCRDocumentExtraction
    annotated_image_bytes: bytes | None
    raw_text: str
    detected_regions_xywh: list[tuple[int, int, int, int]]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _demo_slip_sha256() -> str | None:
    if _DEMO_SLIP_PATH.exists():
        return _sha256_bytes(_DEMO_SLIP_PATH.read_bytes())
    return None


def _encode_pil_png(pil_img: Image.Image) -> bytes:
    buf = io.BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


def _detect_regions_pil(
    img_rgb: np.ndarray,
) -> tuple[float, int, int, list[tuple[int, int, int, int]], bytes]:
    """Pure Pillow + NumPy fallback for sharpness estimation and region box detection."""
    height, width = img_rgb.shape[:2]
    gray = (
        0.299 * img_rgb[..., 0].astype(np.float64)
        + 0.587 * img_rgb[..., 1].astype(np.float64)
        + 0.114 * img_rgb[..., 2].astype(np.float64)
    )
    if height > 2 and width > 2:
        lap = (
            -4.0 * gray[1:-1, 1:-1]
            + gray[:-2, 1:-1]
            + gray[2:, 1:-1]
            + gray[1:-1, :-2]
            + gray[1:-1, 2:]
        )
        sharpness = round(float(np.var(lap)), 2)
    else:
        sharpness = 0.0

    # Horizontal & vertical finite-difference gradient energy to detect printed text bands
    grad = np.zeros_like(gray)
    if width > 1:
        grad[:, 1:] += np.abs(np.diff(gray, axis=1))
    if height > 1:
        grad[1:, :] += np.abs(np.diff(gray, axis=0))

    row_energy = grad.mean(axis=1)
    active_rows = row_energy > max(6.0, float(np.mean(row_energy)) * 1.15)
    min_area = max(900, int(0.002 * width * height))

    # Group nearby active text rows separated by <= 4px blank gaps into distinct region boxes
    boxes: list[tuple[int, int, int, int]] = []
    idx_row = 0
    while idx_row < height:
        if not active_rows[idx_row]:
            idx_row += 1
            continue
        y0 = idx_row
        last_active = idx_row
        gap = 0
        idx_row += 1
        while idx_row < height:
            if active_rows[idx_row]:
                last_active = idx_row
                gap = 0
            else:
                gap += 1
                if gap > 4:
                    break
            idx_row += 1
        y1 = min(height - 1, last_active + 2)
        band = grad[y0 : y1 + 1, :]
        col_mask = band.max(axis=0) > 12.0
        active_cols = np.flatnonzero(col_mask)
        if active_cols.size > 0:
            x0 = max(0, int(active_cols[0]) - 6)
            x1 = min(width - 1, int(active_cols[-1]) + 6)
            w = int(x1 - x0 + 1)
            h = int(y1 - max(0, y0 - 2) + 1)
            y_box = max(0, y0 - 2)
            if w * h >= min_area and w >= 40 and h >= 18:
                boxes.append((x0, y_box, w, h))

    boxes.sort(key=lambda b: (b[1], b[0]))

    annotated = Image.fromarray(img_rgb)
    draw = ImageDraw.Draw(annotated)
    for idx, (x, y, w, h) in enumerate(boxes[:20], start=1):
        draw.rectangle([x, y, x + w, y + h], outline=(14, 116, 144), width=2)
        draw.text((x + 4, max(4, y + 4)), f"R{idx}", fill=(15, 41, 66))

    return sharpness, int(width), int(height), boxes, _encode_pil_png(annotated)


def _detect_regions_opencv(
    img_bgr: np.ndarray,
) -> tuple[float, int, int, list[tuple[int, int, int, int]], bytes]:
    """Run real OpenCV Laplacian sharpness scoring and rectangular/line contour detection."""
    height, width = img_bgr.shape[:2]
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    sharpness = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 2)

    # Edge & morphological box detection for clinical slip sections / text bands
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blurred, 40, 140)
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (15, 5))
    closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel)

    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[tuple[int, int, int, int]] = []
    min_area = max(900, int(0.002 * width * height))
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if w * h >= min_area and w >= 40 and h >= 18:
            boxes.append((int(x), int(y), int(w), int(h)))

    boxes.sort(key=lambda b: (b[1], b[0]))

    annotated = img_bgr.copy()
    for idx, (x, y, w, h) in enumerate(boxes[:20], start=1):
        cv2.rectangle(annotated, (x, y), (x + w, y + h), (14, 116, 144), 2)
        label = f"R{idx}"
        cv2.putText(
            annotated,
            label,
            (x + 4, max(14, y + 16)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (15, 41, 66),
            2,
            cv2.LINE_AA,
        )

    ok, enc = cv2.imencode(".png", annotated)
    annotated_bytes = enc.tobytes() if ok else b""
    return sharpness, int(width), int(height), boxes, annotated_bytes


def parse_clinical_text_fields(
    raw_text: str,
    word_boxes: list[tuple[float, float, float, float, str]] | None = None,
    fallback_boxes: list[tuple[int, int, int, int]] | None = None,
    default_confidence: float = 0.91,
) -> tuple[list[ExtractedFieldItem], list[str]]:
    """Deterministically extract structured renal labs, vitals, and drugs from text."""
    text = raw_text or ""
    fields: list[ExtractedFieldItem] = []

    def _find_box(needle: str, fallback_idx: int) -> tuple[int, int, int, int] | None:
        if word_boxes:
            low = needle.lower()
            for x0, y0, x1, y1, word in word_boxes:
                if low in str(word).lower():
                    return (int(x0 * 2.0), int(y0 * 2.0), max(20, int((x1 - x0) * 2.0)), max(14, int((y1 - y0) * 2.0)))
        if fallback_boxes:
            return fallback_boxes[min(fallback_idx, len(fallback_boxes) - 1)]
        return None

    patterns: list[tuple[str, str, str, str, int]] = [
        ("UHID", r"(?:UHID|Patient\s*ID)\s*[:#-]?\s*([A-Z0-9-]{4,30})", "", "uhid", 0),
        ("Serum Creatinine (SCr)", r"(?:Serum\s+Creatinine(?:\s*\(SCr\))?|SCr)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mg/dL)?", "mg/dL", "creatinine", 1),
        ("Potassium (K+)", r"(?:Potassium(?:\s*\(K\+\))?|K\+)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mEq/L|mmol/L)?", "mEq/L", "potassium", 1),
        ("Bicarbonate (HCO3-)", r"(?:Bicarbonate(?:\s*\(HCO3-\))?|HCO3-?)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mEq/L|mmol/L)?", "mEq/L", "bicarbonate", 1),
        ("Urine ACR (uACR)", r"(?:Urine\s+ACR(?:\s*\(uACR\))?|uACR)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mg/g)?", "mg/g", "acr", 1),
        ("Blood Urea", r"(?:Blood\s+Urea|BUN)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*(?:mg/dL)?", "mg/dL", "urea", 1),
        ("Urine Output Rate", r"(?:Urine\s+Output(?:\s*\([^)]+\))?)\s*[:=]?\s*(\d+(?:\.\d+)?)\s*mL/h(?:r)?", "mL/h", "urine", 1),
        ("Net Fluid Balance", r"(?:Net\s+Fluid\s+Balance)\s*[:=]?\s*([+-]?\d+(?:\.\d+)?)\s*mL", "mL", "balance", 1),
    ]

    for label, pat, unit, key_hint, box_idx in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            needs_review = label in ("UHID", "Serum Creatinine (SCr)", "Potassium (K+)") or default_confidence < 0.9
            fields.append(
                ExtractedFieldItem(
                    field_name=label,
                    extracted_value=val,
                    unit=unit,
                    confidence=default_confidence,
                    bbox_xywh=_find_box(key_hint, box_idx),
                    needs_review=needs_review,
                )
            )

    # Extract medication lines for renal-risk drug matcher
    candidate_lines = [line.strip() for line in text.splitlines() if line.strip()]
    drug_hits = match_renal_risk_drugs(candidate_lines)
    matched_drugs = [f"{d['generic_name']} ({d['category']})" for d in drug_hits]

    for idx, d in enumerate(drug_hits):
        fields.append(
            ExtractedFieldItem(
                field_name=f"Renal-Risk Medication #{idx + 1}",
                extracted_value=d["matched_input"],
                unit=d["generic_name"],
                confidence=round(min(default_confidence, 0.88), 2),
                bbox_xywh=_find_box(d["generic_name"].split()[0], 2),
                needs_review=True,
            )
        )

    # Check if SLED/CRRT order mentioned
    if re.search(r"\b(SLED|CRRT|IHD|Dialysis)\b", text, flags=re.IGNORECASE):
        rrt_match = re.search(r"([^\n]*(?:SLED|CRRT|IHD|Dialysis)[^\n]*)", text, flags=re.IGNORECASE)
        if rrt_match:
            fields.append(
                ExtractedFieldItem(
                    field_name="Dialysis / RRT Order Mention",
                    extracted_value=rrt_match.group(1).strip(),
                    unit="",
                    confidence=0.84,
                    bbox_xywh=_find_box("sled", 2),
                    needs_review=True,
                )
            )

    return fields, matched_drugs


def _try_cloud_vlm_ocr(
    image_bytes: bytes,
    doc_type: Literal["Printed Lab Report", "Doctor Slip / Prescription", "ICU Flowsheet Photo"],
    cfg: AppConfig,
) -> tuple[list[ExtractedFieldItem], list[str], str, list[str]]:
    """Call OpenAI-compatible Cloud VLM endpoint when configured in .env; never fabricates on failure."""
    b64 = base64.b64encode(image_bytes).decode("ascii")
    prompt = (
        "Extract clinical renal values from this image as strict JSON with keys: "
        'uhid (str|null), scr_mg_dl (float|null), potassium_meq_l (float|null), '
        'bicarbonate_meq_l (float|null), uacr_mg_g (float|null), uo_ml_h (float|null), '
        'net_balance_ml (float|null), medications (list[str]), warnings (list[str]). '
        "Return null for any unreadable or missing value. Do NOT guess."
    )
    endpoint = f"{cfg.cloud_vlm_base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg.cloud_vlm_api_key:
        headers["Authorization"] = f"Bearer {cfg.cloud_vlm_api_key}"
    payload = {
        "model": cfg.cloud_vlm_model,
        "temperature": 0.0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }
        ],
    }

    is_local = "127.0.0.1" in endpoint or "localhost" in endpoint
    with httpx.Client(trust_env=not is_local, timeout=25.0) as client:
        resp = client.post(endpoint, headers=headers, json=payload)
    resp.raise_for_status()
    data = resp.json()
    raw_content = data["choices"][0]["message"]["content"]
    json_match = re.search(r"\{.*\}", raw_content, flags=re.DOTALL)
    if not json_match:
        raise ValueError("Cloud VLM response did not contain valid JSON.")
    parsed: dict[str, Any] = json.loads(json_match.group(0))

    synthetic_lines: list[str] = []
    if parsed.get("uhid"):
        synthetic_lines.append(f"UHID: {parsed['uhid']}")
    if parsed.get("scr_mg_dl") is not None:
        synthetic_lines.append(f"Serum Creatinine: {parsed['scr_mg_dl']} mg/dL")
    if parsed.get("potassium_meq_l") is not None:
        synthetic_lines.append(f"Potassium: {parsed['potassium_meq_l']} mEq/L")
    if parsed.get("bicarbonate_meq_l") is not None:
        synthetic_lines.append(f"Bicarbonate: {parsed['bicarbonate_meq_l']} mEq/L")
    if parsed.get("uacr_mg_g") is not None:
        synthetic_lines.append(f"Urine ACR: {parsed['uacr_mg_g']} mg/g")
    if parsed.get("uo_ml_h") is not None:
        synthetic_lines.append(f"Urine Output: {parsed['uo_ml_h']} mL/hr")
    if parsed.get("net_balance_ml") is not None:
        synthetic_lines.append(f"Net Fluid Balance: {parsed['net_balance_ml']} mL")
    for med in parsed.get("medications") or []:
        synthetic_lines.append(str(med))

    raw_text = "\n".join(synthetic_lines)
    fields, matched_drugs = parse_clinical_text_fields(raw_text, default_confidence=0.82)
    warnings = [str(w) for w in (parsed.get("warnings") or [])]
    warnings.append(f"Extracted via Cloud VLM ({cfg.cloud_vlm_model}) — clinician HITL verification required.")
    return fields, matched_drugs, raw_text, warnings


def analyze_clinical_document(
    filename: str,
    file_bytes: bytes,
    document_type: Literal["Printed Lab Report", "Doctor Slip / Prescription", "ICU Flowsheet Photo"],
    manual_transcript_override: str | None = None,
    rate_limit_key: str = "ocr_default",
) -> OCRAnalysisResult:
    """Validate document bytes, run OpenCV/PyMuPDF inspection, and extract structured renal fields."""
    _OCR_RATE_LIMITER.check(rate_limit_key)

    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}")
    if not file_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise ValueError(f"File exceeds 15 MB limit ({len(file_bytes)} bytes).")

    cfg = AppConfig.load()
    warnings: list[str] = []

    if ext == ".pdf":
        if pymupdf is None:
            raise RuntimeError("PyMuPDF (pymupdf) is required for PDF extraction and is not installed.")
        doc = pymupdf.open(stream=file_bytes, filetype="pdf")
        if len(doc) == 0:
            doc.close()
            raise ValueError("PDF contains zero pages.")
        page = doc[0]
        raw_text = "\n".join(p.get_text("text") for p in doc)
        word_boxes_raw = page.get_text("words")
        word_boxes = [(w[0], w[1], w[2], w[3], str(w[4])) for w in word_boxes_raw]

        # Render 2x preview and draw bounding boxes for matched clinical lines
        pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0))
        img_arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)

        fields, matched_drugs = parse_clinical_text_fields(
            raw_text,
            word_boxes=word_boxes,
            default_confidence=0.96,
        )

        if cv2 is not None:
            img_bgr = cv2.cvtColor(img_arr, cv2.COLOR_RGB2BGR) if pix.n == 3 else cv2.cvtColor(img_arr, cv2.COLOR_RGBA2BGR)
            annotated = img_bgr.copy()
            for idx, item in enumerate(fields, start=1):
                if item.bbox_xywh:
                    x, y, w, h = item.bbox_xywh
                    cv2.rectangle(annotated, (max(0, x - 4), max(0, y - 4)), (x + w + 80, y + h + 4), (14, 116, 144), 2)
                    cv2.putText(
                        annotated,
                        f"F{idx}",
                        (max(2, x - 28), max(14, y + h)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.5,
                        (15, 41, 66),
                        2,
                    )
            ok, enc = cv2.imencode(".png", annotated)
            annotated_bytes = enc.tobytes() if ok else None
        else:
            rgb_view = img_arr[..., :3] if pix.n >= 3 else np.repeat(img_arr[..., :1], 3, axis=2)
            pil_annotated = Image.fromarray(rgb_view.copy())
            draw = ImageDraw.Draw(pil_annotated)
            for idx, item in enumerate(fields, start=1):
                if item.bbox_xywh:
                    x, y, w, h = item.bbox_xywh
                    draw.rectangle([max(0, x - 4), max(0, y - 4), x + w + 80, y + h + 4], outline=(14, 116, 144), width=2)
                    draw.text((max(2, x - 28), max(4, y)), f"F{idx}", fill=(15, 41, 66))
            annotated_bytes = _encode_pil_png(pil_annotated)
        width, height = int(pix.width), int(pix.height)
        sharpness = 999.0  # Born-digital PDF vector render
        doc.close()

        if not raw_text.strip():
            warnings.append("PDF has no selectable text layer (scanned image PDF). Cloud VLM integration required for pixel OCR.")
            extraction = OCRDocumentExtraction(
                document_type=document_type,
                engine_used="PyMuPDF Text Extractor (No embedded text found)",
                is_simulated_fallback=False,
                sharpness_score=sharpness,
                image_width=width,
                image_height=height,
                fields=[],
                matched_renal_drugs=[],
                warnings=warnings,
            )
            return OCRAnalysisResult(extraction, annotated_bytes, "", [])

        if "FIXTURE" in raw_text.upper() or "DEMO" in raw_text.upper():
            warnings.append("FIXTURE DOCUMENT — Parsed directly from embedded PDF text layer (HITL confirmation required).")
        extraction = OCRDocumentExtraction(
            document_type=document_type,
            engine_used="PyMuPDF Direct PDF Text Layer + Regex Schema Parser",
            is_simulated_fallback=False,
            sharpness_score=sharpness,
            image_width=width,
            image_height=height,
            fields=fields,
            matched_renal_drugs=matched_drugs,
            warnings=warnings,
        )
        boxes = [f.bbox_xywh for f in fields if f.bbox_xywh is not None]
        return OCRAnalysisResult(extraction, annotated_bytes, raw_text.strip(), boxes)

    # Raster image pipeline (.png, .jpg, .jpeg, .webp)
    using_opencv = cv2 is not None
    if using_opencv:
        arr = np.frombuffer(file_bytes, dtype=np.uint8)
        img_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img_bgr is None:
            raise ValueError("Unable to decode image file.")
        sharpness, width, height, boxes, annotated_bytes = _detect_regions_opencv(img_bgr)
        detector_label = "OpenCV"
    else:
        try:
            with Image.open(io.BytesIO(file_bytes)) as pil_img:
                img_rgb = np.asarray(pil_img.convert("RGB"), dtype=np.uint8)
        except Exception as exc:
            raise ValueError("Unable to decode image file.") from exc
        sharpness, width, height, boxes, annotated_bytes = _detect_regions_pil(img_rgb)
        detector_label = "Pillow+NumPy Fallback"

    if width < 320 or height < 240:
        warnings.append(f"Low resolution ({width}x{height}px < 320x240px) — please recapture closer to document.")
    if sharpness < 35.0:
        warnings.append(f"Low sharpness detected (Laplacian variance={sharpness:.1f} < 35.0) — verify all digits manually.")

    # Priority 1: User-supplied manual/transcribed slip text alongside image
    if manual_transcript_override and manual_transcript_override.strip():
        clean_text = validate_text_input(manual_transcript_override)
        fields, matched_drugs = parse_clinical_text_fields(
            clean_text,
            fallback_boxes=boxes,
            default_confidence=0.88,
        )
        warnings.append(f"Parsed from clinician-supplied slip transcript alongside {detector_label} region detection.")
        extraction = OCRDocumentExtraction(
            document_type=document_type,
            engine_used=(
                "OpenCV Contour Detector + Clinician Transcript Parser"
                if using_opencv
                else f"{detector_label} Region Detector + Clinician Transcript Parser"
            ),
            is_simulated_fallback=False,
            sharpness_score=sharpness,
            image_width=width,
            image_height=height,
            fields=fields,
            matched_renal_drugs=matched_drugs,
            warnings=warnings,
        )
        return OCRAnalysisResult(extraction, annotated_bytes, clean_text, boxes)

    # Priority 2: Configured Cloud VLM endpoint
    if cfg.is_cloud_vlm_configured:
        try:
            fields, matched_drugs, raw_text, vlm_warnings = _try_cloud_vlm_ocr(file_bytes, document_type, cfg)
            warnings.extend(vlm_warnings)
            extraction = OCRDocumentExtraction(
                document_type=document_type,
                engine_used=f"{detector_label} Pre-Check + Cloud VLM ({cfg.cloud_vlm_model})",
                is_simulated_fallback=False,
                sharpness_score=sharpness,
                image_width=width,
                image_height=height,
                fields=fields,
                matched_renal_drugs=matched_drugs,
                warnings=warnings,
            )
            return OCRAnalysisResult(extraction, annotated_bytes, raw_text, boxes)
        except Exception as exc:
            warnings.append(f"Cloud VLM call failed ({type(exc).__name__}: {exc}). No values fabricated.")

    # Priority 3: Exact synthetic demo doctor slip SHA-256 fixture match
    demo_hash = _demo_slip_sha256()
    if demo_hash and _sha256_bytes(file_bytes) == demo_hash:
        fields, matched_drugs = parse_clinical_text_fields(
            _DEMO_SLIP_CANONICAL_TEXT,
            fallback_boxes=boxes,
            default_confidence=0.89,
        )
        warnings.append(
            f"DEMO / SIMULATED DATA — Cloud VLM endpoint not configured; matched synthetic demo slip fixture alongside live {detector_label} region bounding boxes."
        )
        extraction = OCRDocumentExtraction(
            document_type=document_type,
            engine_used=f"{detector_label} Region Detector + Demo Slip Fixture (Offline; Cloud VLM not configured)",
            is_simulated_fallback=True,
            sharpness_score=sharpness,
            image_width=width,
            image_height=height,
            fields=fields,
            matched_renal_drugs=matched_drugs,
            warnings=warnings,
        )
        return OCRAnalysisResult(extraction, annotated_bytes, _DEMO_SLIP_CANONICAL_TEXT, boxes)

    # Priority 4: Unknown image with no Cloud VLM configured -> honest partial output, zero invented data
    warnings.append(
        "Integration not configured — CLOUD_VLM_BASE_URL is unset and local PaddleOCR is not installed. "
        f"{detector_label} detected {len(boxes)} visual region(s); paste text or edit fields below to record values safely."
    )
    region_placeholders = [
        ExtractedFieldItem(
            field_name=f"Detected Visual Region #{idx}",
            extracted_value="Information unavailable — awaiting manual transcription or Cloud VLM",
            unit="",
            confidence=0.0,
            bbox_xywh=box,
            needs_review=True,
        )
        for idx, box in enumerate(boxes[:6], start=1)
    ]
    extraction = OCRDocumentExtraction(
        document_type=document_type,
        engine_used=f"{detector_label} Quality & Region Detector Only (Cloud VLM Integration Not Configured)",
        is_simulated_fallback=True,
        sharpness_score=sharpness,
        image_width=width,
        image_height=height,
        fields=region_placeholders,
        matched_renal_drugs=[],
        warnings=warnings,
    )
    return OCRAnalysisResult(extraction, annotated_bytes, "", boxes)


def load_demo_asset_bytes(relative_path: str) -> tuple[str, bytes]:
    """Load a synthetic asset safely within WorkspaceSandbox."""
    safe = _SANDBOX.resolve_safe_path(relative_path)
    if not safe.exists():
        raise FileNotFoundError(f"Demo asset not found: {relative_path}")
    return safe.name, safe.read_bytes()
