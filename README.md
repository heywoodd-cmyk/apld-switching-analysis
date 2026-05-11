# APLD Switching Analysis — Type 2 Diabetes

End-to-end Anonymized Patient-Level Data (APLD) workflow on real CMS Medicare claims, with a brand-team-facing tool layer on top.

- **Deliverable:** [`deliverables/client_summary.pptx`](deliverables/client_summary.pptx) — 3-slide insight summary + recommendation
- **Written brief:** [`deliverables/insight_brief.md`](deliverables/insight_brief.md) — 1-page analyst brief
- **Tool:** [`app/streamlit_app.py`](app/streamlit_app.py) — re-sliceable explorer (filter by age, state, comorbidity)
- **Notebook:** [`notebooks/01_switching_analysis.ipynb`](notebooks/01_switching_analysis.ipynb) — full analysis walkthrough
- **Live demo (Streamlit Cloud):** *deploy URL goes here once published*
- **Bring your own data:** the Streamlit app accepts custom `patients.csv` + `rx_fills.csv` uploads — see [Bring your own data](#bring-your-own-data) below

---

## Business question

A Type 2 Diabetes brand team wants to know: among Medicare patients on metformin, what drives initiation of additional or alternative T2D therapies? Which patient comorbidity profiles are associated with which choices, and **where are guideline-concordant patients NOT receiving recommended therapy?**

The deliverable is a 3-slide insight summary plus a recommendation that quantifies the addressable opportunity for the field force.

## Data sources & temporal context

| Source | What it gives us | Time period |
|---|---|---|
| CMS DE-SynPUF Sample 1 — Beneficiary Summary | demographics, state, chronic-condition flags (diabetes, CVD, CKD) | calendar 2008 |
| CMS DE-SynPUF Sample 1 — Outpatient Claims | ICD-9 diagnoses for comorbidity enrichment | 2008–2010 |
| CMS DE-SynPUF Sample 1 — Prescription Drug Events (PDE) | NDC, fill date, days supply | 2008–2010 |
| FDA NDC Directory (`accessdata.fda.gov`) | NDC → active ingredient → drug-class crosswalk | refresh latest |
| CMS Medicare Part D Prescribers (by Provider and Drug) | HCP specialty mix and Rx volume by brand | RY25 / DY2023 (current data) |

**Why 2008–2010 data is fine for a methodology demo.** SynPUF predates the GLP-1 explosion, predates Jardiance and Farxiga (SGLT2s launched 2013–2014), and captures the early DPP-4 adoption era — Januvia (sitagliptin), launched 2006, is the relevant DPP-4 in scope. The same analytical workflow run against current APLD would surface the modern GLP-1 / SGLT2 displacement story; the deliverable here applies it to the analog 2008-era story (sulfonylurea over-use in CVD/CKD-comorbid patients) and explicitly notes the transfer.

## 5-line methodology

1. **Cohort.** 116,352 Medicare beneficiaries → restrict to 56,628 with a diabetes signal → restrict to 6,813 with ≥1 T2D Rx fill.
2. **Drug-class taxonomy.** Each fill's NDC mapped to a T2D class (DPP-4, sulfonylurea, biguanide, TZD, GLP-1, meglitinide, AGI, insulin) via FDA NDC Directory active-ingredient join.
3. **Comorbidity profile.** CVD and CKD derived as union of CMS chronic-condition flags and ICD-9 outpatient diagnoses (CKD: 585.x, 403.x; CVD: 410-414, 428, 430-438, 440-444).
4. **Switching analysis.** Patients with ≥1 metformin fill followed by ≥1 non-metformin T2D class fill → second-line initiator. Persistence followed forward 0–12 months from index.
5. **Discordance segment.** Patients with CVD or CKD AND any sulfonylurea exposure — the analog of the modern "should-be-on-SGLT2/GLP-1-but-isn't" pattern. **Headline finding: 33% of the cohort.**

## Headline finding

> **2,255 patients (33% of the 6,813 T2D-on-Rx cohort) have documented CVD or CKD AND are exposed to a sulfonylurea-based regimen** — 91% of all sulfonylurea users in the dataset. The discordance is volume-driven (not concentrated in a niche segment), with state-level variation from 35% (LA) to 43% (OK).

Full reasoning, supporting evidence, and recommended brand-team action in [`deliverables/client_summary.pptx`](deliverables/client_summary.pptx) and [`deliverables/insight_brief.md`](deliverables/insight_brief.md).

## How to run it

Prerequisites: Python ≥ 3.10, ~1.5 GB free disk, internet access (for NDC directory + Part D pulls).

```bash
# 1. Install deps
pip install -r requirements.txt

# 2. Drop the three SynPUF zips into data/raw/synpuf/ (download from
#    https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/synpufs ):
#
#    - DE1_0_2008_Beneficiary_Summary_File_Sample_1.zip
#    - DE1_0_2008_to_2010_Outpatient_Claims_Sample_1.zip
#    - DE1_0_2008_to_2010_Prescription_Drug_Events_Sample_1.zip
#
#    Then unzip in place:
cd data/raw/synpuf && for z in *.zip; do unzip -o "$z"; done && cd -

# 3. Build the analytical dataset (one command, end-to-end):
python src/build_ndc_crosswalk.py    # FDA NDC Directory → T2D NDC crosswalk
python src/data_pipeline.py          # SynPUF → patient-month panel + episodes + discordance cohort
python src/fetch_partd.py            # CMS Part D Prescribers → HCP specialty mix (current data)
python src/build_deck.py             # 3-slide PPTX deliverable

# 4. Open the analysis notebook:
jupyter lab notebooks/01_switching_analysis.ipynb

# 5. Launch the brand-team tool:
streamlit run app/streamlit_app.py
```

The processed dataset (`data/processed/`) is committed so the Streamlit app and deck can be regenerated without re-running the full pipeline. Raw SynPUF data is gitignored.

## Why I built it this way

**The analysis is the work. The tool is so the work doesn't have to be redone every time the question shifts.**

A pharma brand team is going to ask the same kind of question monthly — "what about CKD patients only?", "what about the Northeast?", "what does this look like for patients ≥75?". A bespoke notebook answers it once. A parametric tool answers it as fast as they can move the filter. So:

- **Analysis layer** (`src/`, `notebooks/`): the cohort logic, NDC mapping, comorbidity derivation, switching definitions — these are the load-bearing analytical decisions and they live in version-controlled code that can be reviewed and audited.
- **Deliverable layer** (`deliverables/`): the deck + brief — what the brand team actually walks into the room with.
- **Tool layer** (`app/`): a clean filter-and-chart interface on top of the same processed data the deck used. Not a chatbot. Not a Claude API wrapper. The point is to show that the analysis is parametric, not a one-off.

**On SynPUF as the data source.** CMS synthesized the per-fill NDC assignments to disrupt PHI, which means cross-sectional findings (cohort sizes, comorbidity composition, state variation, class share) hold up but per-patient sequential refill density is deflated. The 2008-era class mix observed in the data — sulfonylurea-dominant, sparse GLP-1 (Byetta only), no SGLT2 — is exactly what the literature documents for the period, which is the validation that the cohort definitions and class taxonomy are working as intended. The Streamlit app and the deck are honest about this; the methodology is the deliverable, exact persistence percentages should be read as illustrative.

## Bring your own data

The Streamlit app has two data sources, switchable in the sidebar:

1. **Default — CMS DE-SynPUF (2008–2010)** — the pre-built parquet dataset that produces the headline numbers above.
2. **Upload your own CSVs** — drop in two CSVs and the same cohort logic, switching definitions, persistence calculation, and discordance segmentation re-run in memory. All three tabs re-render. Round-trip tested: re-uploading the default data produces identical headline metrics.

**Schema (case-insensitive column names):**

| `patients.csv` | type | required | notes |
|---|---|---|---|
| `patient_id` | str | ✓ | |
| `has_diabetes` | 0/1 | ✓ | filter for inclusion in T2D analysis |
| `has_cvd` | 0/1 | ✓ | for discordance segmentation |
| `has_ckd` | 0/1 | ✓ | for discordance segmentation |
| `age` or `age_band` | int / `<65 \| 65-74 \| 75-84 \| 85+` | optional | |
| `sex` | `M \| F \| U` | optional | |
| `state` | USPS abbrev. | optional | |

| `rx_fills.csv` | type | required | notes |
|---|---|---|---|
| `patient_id` | str | ✓ | |
| `fill_date` | YYYY-MM-DD or YYYYMMDD | ✓ | |
| `days_supply` | int | ✓ | clipped to [1, 180] |
| `drug_class` | str | one-of | canonical class name |
| `ndc` or `ndc9` | str | one-of | mapped via FDA NDC Directory crosswalk |

Either `drug_class` or an NDC column is required (not both). Canonical drug classes: `DPP4`, `SULFONYLUREA`, `METFORMIN`, `TZD`, `INSULIN`, `GLP1`, `MEGLITINIDE`, `AGI`, `SGLT2`, `AMYLIN`.

Templates are downloadable from inside the app (sidebar → "Upload schema & templates"). The full upload pipeline lives in [`src/cohort_builder.py`](src/cohort_builder.py); everything else is unchanged.

## Repo layout

```
apld-switching-analysis/
├── README.md
├── requirements.txt
├── .gitignore
├── data/
│   ├── raw/                         # gitignored — SynPUF zips, FDA NDC directory, Part D API cache
│   └── processed/                   # committed — analytical dataset (~few MB)
│       ├── ndc_t2d_crosswalk.csv
│       ├── patients.parquet
│       ├── rx_fills.parquet
│       ├── patient_month_panel.parquet
│       ├── second_line_episodes.parquet
│       ├── persistence_long.parquet
│       └── discordance_cohort.parquet
├── notebooks/
│   └── 01_switching_analysis.ipynb  # executed end-to-end walkthrough
├── src/
│   ├── build_ndc_crosswalk.py       # FDA NDC Directory → T2D drug-class crosswalk
│   ├── data_pipeline.py             # SynPUF → patient-month panel + episodes
│   ├── analysis.py                  # filter primitives + headline metric functions (used by app & deck)
│   ├── cohort_builder.py            # in-memory cohort builder for the "bring your own CSV" path
│   ├── fetch_partd.py               # CMS Part D Prescribers public API pull
│   └── build_deck.py                # python-pptx → client_summary.pptx
├── app/
│   └── streamlit_app.py             # 3-tab brand-team explorer
└── deliverables/
    ├── client_summary.pptx          # 3-slide deck
    └── insight_brief.md             # 1-page written summary
```

## Stack

`pandas` / `numpy` for the analysis · `python-pptx` for the deck · `matplotlib` + `plotly` for charts · `streamlit` for the tool · `requests` for the Part D and FDA pulls. No proprietary data, no licensed datasets.

## Author

[Devante Heywood](mailto:heywoodd@seas.upenn.edu) — built as a portfolio project for the Associate Manager, Analytics role at Strategic Research Insights (SRI), Princeton, NJ.
