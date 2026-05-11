"""In-memory cohort builder for the Streamlit "bring your own data" path.

The Streamlit app calls these to swap the default SynPUF-derived dataset with
a user-uploaded one. The same pure functions from `data_pipeline` are reused —
this module just wraps them with input validation, NDC mapping (if the user
provides NDCs instead of pre-classified drug_class), and the final assembly
step that mirrors what `data_pipeline.main()` writes to parquet.

Canonical input schemas:

  patients_df (one row per patient):
    patient_id           str   required
    age_band             str   "<65" | "65-74" | "75-84" | "85+"   optional
    age                  int   optional (used to derive age_band if missing)
    sex                  str   "M" | "F" | "U"   optional
    state                str   USPS abbreviation   optional
    has_diabetes         0/1   required (1 to be included in T2D analysis)
    has_cvd              0/1   required
    has_ckd              0/1   required

  rx_df (one row per fill):
    patient_id           str   required
    fill_date            str   YYYY-MM-DD or YYYYMMDD   required
    days_supply          int   required
    drug_class           str   one of the canonical T2D classes   *
    ndc9 OR ndc          str   9- or 11-digit NDC, mapped via crosswalk  *
                              (* one of drug_class or ndc/ndc9 must be present)

The output is the same dict shape that `analysis.load_all()` returns, so the
rest of the Streamlit app needs no changes.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

# Reuse pure functions from the file pipeline
import data_pipeline as dp

CANONICAL_CLASSES = (
    "DPP4", "SULFONYLUREA", "METFORMIN", "TZD", "INSULIN",
    "GLP1", "MEGLITINIDE", "AGI", "SGLT2", "AMYLIN",
)

REQUIRED_PATIENT_COLS = ("patient_id", "has_diabetes", "has_cvd", "has_ckd")
REQUIRED_RX_BASE_COLS = ("patient_id", "fill_date", "days_supply")

ROOT = Path(__file__).resolve().parents[1]
NDC_XW_PATH = ROOT / "data" / "processed" / "ndc_t2d_crosswalk.csv"


# ----- Validation -------------------------------------------------------------

class UploadValidationError(ValueError):
    """Raised with a user-friendly message when an upload is malformed."""


def _require_cols(df: pd.DataFrame, cols, label: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise UploadValidationError(
            f"{label} is missing required column(s): {', '.join(missing)}. "
            f"Found columns: {list(df.columns)}"
        )


def _coerce_age_band(age: pd.Series) -> pd.Series:
    bins = [0, 65, 75, 85, 200]
    labels = ["<65", "65-74", "75-84", "85+"]
    return pd.cut(age, bins=bins, labels=labels, right=False).astype("string")


# ----- Patient normalization --------------------------------------------------

def normalize_patients(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [c.strip().lower() for c in df.columns]
    _require_cols(df, REQUIRED_PATIENT_COLS, "patients.csv")

    df["patient_id"] = df["patient_id"].astype(str)

    # Defaults for optional columns
    if "age_band" not in df.columns:
        if "age" in df.columns:
            df["age_band"] = _coerce_age_band(pd.to_numeric(df["age"], errors="coerce"))
        else:
            df["age_band"] = "Unknown"
    if "sex" not in df.columns:
        df["sex"] = "U"
    if "state" not in df.columns:
        df["state"] = "Unknown"

    # Coerce flags to int8
    for c in ("has_diabetes", "has_cvd", "has_ckd"):
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0).astype("int8")

    # comorbidity_profile derived from cvd/ckd
    def _profile(row):
        tags = []
        if row["has_cvd"]:
            tags.append("CVD")
        if row["has_ckd"]:
            tags.append("CKD")
        return "+".join(tags) if tags else "None"
    df["comorbidity_profile"] = df.apply(_profile, axis=1)

    # The rest of the analysis tolerates these being absent / zero
    for c in ("dx_diabetes_flag", "dx_chf_flag", "dx_ihd_flag", "dx_stroke_flag",
              "dx_copd_flag", "dx_depression_flag", "dx_cancer_flag",
              "dx_ckd_flag", "ckd_op", "cvd_op", "diabetes_op",
              "esrd", "partd_months_2008", "hmo_months_2008"):
        if c not in df.columns:
            df[c] = 0

    return df


# ----- Rx normalization -------------------------------------------------------

def normalize_rx(df: pd.DataFrame, patients: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [c.strip().lower() for c in df.columns]
    _require_cols(df, REQUIRED_RX_BASE_COLS, "rx_fills.csv")

    if "drug_class" not in df.columns and not any(c in df.columns for c in ("ndc", "ndc9")):
        raise UploadValidationError(
            "rx_fills.csv must contain either a 'drug_class' column "
            "(canonical class names) OR an 'ndc' / 'ndc9' column for NDC mapping."
        )

    df["patient_id"] = df["patient_id"].astype(str)
    df["days_supply"] = pd.to_numeric(df["days_supply"], errors="coerce") \
        .fillna(30).clip(lower=1, upper=180).astype(int)

    # Robust date parsing — accept YYYYMMDD, YYYY-MM-DD, MM/DD/YYYY
    fd = df["fill_date"].astype(str).str.strip()
    parsed = pd.to_datetime(fd, errors="coerce")
    if parsed.isna().mean() > 0.5:
        # Try compact format
        parsed = pd.to_datetime(fd, format="%Y%m%d", errors="coerce")
    df["fill_date"] = parsed
    bad = df["fill_date"].isna().sum()
    if bad > 0:
        raise UploadValidationError(
            f"rx_fills.csv has {bad:,} rows with unparseable fill_date values."
        )
    df["end_date"] = df["fill_date"] + pd.to_timedelta(df["days_supply"] - 1, unit="D")
    df["fill_year_month"] = df["fill_date"].dt.to_period("M").astype(str)

    # NDC mapping if drug_class not provided
    if "drug_class" not in df.columns:
        if not NDC_XW_PATH.exists():
            raise UploadValidationError(
                "Internal: NDC crosswalk not found. Run "
                "`python src/build_ndc_crosswalk.py` first."
            )
        xw = pd.read_csv(NDC_XW_PATH, dtype={"ndc9": str})
        if "ndc9" not in df.columns:
            df["ndc9"] = df["ndc"].astype(str).str.zfill(11).str[:9]
        df = df.merge(xw[["ndc9", "drug_class", "ingredient", "brand"]],
                      on="ndc9", how="inner")
    else:
        df["drug_class"] = df["drug_class"].astype(str).str.upper()
        bad_classes = sorted(set(df["drug_class"]) - set(CANONICAL_CLASSES))
        if bad_classes:
            raise UploadValidationError(
                f"rx_fills.csv has unknown drug_class values: {bad_classes[:5]}. "
                f"Allowed: {list(CANONICAL_CLASSES)}"
            )
        for c in ("ingredient", "brand", "ndc9"):
            if c not in df.columns:
                df[c] = ""

    # Restrict to diabetic cohort
    diabetic_ids = set(patients.loc[patients["has_diabetes"] == 1, "patient_id"])
    df = df[df["patient_id"].isin(diabetic_ids)].copy()

    if "rx_cost" not in df.columns:
        df["rx_cost"] = 0.0
    if "patient_pay" not in df.columns:
        df["patient_pay"] = 0.0

    keep = ["patient_id", "fill_date", "end_date", "days_supply",
            "drug_class", "ingredient", "brand", "ndc9",
            "rx_cost", "patient_pay", "fill_year_month"]
    return df[keep].sort_values(["patient_id", "fill_date"]).reset_index(drop=True)


# ----- End-to-end build ------------------------------------------------------

def build_from_uploads(patients_df: pd.DataFrame, rx_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    patients = normalize_patients(patients_df)
    rx = normalize_rx(rx_df, patients)
    panel = dp.build_patient_month_panel(rx)
    episodes = dp.find_second_line_episodes(rx, panel)
    persistence = dp.build_persistence_long(episodes, rx, max_months=12)
    discordance = dp.find_discordance_cohort(rx, patients)
    return {
        "patients": patients,
        "rx": rx,
        "panel": panel,
        "episodes": episodes,
        "persistence": persistence,
        "discordance": discordance,
    }


# ----- Template generators --------------------------------------------------

def patients_template_csv() -> str:
    rows = [
        {"patient_id": "PT_0001", "age_band": "65-74", "age": 70, "sex": "F",
         "state": "OH", "has_diabetes": 1, "has_cvd": 1, "has_ckd": 0},
        {"patient_id": "PT_0002", "age_band": "75-84", "age": 78, "sex": "M",
         "state": "TX", "has_diabetes": 1, "has_cvd": 0, "has_ckd": 1},
        {"patient_id": "PT_0003", "age_band": "<65", "age": 58, "sex": "F",
         "state": "CA", "has_diabetes": 1, "has_cvd": 0, "has_ckd": 0},
    ]
    return pd.DataFrame(rows).to_csv(index=False)


def rx_template_csv() -> str:
    rows = [
        {"patient_id": "PT_0001", "fill_date": "2009-03-15",
         "days_supply": 30, "drug_class": "METFORMIN"},
        {"patient_id": "PT_0001", "fill_date": "2009-06-12",
         "days_supply": 30, "drug_class": "SULFONYLUREA"},
        {"patient_id": "PT_0002", "fill_date": "2009-04-02",
         "days_supply": 90, "drug_class": "DPP4"},
        {"patient_id": "PT_0003", "fill_date": "2010-01-05",
         "days_supply": 30, "drug_class": "METFORMIN"},
    ]
    return pd.DataFrame(rows).to_csv(index=False)
