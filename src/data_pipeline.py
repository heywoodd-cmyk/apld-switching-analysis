"""End-to-end data pipeline for the APLD switching analysis.

Inputs (data/raw/synpuf/):
  - DE1_0_2008_Beneficiary_Summary_File_Sample_1.csv
  - DE1_0_2008_to_2010_Outpatient_Claims_Sample_1.csv
  - DE1_0_2008_to_2010_Prescription_Drug_Events_Sample_1.csv

Inputs (data/processed/):
  - ndc_t2d_crosswalk.csv  (build via src/build_ndc_crosswalk.py)

Outputs (data/processed/):
  - patients.parquet               beneficiary roster + comorbidity flags
  - rx_fills.parquet               cleaned T2D Rx fills with drug_class
  - patient_month_panel.parquet    long-form patient-month-class indicator panel
  - second_line_episodes.parquet   index events: metformin -> second-line initiations
  - persistence_long.parquet       month-by-month on-therapy flag for each second-line episode

Run:
  python src/data_pipeline.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "synpuf"
PROC = ROOT / "data" / "processed"

BENE_PATH = RAW / "DE1_0_2008_Beneficiary_Summary_File_Sample_1.csv"
OP_PATH = RAW / "DE1_0_2008_to_2010_Outpatient_Claims_Sample_1.csv"
PDE_PATH = RAW / "DE1_0_2008_to_2010_Prescription_Drug_Events_Sample_1.csv"
XW_PATH = PROC / "ndc_t2d_crosswalk.csv"

# CMS SP_STATE_CODE -> USPS abbreviation. Full crosswalk per CMS DE-SynPUF codebook.
SP_STATE_TO_USPS = {
    "01": "AL", "02": "AK", "03": "AZ", "04": "AR", "05": "CA", "06": "CO",
    "07": "CT", "08": "DE", "09": "DC", "10": "FL", "11": "GA", "12": "HI",
    "13": "ID", "14": "IL", "15": "IN", "16": "IA", "17": "KS", "18": "KY",
    "19": "LA", "20": "ME", "21": "MD", "22": "MA", "23": "MI", "24": "MN",
    "25": "MS", "26": "MO", "27": "MT", "28": "NE", "29": "NV", "30": "NH",
    "31": "NJ", "32": "NM", "33": "NY", "34": "NC", "35": "ND", "36": "OH",
    "37": "OK", "38": "OR", "39": "PA", "41": "RI", "42": "SC", "43": "SD",
    "44": "TN", "45": "TX", "46": "UT", "47": "VT", "49": "VA", "50": "WA",
    "51": "WV", "52": "WI", "53": "WY",
}


def _yn(series: pd.Series) -> pd.Series:
    """SynPUF chronic flags: 1 = Yes, 2 = No."""
    return (series.astype(str) == "1").astype("int8")


def _age_band(age: pd.Series) -> pd.Series:
    bins = [0, 65, 75, 85, 200]
    labels = ["<65", "65-74", "75-84", "85+"]
    return pd.cut(age, bins=bins, labels=labels, right=False).astype("string")


def load_patients() -> pd.DataFrame:
    print("[pipeline] loading beneficiary summary")
    bene = pd.read_csv(
        BENE_PATH,
        dtype={"DESYNPUF_ID": str, "SP_STATE_CODE": str, "BENE_COUNTY_CD": str,
               "BENE_BIRTH_DT": str, "BENE_DEATH_DT": str},
        low_memory=False,
    )
    bene["birth_dt"] = pd.to_datetime(bene["BENE_BIRTH_DT"], format="%Y%m%d", errors="coerce")
    bene["death_dt"] = pd.to_datetime(bene["BENE_DEATH_DT"], format="%Y%m%d", errors="coerce")
    # Age as of 2009-07-01 (midpoint of study window)
    ref = pd.Timestamp("2009-07-01")
    bene["age"] = ((ref - bene["birth_dt"]).dt.days // 365).astype("Int64")
    bene["age_band"] = _age_band(bene["age"])
    bene["state"] = bene["SP_STATE_CODE"].map(SP_STATE_TO_USPS).fillna("Other")
    bene["sex"] = bene["BENE_SEX_IDENT_CD"].map({1: "M", 2: "F", "1": "M", "2": "F"}).fillna("U")

    # SynPUF chronic flags: 1 = Yes
    bene["dx_diabetes_flag"] = _yn(bene["SP_DIABETES"])
    bene["dx_chf_flag"] = _yn(bene["SP_CHF"])
    bene["dx_ckd_flag"] = _yn(bene["SP_CHRNKIDN"])
    bene["dx_ihd_flag"] = _yn(bene["SP_ISCHMCHT"])
    bene["dx_stroke_flag"] = _yn(bene["SP_STRKETIA"])
    bene["dx_copd_flag"] = _yn(bene["SP_COPD"])
    bene["dx_depression_flag"] = _yn(bene["SP_DEPRESSN"])
    bene["dx_cancer_flag"] = _yn(bene["SP_CNCR"])

    bene["esrd"] = (bene["BENE_ESRD_IND"].astype(str).str.upper() == "Y").astype("int8")
    bene["partd_months_2008"] = bene["PLAN_CVRG_MOS_NUM"].astype("Int64")
    bene["hmo_months_2008"] = bene["BENE_HMO_CVRAGE_TOT_MONS"].astype("Int64")

    out = bene[[
        "DESYNPUF_ID", "birth_dt", "death_dt", "age", "age_band", "sex",
        "state", "esrd",
        "dx_diabetes_flag", "dx_chf_flag", "dx_ckd_flag", "dx_ihd_flag",
        "dx_stroke_flag", "dx_copd_flag", "dx_depression_flag", "dx_cancer_flag",
        "partd_months_2008", "hmo_months_2008",
    ]].rename(columns={"DESYNPUF_ID": "patient_id"})
    print(f"  patients: {len(out):,}  diabetes flag: {out['dx_diabetes_flag'].sum():,}")
    return out


# ICD-9 prefix sets for comorbidities derived from outpatient claims.
ICD9_CKD = ("585", "403", "404", "5859", "5864")  # chronic renal failure family
ICD9_CVD = (
    # ischemic heart disease (410-414)
    "410", "411", "412", "413", "414",
    # cerebrovascular (430-438)
    "430", "431", "432", "433", "434", "435", "436", "437", "438",
    # heart failure (428)
    "428",
    # peripheral vascular (440-444)
    "440", "441", "442", "443", "444",
)
ICD9_DIABETES = ("250",)


def _icd_match(series: pd.Series, prefixes: tuple[str, ...]) -> pd.Series:
    s = series.fillna("").astype(str)
    out = pd.Series(False, index=s.index)
    for p in prefixes:
        out = out | s.str.startswith(p)
    return out


def enrich_patients_from_outpatient(patients: pd.DataFrame) -> pd.DataFrame:
    """Pull additional comorbidity signal from ICD-9 codes in outpatient claims."""
    print("[pipeline] scanning outpatient ICD-9 codes")
    dx_cols = [f"ICD9_DGNS_CD_{i}" for i in range(1, 11)] + ["ADMTNG_ICD9_DGNS_CD"]
    use_cols = ["DESYNPUF_ID"] + dx_cols
    op = pd.read_csv(OP_PATH, dtype=str, usecols=use_cols, low_memory=False)
    print(f"  outpatient claims: {len(op):,}")

    # Stack all dx codes long
    long = op.melt(id_vars="DESYNPUF_ID", value_vars=dx_cols, value_name="icd9").dropna()
    long = long[long["icd9"].str.len() > 0]
    long["ckd_op"] = _icd_match(long["icd9"], ICD9_CKD)
    long["cvd_op"] = _icd_match(long["icd9"], ICD9_CVD)
    long["diabetes_op"] = _icd_match(long["icd9"], ICD9_DIABETES)

    agg = long.groupby("DESYNPUF_ID").agg(
        ckd_op=("ckd_op", "any"),
        cvd_op=("cvd_op", "any"),
        diabetes_op=("diabetes_op", "any"),
    ).reset_index().rename(columns={"DESYNPUF_ID": "patient_id"})
    for c in ["ckd_op", "cvd_op", "diabetes_op"]:
        agg[c] = agg[c].astype("int8")

    out = patients.merge(agg, on="patient_id", how="left")
    for c in ["ckd_op", "cvd_op", "diabetes_op"]:
        out[c] = out[c].fillna(0).astype("int8")

    # Combined "any-source" flags: chronic-condition flag OR an ICD-9 hit
    out["has_ckd"] = ((out["dx_ckd_flag"] == 1) | (out["ckd_op"] == 1)).astype("int8")
    out["has_cvd"] = (
        (out["dx_chf_flag"] == 1) | (out["dx_ihd_flag"] == 1) |
        (out["dx_stroke_flag"] == 1) | (out["cvd_op"] == 1)
    ).astype("int8")
    out["has_diabetes"] = (
        (out["dx_diabetes_flag"] == 1) | (out["diabetes_op"] == 1)
    ).astype("int8")

    # Comorbidity profile string for segmentation
    def _profile(row: pd.Series) -> str:
        tags = []
        if row["has_cvd"]:
            tags.append("CVD")
        if row["has_ckd"]:
            tags.append("CKD")
        return "+".join(tags) if tags else "None"

    out["comorbidity_profile"] = out.apply(_profile, axis=1)

    print(f"  has_diabetes: {out['has_diabetes'].sum():,}  "
          f"has_ckd: {out['has_ckd'].sum():,}  "
          f"has_cvd: {out['has_cvd'].sum():,}")
    return out


def load_rx_fills(patients_diabetic_ids: set[str]) -> pd.DataFrame:
    print("[pipeline] loading PDE and joining T2D crosswalk")
    xw = pd.read_csv(XW_PATH, dtype={"ndc9": str})

    pde = pd.read_csv(
        PDE_PATH,
        dtype={"DESYNPUF_ID": str, "PROD_SRVC_ID": str, "SRVC_DT": str,
               "DAYS_SUPLY_NUM": "float", "QTY_DSPNSD_NUM": "float",
               "TOT_RX_CST_AMT": "float", "PTNT_PAY_AMT": "float"},
        low_memory=False,
    )
    print(f"  raw PDE rows: {len(pde):,}")

    pde["ndc9"] = pde["PROD_SRVC_ID"].str[:9]
    rx = pde.merge(xw[["ndc9", "drug_class", "ingredient", "brand"]], on="ndc9", how="inner")
    rx = rx.rename(columns={"DESYNPUF_ID": "patient_id"})
    rx["fill_date"] = pd.to_datetime(rx["SRVC_DT"], format="%Y%m%d", errors="coerce")
    rx["days_supply"] = rx["DAYS_SUPLY_NUM"].fillna(30).clip(lower=1, upper=180).astype(int)
    rx["end_date"] = rx["fill_date"] + pd.to_timedelta(rx["days_supply"] - 1, unit="D")
    rx["rx_cost"] = rx["TOT_RX_CST_AMT"].fillna(0)
    rx["patient_pay"] = rx["PTNT_PAY_AMT"].fillna(0)
    rx["fill_year_month"] = rx["fill_date"].dt.to_period("M").astype(str)

    print(f"  T2D Rx fills: {len(rx):,}  unique patients: {rx['patient_id'].nunique():,}")
    print("  Class breakdown:")
    print(rx["drug_class"].value_counts().to_string())

    # Restrict to patients flagged diabetic (chronic flag or ICD-9) — clinically valid cohort
    rx_diab = rx[rx["patient_id"].isin(patients_diabetic_ids)].copy()
    print(f"  T2D Rx fills among diabetic patients: {len(rx_diab):,}  "
          f"unique patients: {rx_diab['patient_id'].nunique():,}")

    keep_cols = [
        "patient_id", "fill_date", "end_date", "days_supply",
        "drug_class", "ingredient", "brand", "ndc9",
        "rx_cost", "patient_pay", "fill_year_month",
    ]
    return rx_diab[keep_cols].sort_values(["patient_id", "fill_date"]).reset_index(drop=True)


# ----- Patient-month panel ----------------------------------------------------

STUDY_START = pd.Timestamp("2008-01-01")
STUDY_END = pd.Timestamp("2010-12-31")


def build_patient_month_panel(rx: pd.DataFrame) -> pd.DataFrame:
    """For each patient × month × drug_class observed in their Rx history, mark
    whether they had any days_supply covering that month. Long format keeps the
    file small and is what the persistence/switching logic expects."""
    print("[pipeline] building patient-month panel")
    months = pd.period_range(STUDY_START, STUDY_END, freq="M")
    print(f"  {len(months)} study months × {rx['drug_class'].nunique()} drug classes")

    rows: list[dict] = []
    # Iterate each fill, attribute it to every month it covers
    rx_view = rx[["patient_id", "drug_class", "fill_date", "end_date", "days_supply"]].copy()
    rx_view["start_period"] = rx_view["fill_date"].dt.to_period("M")
    rx_view["end_period"] = rx_view["end_date"].dt.to_period("M")

    # Explode by month covered
    expanded = []
    for sp, ep, pid, cls, ds in zip(
        rx_view["start_period"], rx_view["end_period"],
        rx_view["patient_id"], rx_view["drug_class"], rx_view["days_supply"],
    ):
        if pd.isna(sp) or pd.isna(ep):
            continue
        for m in pd.period_range(sp, ep, freq="M"):
            expanded.append((pid, str(m), cls, int(ds)))
    panel = pd.DataFrame(expanded, columns=["patient_id", "year_month", "drug_class", "days_supply"])
    if panel.empty:
        return panel
    # Dedup: any coverage in month -> on-therapy
    panel = panel.drop_duplicates(subset=["patient_id", "year_month", "drug_class"]).reset_index(drop=True)
    panel["on_therapy"] = 1
    print(f"  panel rows (long, deduped): {len(panel):,}")
    return panel


# ----- Second-line initiation episodes ----------------------------------------

def find_second_line_episodes(rx: pd.DataFrame, panel: pd.DataFrame) -> pd.DataFrame:
    """Identify metformin -> second-line initiation episodes.

    Methodology note for SynPUF: CMS synthesized NDC assignments at the fill
    level, which disrupts the dense sequential refill pattern that real APLD
    would show. We therefore use a permissive event definition that still
    captures the analytical signal of interest:

      A patient qualifies as a "second-line initiator" if they have:
        1. ≥1 metformin fill, AND
        2. ≥1 fill of a non-metformin T2D class with fill_date > first metformin
           fill_date (i.e., the second-line class came after metformin in time).

      The "second_line_class" is the FIRST non-metformin T2D class to appear
      after the patient's first metformin fill. The "index_date" is that
      first-of-second-line fill date. We additionally compute
      `metformin_days_prior` (cumulative covered days of metformin before
      index) so analysts can filter to a tighter cohort downstream.

    On real (intact) APLD this same function would return tens of thousands
    of episodes and the metformin_days_prior filter would be tightened to
    ≥90d for guideline-aligned cohort definition.
    """
    print("[pipeline] identifying second-line initiation episodes")
    second_line_classes = ("DPP4", "SULFONYLUREA", "TZD", "GLP1", "INSULIN",
                          "MEGLITINIDE", "AGI")

    metformin = rx[rx["drug_class"] == "METFORMIN"].sort_values(["patient_id", "fill_date"])
    others = rx[rx["drug_class"].isin(second_line_classes)].sort_values(
        ["patient_id", "fill_date"])

    first_metformin = metformin.groupby("patient_id")["fill_date"].min().rename("first_met_date")

    # All non-metformin fills, joined to first metformin date
    o = others.merge(first_metformin, on="patient_id", how="inner")
    o = o[o["fill_date"] >= o["first_met_date"]]
    if o.empty:
        return pd.DataFrame(columns=[
            "patient_id", "index_date", "second_line_class",
            "first_met_date", "metformin_days_prior",
        ])

    # First post-metformin non-metformin fill per patient
    idx = o.groupby("patient_id")["fill_date"].idxmin()
    first_second = o.loc[idx, ["patient_id", "drug_class", "fill_date", "first_met_date"]]
    first_second = first_second.rename(columns={"drug_class": "second_line_class",
                                               "fill_date": "index_date"})

    # Compute metformin days of coverage prior to index_date (for downstream filtering)
    met_lookup = metformin.groupby("patient_id")
    met_days = []
    for pid, start in zip(first_second["patient_id"], first_second["index_date"]):
        try:
            mfills = met_lookup.get_group(pid)
        except KeyError:
            met_days.append(0)
            continue
        prior = mfills[mfills["fill_date"] <= start]
        if prior.empty:
            met_days.append(0)
            continue
        window_start = start - pd.Timedelta(days=365)
        covered = 0
        for fd, ed, ds in zip(prior["fill_date"], prior["end_date"], prior["days_supply"]):
            seg_start = max(fd, window_start)
            seg_end = min(ed, start)
            if seg_end >= seg_start:
                covered += (seg_end - seg_start).days + 1
        met_days.append(covered)
    first_second["metformin_days_prior"] = met_days

    out = first_second[["patient_id", "index_date", "second_line_class",
                       "first_met_date", "metformin_days_prior"]]
    print(f"  second-line initiator patients (any post-metformin event): {len(out):,}")
    print("  Second-line class chosen (first post-metformin):")
    print(out["second_line_class"].value_counts().to_string())
    return out.sort_values("index_date").reset_index(drop=True)


def find_discordance_cohort(rx: pd.DataFrame, patients: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional cohort: among diabetic patients with comorbidity burden,
    who has been exposed to a sulfonylurea-based regimen at any point in the
    study window?

    The 'guideline-discordant' segment is patients with CVD or CKD on SU. Even
    in 2008, AACE/ADA guidance preferred metformin combinations and questioned
    SU cardiovascular safety; CKD additionally raises hypoglycemia risk on SU.
    On contemporary data the same logic surfaces patients on SU/insulin who
    'should' be on SGLT2/GLP-1 — same workflow, different drug menu.

    Output: one row per diabetic-with-T2D-Rx patient with exposure flags.
    """
    print("[pipeline] building discordance cohort")
    cls_per_patient = (
        rx.assign(v=1)
          .pivot_table(index="patient_id", columns="drug_class",
                       values="v", aggfunc="max", fill_value=0)
          .reset_index()
    )
    for cls in ["METFORMIN", "SULFONYLUREA", "DPP4", "TZD", "GLP1",
                "INSULIN", "MEGLITINIDE", "AGI"]:
        if cls not in cls_per_patient.columns:
            cls_per_patient[cls] = 0
    cls_per_patient.columns.name = None

    cohort = patients[patients["has_diabetes"] == 1].merge(
        cls_per_patient, on="patient_id", how="inner")
    cohort["any_t2d_rx"] = (cohort[[
        "METFORMIN", "SULFONYLUREA", "DPP4", "TZD", "GLP1",
        "INSULIN", "MEGLITINIDE", "AGI",
    ]].sum(axis=1) > 0).astype("int8")
    cohort = cohort[cohort["any_t2d_rx"] == 1].copy()

    cohort["su_exposed"] = cohort["SULFONYLUREA"].astype("int8")
    cohort["dpp4_exposed"] = cohort["DPP4"].astype("int8")
    cohort["metformin_exposed"] = cohort["METFORMIN"].astype("int8")

    # Guideline-discordant SU exposure: SU + (CVD or CKD)
    cohort["high_risk"] = ((cohort["has_cvd"] == 1) | (cohort["has_ckd"] == 1)).astype("int8")
    cohort["su_discordant"] = ((cohort["su_exposed"] == 1) & (cohort["high_risk"] == 1)).astype("int8")

    # Stratification flag: SU-only vs SU + safer agent
    cohort["su_with_safer_alt"] = (
        (cohort["su_exposed"] == 1)
        & ((cohort["DPP4"] == 1) | (cohort["GLP1"] == 1))
    ).astype("int8")

    print(f"  diabetic patients with any T2D Rx: {len(cohort):,}")
    print(f"  high-risk (CVD or CKD): {(cohort['high_risk']==1).sum():,}")
    print(f"  guideline-discordant (SU + high-risk): {(cohort['su_discordant']==1).sum():,}")
    return cohort


def build_persistence_long(
    episodes: pd.DataFrame, rx: pd.DataFrame, max_months: int = 12,
) -> pd.DataFrame:
    """For each (patient, episode), produce a row per follow-up month 0..max_months
    with on_therapy=1 if the patient had any fill of the second-line class
    covering that month."""
    print("[pipeline] computing persistence follow-up")
    rx_indexed = rx.set_index(["patient_id", "drug_class"]).sort_index()

    rows: list[dict] = []
    for _, ep in episodes.iterrows():
        pid = ep["patient_id"]
        cls = ep["second_line_class"]
        idx_date = ep["index_date"]
        try:
            fills = rx_indexed.loc[(pid, cls)]
            if isinstance(fills, pd.Series):
                fills = fills.to_frame().T
        except KeyError:
            continue
        for m in range(0, max_months + 1):
            month_start = idx_date + pd.DateOffset(months=m)
            month_end = idx_date + pd.DateOffset(months=m + 1) - pd.Timedelta(days=1)
            on = ((fills["fill_date"] <= month_end) & (fills["end_date"] >= month_start)).any()
            rows.append({
                "patient_id": pid,
                "second_line_class": cls,
                "index_date": idx_date,
                "follow_up_month": m,
                "on_therapy": int(bool(on)),
            })
    out = pd.DataFrame(rows)
    print(f"  persistence rows: {len(out):,}")
    return out


def main() -> int:
    PROC.mkdir(parents=True, exist_ok=True)

    patients = load_patients()
    patients = enrich_patients_from_outpatient(patients)
    patients.to_parquet(PROC / "patients.parquet", index=False)
    print(f"  wrote {PROC/'patients.parquet'}")

    diabetic_ids = set(patients.loc[patients["has_diabetes"] == 1, "patient_id"])
    rx = load_rx_fills(diabetic_ids)
    rx.to_parquet(PROC / "rx_fills.parquet", index=False)
    print(f"  wrote {PROC/'rx_fills.parquet'}")

    panel = build_patient_month_panel(rx)
    panel.to_parquet(PROC / "patient_month_panel.parquet", index=False)
    print(f"  wrote {PROC/'patient_month_panel.parquet'}")

    episodes = find_second_line_episodes(rx, panel)
    episodes.to_parquet(PROC / "second_line_episodes.parquet", index=False)
    print(f"  wrote {PROC/'second_line_episodes.parquet'}")

    persistence = build_persistence_long(episodes, rx, max_months=12)
    persistence.to_parquet(PROC / "persistence_long.parquet", index=False)
    print(f"  wrote {PROC/'persistence_long.parquet'}")

    discordance = find_discordance_cohort(rx, patients)
    discordance.to_parquet(PROC / "discordance_cohort.parquet", index=False)
    print(f"  wrote {PROC/'discordance_cohort.parquet'}")

    print("\n[pipeline] done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
