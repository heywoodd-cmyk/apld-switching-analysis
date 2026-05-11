"""Analytical functions used by the notebook, the Streamlit app, and the deck.

Every function takes already-loaded pandas DataFrames so it can be re-sliced
parametrically (filter set passed in by the Streamlit UI). No I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

import numpy as np
import pandas as pd


# ----- Loaders (single source of truth) ---------------------------------------

from pathlib import Path

PROC = Path(__file__).resolve().parents[1] / "data" / "processed"


def load_all() -> dict[str, pd.DataFrame]:
    return {
        "patients": pd.read_parquet(PROC / "patients.parquet"),
        "rx": pd.read_parquet(PROC / "rx_fills.parquet"),
        "panel": pd.read_parquet(PROC / "patient_month_panel.parquet"),
        "episodes": pd.read_parquet(PROC / "second_line_episodes.parquet"),
        "persistence": pd.read_parquet(PROC / "persistence_long.parquet"),
        "discordance": pd.read_parquet(PROC / "discordance_cohort.parquet"),
    }


# ----- Filter primitives ------------------------------------------------------

@dataclass
class CohortFilter:
    age_bands: tuple[str, ...] = ()
    states: tuple[str, ...] = ()
    sexes: tuple[str, ...] = ()
    require_cvd: bool | None = None
    require_ckd: bool | None = None
    comorbidity_profiles: tuple[str, ...] = ()


def apply_filter(df: pd.DataFrame, f: CohortFilter, patients: pd.DataFrame | None = None
                 ) -> pd.DataFrame:
    """If df has comorbidity / demographic columns directly, filter on them.
    Otherwise (e.g. for episodes/persistence keyed only by patient_id), join to
    the patients roster first."""
    out = df
    needs = ("age_band", "state", "sex", "has_cvd", "has_ckd", "comorbidity_profile")
    if not all(c in out.columns for c in needs):
        if patients is None:
            raise ValueError("must pass patients= when filtering an unjoined frame")
        join_cols = ["patient_id", "age_band", "state", "sex", "has_cvd",
                    "has_ckd", "comorbidity_profile"]
        out = out.merge(patients[join_cols], on="patient_id", how="inner")

    if f.age_bands:
        out = out[out["age_band"].isin(f.age_bands)]
    if f.states:
        out = out[out["state"].isin(f.states)]
    if f.sexes:
        out = out[out["sex"].isin(f.sexes)]
    if f.require_cvd is True:
        out = out[out["has_cvd"] == 1]
    elif f.require_cvd is False:
        out = out[out["has_cvd"] == 0]
    if f.require_ckd is True:
        out = out[out["has_ckd"] == 1]
    elif f.require_ckd is False:
        out = out[out["has_ckd"] == 0]
    if f.comorbidity_profiles:
        out = out[out["comorbidity_profile"].isin(f.comorbidity_profiles)]
    return out


# ----- Headline metrics -------------------------------------------------------

def discordance_summary(discordance: pd.DataFrame) -> dict:
    """Top-line discordance metrics for the headline slide."""
    total = len(discordance)
    high_risk = int((discordance["high_risk"] == 1).sum())
    discordant = int((discordance["su_discordant"] == 1).sum())
    su_users = int((discordance["su_exposed"] == 1).sum())
    dpp4_users = int((discordance["dpp4_exposed"] == 1).sum())

    pct_discordant_of_total = 100 * discordant / max(total, 1)
    pct_discordant_of_highrisk = 100 * discordant / max(high_risk, 1)
    pct_su_with_comorb = 100 * discordant / max(su_users, 1)

    return {
        "n_t2d_rx_patients": total,
        "n_high_risk": high_risk,
        "n_su_users": su_users,
        "n_dpp4_users": dpp4_users,
        "n_discordant": discordant,
        "pct_discordant_of_total": pct_discordant_of_total,
        "pct_discordant_of_highrisk": pct_discordant_of_highrisk,
        "pct_su_with_comorbidity": pct_su_with_comorb,
    }


def second_line_class_share(
    episodes: pd.DataFrame, patients: pd.DataFrame, f: CohortFilter,
) -> pd.DataFrame:
    """% of second-line initiations that go to each class, within the filter."""
    sub = apply_filter(episodes, f, patients)
    if sub.empty:
        return pd.DataFrame(columns=["second_line_class", "n", "pct"])
    counts = sub["second_line_class"].value_counts().reset_index()
    counts.columns = ["second_line_class", "n"]
    counts["pct"] = 100 * counts["n"] / counts["n"].sum()
    return counts.sort_values("n", ascending=False).reset_index(drop=True)


def class_share_by_segment(
    episodes: pd.DataFrame, patients: pd.DataFrame, segment_col: str,
    min_n: int = 5,
) -> pd.DataFrame:
    """Cross-tab: rows = segment levels (e.g. age_band), cols = % share by class."""
    joined = episodes.merge(
        patients[["patient_id", segment_col]], on="patient_id", how="inner")
    g = joined.groupby([segment_col, "second_line_class"]).size().reset_index(name="n")
    totals = g.groupby(segment_col)["n"].sum().rename("seg_total").reset_index()
    g = g.merge(totals, on=segment_col)
    g["pct"] = 100 * g["n"] / g["seg_total"]
    g = g[g["seg_total"] >= min_n]
    return g


def persistence_curve(
    persistence: pd.DataFrame, patients: pd.DataFrame, f: CohortFilter,
) -> pd.DataFrame:
    """% of each second-line class cohort still on therapy at follow-up month m."""
    sub = apply_filter(persistence, f, patients)
    if sub.empty:
        return pd.DataFrame(columns=["second_line_class", "follow_up_month", "pct_on_therapy", "n_at_risk"])
    grp = (
        sub.groupby(["second_line_class", "follow_up_month"])
        .agg(n_on=("on_therapy", "sum"), n=("on_therapy", "count"))
        .reset_index()
    )
    grp["pct_on_therapy"] = 100 * grp["n_on"] / grp["n"]
    grp = grp.rename(columns={"n": "n_at_risk"})
    return grp


def discordance_by_segment(
    discordance: pd.DataFrame, segment_col: str, min_n: int = 30,
) -> pd.DataFrame:
    """% of patients in each segment who are guideline-discordant (SU + CVD/CKD)."""
    g = (
        discordance.groupby(segment_col)
        .agg(n=("patient_id", "count"),
             n_high_risk=("high_risk", "sum"),
             n_discordant=("su_discordant", "sum"))
        .reset_index()
    )
    g = g[g["n"] >= min_n]
    g["pct_high_risk_of_seg"] = 100 * g["n_high_risk"] / g["n"]
    g["pct_discordant_of_seg"] = 100 * g["n_discordant"] / g["n"]
    g["pct_discordant_of_high_risk"] = 100 * g["n_discordant"] / g["n_high_risk"].replace(0, np.nan)
    return g.sort_values("pct_discordant_of_seg", ascending=False).reset_index(drop=True)


def state_discordance_table(discordance: pd.DataFrame) -> pd.DataFrame:
    """State-level table for the geographic variation slide."""
    return discordance_by_segment(discordance, "state", min_n=50)


def class_share_by_comorbidity(
    discordance: pd.DataFrame,
) -> pd.DataFrame:
    """Among diabetic-on-Rx patients, what's the within-cohort exposure rate to
    each class, stratified by comorbidity profile? Numerator: patients exposed
    to that class; denominator: patients in that comorbidity strata."""
    classes = ["METFORMIN", "SULFONYLUREA", "DPP4", "TZD", "INSULIN",
              "GLP1", "MEGLITINIDE", "AGI"]
    rows = []
    for prof, sub in discordance.groupby("comorbidity_profile"):
        if len(sub) < 30:
            continue
        for cls in classes:
            if cls not in sub.columns:
                continue
            n_exp = int(sub[cls].sum())
            rows.append({
                "comorbidity_profile": prof,
                "drug_class": cls,
                "n_in_segment": len(sub),
                "n_exposed": n_exp,
                "pct_exposed": 100 * n_exp / len(sub),
            })
    return pd.DataFrame(rows)


# ----- Auto-insight generators (used by Streamlit) ---------------------------

def insight_for_class_share(share: pd.DataFrame) -> str:
    if share.empty:
        return "No second-line initiators match the current filter."
    top = share.iloc[0]
    return (
        f"{top['pct']:.0f}% of second-line initiations in this segment "
        f"go to {top['second_line_class']} ({int(top['n'])} of "
        f"{int(share['n'].sum())} patients)."
    )


def insight_for_persistence(curve: pd.DataFrame, month: int = 6) -> str:
    if curve.empty:
        return "No persistence data for the current filter."
    snap = curve[curve["follow_up_month"] == month]
    if snap.empty:
        return f"No follow-up data at month {month}."
    snap = snap.sort_values("pct_on_therapy", ascending=False)
    best = snap.iloc[0]
    worst = snap.iloc[-1]
    if best["second_line_class"] == worst["second_line_class"]:
        return (
            f"At month {month}, {best['pct_on_therapy']:.0f}% of "
            f"{best['second_line_class']} initiators remain on therapy "
            f"(n={int(best['n_at_risk'])})."
        )
    return (
        f"At month {month}, {best['second_line_class']} leads persistence "
        f"({best['pct_on_therapy']:.0f}%, n={int(best['n_at_risk'])}) and "
        f"{worst['second_line_class']} trails ({worst['pct_on_therapy']:.0f}%, "
        f"n={int(worst['n_at_risk'])})."
    )


def insight_for_discordance(summary: dict) -> str:
    return (
        f"{summary['n_discordant']:,} patients ("
        f"{summary['pct_discordant_of_total']:.0f}% of the T2D-on-Rx cohort) "
        f"have documented CVD or CKD and are still exposed to a sulfonylurea-"
        f"based regimen — {summary['pct_su_with_comorbidity']:.0f}% of all "
        f"sulfonylurea users in this dataset."
    )
