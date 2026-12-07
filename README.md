# RenalCare OS — Critical Care & Longitudinal Renal Prototype

Interactive Python & Streamlit critical-care nephrology workspace paired with a decoupled FastAPI backend (`api/main.py`), local HL7 MLLP gateway (`integrations/mllp_gateway.py`), and public renal benchmark validation.

> **Safety & Provenance Notice:**
> All curated showcase patients across Medical ICU, Surgical ICU, Transplant ICU, and Nephrology OPD are extracted strictly from de-identified open-access datasets under `data/public_benchmarks/` (**PhysioNet MIMIC-IV Clinical Database Demo v2.2**, PDDL v1.0; **UCI Chronic Kidney Disease India Cohort ID 336**, CC BY 4.0) with **zero synthetic ward patients**. Unconfigured external hardware bridges (bedside telemetry waveforms, ABDM consent previews, or sample OCR/HL7 parser fixtures) remain explicitly labelled. All calculations are decision-support displays only.

---

## Core Capabilities

- **Department-Scoped RBAC Login & Isolation (`services/auth_service.py`):**
  - Local PBKDF2-HMAC-SHA256 demo login across 6 clinical/quality accounts (`L2`–`L4`) plus a dedicated Developer account:
    - `dr_mehta` / PIN `0000` (`L4`, Consultant Nephrologist — all renal units)
    - `dr_nair_sicu` / PIN `1111` (`L3`, ICU Resident — Surgical ICU only)
    - `rn_priya_micu` / PIN `2222` (`L2`, ICU Nurse — Medical ICU only)
    - `pharm_verma` / PIN `3333` (`L3`, Clinical Pharmacist — MOM renal drug stewardship)
    - `coord_kapoor` / PIN `4444` (`L3`, Transplant Coordinator — Transplant ICU & THOTA/NOTTO only)
    - `nabh_rao` / PIN `5555` (`L4`, NABH Quality Lead — de-identified governance & audit exports only)
    - `dev_admin` / PIN `9999` (`L4`, Developer / System Admin — Interoperability, MLLP Gateway & `.env` API configuration only; zero clinical chart access)
  - Dynamic sidebar links, patient lists, dev integration panels, and page routes strictly enforce role clearance (`403` guard + audit logging).
- **Dashboard Patient Admission, Spatial Ward Bed Map & RRT Search (`app.py`, `pages/01_ICU_Kidney_Board.py`, `pages/03_RRT_and_Drug_Guardrails.py`):**
  - Roles cleared for patient care (`ICU Nurse`, `ICU Resident`, `Consultant Nephrologist`) can admit new patients (`Add Patient`), log bedside/lab reads (`Log Read`), inspect compact spatial ward bed icons (`Empty` vs `In Use` modals), and search/select patients by UHID/Name/Bed in `RRT & Meds` to track chronological RRT sessions & administered medications.
  - Every admission and manual read appends to `immutable_clinical_ledger` protected by SQLite `BEFORE UPDATE` and `BEFORE DELETE` abort triggers.
- **Dual Light & Dark Clinical HUD (`components/ui_helpers.py`, `components/charts.py`):**
  - Live `Dark` / `Light` theme switcher in the sidebar syncing cards, responsive HTML tables, animated SVG pulse waveforms, and Plotly trajectories / radial gauges.
- **Integrations & Local MLLP HL7 TCP Gateway (`integrations/`):**
  - Built-in local HL7 v2 MLLP TCP Server (`integrations/mllp_gateway.py`, default `127.0.0.1:2575`) with loopback `ACK^R01` testing.
  - Interactive `.env` configurator & local TCP port diagnostics (`LM Studio :1234`, `Ollama :11434`, `n8n :5678`, `MLLP :2575`) plus exportable `integrations/n8n_renalcare_workflow.json`.
  - Unconfigured external endpoints (`CLOUD_VLM_BASE_URL`, `ABDM_CLIENT_ID`/`ABDM_BASE_URL`, `N8N_WEBHOOK_URL`) transparently report **`Integration not configured`** without fabricating live connections.
- **Real-World Public Clinical Benchmarks (`services/public_benchmark_service.py`):**
  - Verified automated tests & UI explorer across **400 UCI Chronic Kidney Disease** records (preserving `?` missing labs cleanly without zero-imputation) and **140 PhysioNet MIMIC-IV Demo v2.2 ICU stays** (100 real de-identified ICU subjects with timestamped blood creatinine, OMR weights, and urine output).

---

## Verification & Startup

```powershell
# Launch Streamlit app
streamlit run app.py

# Launch decoupled FastAPI backend (port 8000)
uvicorn api.main:app --reload

# Run full pytest + AppTest verification suite
python -m pytest -v
```
