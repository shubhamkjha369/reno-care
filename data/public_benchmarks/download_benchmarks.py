"""Download and extract open public de-identified renal datasets (UCI CKD + PhysioNet MIMIC-IV Demo v2.2)."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path
import httpx

BENCH_DIR = Path(__file__).resolve().parent

UCI_CKD_URL = "https://archive.ics.uci.edu/static/public/336/chronic+kidney+disease.zip"
MIMIC_BASE = "https://physionet.org/files/mimic-iv-demo/2.2"
MIMIC_FILES = [
    ("hosp/patients.csv.gz", "mimic_patients.csv.gz"),
    ("hosp/d_labitems.csv.gz", "mimic_d_labitems.csv.gz"),
    ("hosp/labevents.csv.gz", "mimic_labevents.csv.gz"),
    ("hosp/omr.csv.gz", "mimic_omr.csv.gz"),
    ("hosp/prescriptions.csv.gz", "mimic_prescriptions.csv.gz"),
    ("hosp/diagnoses_icd.csv.gz", "mimic_diagnoses_icd.csv.gz"),
    ("hosp/d_icd_diagnoses.csv.gz", "mimic_d_icd_diagnoses.csv.gz"),
    ("icu/icustays.csv.gz", "mimic_icustays.csv.gz"),
    ("icu/d_items.csv.gz", "mimic_d_items.csv.gz"),
    ("icu/outputevents.csv.gz", "mimic_outputevents.csv.gz"),
    ("icu/inputevents.csv.gz", "mimic_inputevents.csv.gz"),
    ("icu/procedureevents.csv.gz", "mimic_procedureevents.csv.gz"),
    ("icu/chartevents.csv.gz", "mimic_chartevents.csv.gz"),
]


def download_all() -> None:
    BENCH_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(trust_env=False, timeout=90.0, follow_redirects=True) as client:
        uci_zip = BENCH_DIR / "uci_ckd.zip"
        if not list(BENCH_DIR.rglob("chronic_kidney_disease.arff")):
            r = client.get(UCI_CKD_URL)
            r.raise_for_status()
            uci_zip.write_bytes(r.content)
            with zipfile.ZipFile(uci_zip, "r") as zf:
                zf.extractall(BENCH_DIR)
            rar_file = BENCH_DIR / "Chronic_Kidney_Disease.rar"
            if rar_file.exists():
                subprocess.run(["tar", "-xf", str(rar_file), "-C", str(BENCH_DIR)], check=True)

        mimic_dir = BENCH_DIR / "mimic_iv_demo"
        mimic_dir.mkdir(parents=True, exist_ok=True)
        for rel_url, out_name in MIMIC_FILES:
            out_path = mimic_dir / out_name
            if not out_path.exists():
                r = client.get(f"{MIMIC_BASE}/{rel_url}")
                r.raise_for_status()
                out_path.write_bytes(r.content)
                print(f"Downloaded {out_name} ({len(r.content)} bytes)")


if __name__ == "__main__":
    download_all()
