# Open-Access Real-World Clinical Benchmark Datasets

These datasets are stored strictly as **read-only external validation fixtures** under `data/public_benchmarks/`, separate from the synthetic ward fixtures in `data/demo/`.

1. **UCI Chronic Kidney Disease Dataset (ID 336)**
   - **Source:** Rubini L, Soundarapandian P, Eswaran P. *Chronic Kidney Disease*, UCI Machine Learning Repository (Apollo Hospitals India cohort, 2015).
   - **URL:** https://archive.ics.uci.edu/dataset/336/chronic+kidney+disease
   - **License:** CC BY 4.0
   - **Size / Scope:** 400 clinical records (250 CKD, 150 Not-CKD), including missing `?` fields preserved honestly without zero-imputation. Note: patient sex and numeric uACR (mg/g) are absent in the dataset; eGFR validation computes explicit Female/Male bounds cleanly.

2. **MIMIC-IV Clinical Database Demo v2.2**
   - **Source:** Johnson A, Bulgarelli L, Pollard T, Horng S, Celi LA, Mark R. *MIMIC-IV Clinical Database Demo (version 2.2)*. PhysioNet (2023).
   - **URL:** https://physionet.org/content/mimic-iv-demo/2.2/
   - **License:** Open Data Commons Public Domain Dedication and License (PDDL v1.0)
   - **Size / Scope:** 100 de-identified real ICU patients (140 ICU stays) with timestamped blood creatinine, electrolytes, outpatient weights (`omr.csv.gz`), and urine `outputevents.csv.gz`.
