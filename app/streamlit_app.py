"""Streamlit tool layer for the APLD switching analysis.

Three tabs that re-slice the same underlying analytical dataset by brand-team-
relevant filters (age band, state, comorbidity profile). Designed so a brand
manager can answer follow-up questions without writing code.

Run locally:
    streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# Make `src` importable when run from the project root or app/ directly
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis import (  # noqa: E402
    CohortFilter, load_all,
    second_line_class_share, persistence_curve, discordance_summary,
    discordance_by_segment, class_share_by_comorbidity,
    insight_for_class_share, insight_for_persistence, insight_for_discordance,
)
from cohort_builder import (  # noqa: E402
    build_from_uploads, patients_template_csv, rx_template_csv,
    UploadValidationError,
)


# ----- Page config & data load ------------------------------------------------

st.set_page_config(
    page_title="APLD Switching Explorer — T2D",
    page_icon="📊",
    layout="wide",
)


@st.cache_data(show_spinner="Loading processed analytical dataset…")
def _load_default():
    return load_all()


@st.cache_data(show_spinner="Building analytical dataset from your upload…",
               hash_funcs={"_io.BytesIO": lambda b: b.getvalue()})
def _load_uploaded(patients_bytes: bytes, rx_bytes: bytes):
    import io
    pdf = pd.read_csv(io.BytesIO(patients_bytes), dtype=str)
    rdf = pd.read_csv(io.BytesIO(rx_bytes), dtype=str)
    return build_from_uploads(pdf, rdf)


# ----- Sidebar: source selector + upload -------------------------------------

st.sidebar.title("Data source")
source = st.sidebar.radio(
    "Analyze",
    ["Default — CMS DE-SynPUF (2008–2010)", "Upload your own CSVs"],
    index=0,
)

data = None
upload_error: str | None = None

if source.startswith("Default"):
    data = _load_default()
else:
    with st.sidebar.expander("Upload schema & templates", expanded=False):
        st.markdown(
            "**Two CSVs required.** Column names are case-insensitive.\n\n"
            "**`patients.csv`** — one row per patient. Required columns: "
            "`patient_id`, `has_diabetes` (0/1), `has_cvd` (0/1), "
            "`has_ckd` (0/1). Optional: `age` or `age_band`, `sex`, `state`.\n\n"
            "**`rx_fills.csv`** — one row per fill. Required: `patient_id`, "
            "`fill_date` (YYYY-MM-DD or YYYYMMDD), `days_supply`, plus "
            "either `drug_class` (canonical class name) **or** `ndc` / "
            "`ndc9` (mapped via FDA crosswalk).\n\n"
            "Canonical drug classes: `DPP4`, `SULFONYLUREA`, `METFORMIN`, "
            "`TZD`, `INSULIN`, `GLP1`, `MEGLITINIDE`, `AGI`, `SGLT2`, `AMYLIN`."
        )
        st.download_button(
            "⬇ patients.csv template",
            patients_template_csv(),
            file_name="patients_template.csv", mime="text/csv",
        )
        st.download_button(
            "⬇ rx_fills.csv template",
            rx_template_csv(),
            file_name="rx_fills_template.csv", mime="text/csv",
        )

    pat_file = st.sidebar.file_uploader("patients.csv", type=["csv"],
                                       key="upload_patients")
    rx_file = st.sidebar.file_uploader("rx_fills.csv", type=["csv"],
                                      key="upload_rx")
    if pat_file is not None and rx_file is not None:
        try:
            data = _load_uploaded(pat_file.getvalue(), rx_file.getvalue())
            st.sidebar.success(
                f"✓ Loaded {len(data['patients']):,} patients, "
                f"{len(data['rx']):,} Rx fills."
            )
        except UploadValidationError as e:
            upload_error = str(e)
        except Exception as e:
            upload_error = f"{type(e).__name__}: {e}"
    else:
        st.info(
            "👈 Upload **both** `patients.csv` and `rx_fills.csv` in the sidebar "
            "to run the analysis on your own data. Templates and the schema are "
            "in the **Upload schema & templates** expander."
        )
        st.stop()

if upload_error:
    st.error(f"Upload failed: {upload_error}")
    st.stop()

assert data is not None
patients = data["patients"]
episodes = data["episodes"]
persistence = data["persistence"]
discordance = data["discordance"]


# ----- Sidebar filter builder -------------------------------------------------

st.sidebar.title("Filters")
st.sidebar.caption(
    "Filters apply across all three tabs. Numbers update live."
)

age_options = sorted(patients["age_band"].dropna().unique().tolist())
state_options = sorted(patients["state"].dropna().unique().tolist())
sex_options = sorted(patients["sex"].dropna().unique().tolist())
profile_options = sorted(patients["comorbidity_profile"].dropna().unique().tolist())

age_pick = st.sidebar.multiselect("Age band", age_options, default=[])
state_pick = st.sidebar.multiselect("State", state_options, default=[])
sex_pick = st.sidebar.multiselect("Sex", sex_options, default=[])
profile_pick = st.sidebar.multiselect("Comorbidity profile", profile_options, default=[])

cvd_pick = st.sidebar.selectbox("CVD", ["any", "with CVD", "no CVD"], index=0)
ckd_pick = st.sidebar.selectbox("CKD", ["any", "with CKD", "no CKD"], index=0)

filt = CohortFilter(
    age_bands=tuple(age_pick),
    states=tuple(state_pick),
    sexes=tuple(sex_pick),
    comorbidity_profiles=tuple(profile_pick),
    require_cvd={"any": None, "with CVD": True, "no CVD": False}[cvd_pick],
    require_ckd={"any": None, "with CKD": True, "no CKD": False}[ckd_pick],
)


def _filtered_patients() -> pd.DataFrame:
    p = patients
    if filt.age_bands:
        p = p[p["age_band"].isin(filt.age_bands)]
    if filt.states:
        p = p[p["state"].isin(filt.states)]
    if filt.sexes:
        p = p[p["sex"].isin(filt.sexes)]
    if filt.comorbidity_profiles:
        p = p[p["comorbidity_profile"].isin(filt.comorbidity_profiles)]
    if filt.require_cvd is True:
        p = p[p["has_cvd"] == 1]
    elif filt.require_cvd is False:
        p = p[p["has_cvd"] == 0]
    if filt.require_ckd is True:
        p = p[p["has_ckd"] == 1]
    elif filt.require_ckd is False:
        p = p[p["has_ckd"] == 0]
    return p


fp = _filtered_patients()
st.sidebar.markdown("---")
st.sidebar.metric("Patients in filter", f"{len(fp):,}")
st.sidebar.metric("Diabetic patients", f"{int((fp['has_diabetes']==1).sum()):,}")
st.sidebar.metric("CVD comorbidity", f"{int((fp['has_cvd']==1).sum()):,}")
st.sidebar.metric("CKD comorbidity", f"{int((fp['has_ckd']==1).sum()):,}")


# ----- Header -----------------------------------------------------------------

st.title("APLD Switching Explorer — Type 2 Diabetes")
st.caption(
    "Source: CMS Medicare DE-SynPUF Sample 1 (2008–2010). "
    "Methodology described in [README](https://github.com/heywoodd-cmyk/apld-switching-analysis). "
    "SynPUF preserves population-level distributions but introduces noise at "
    "the individual fill–to–patient level; the analytical workflow shown here "
    "is what you would deploy on intact APLD."
)

tab_select, tab_persistence, tab_discord = st.tabs([
    "Second-Line Selection Explorer",
    "Persistence Curves",
    "Discordance Finder",
])


# ----- Tab 1: Second-line selection ------------------------------------------

with tab_select:
    st.subheader("Second-line selection: which class is chosen after metformin?")
    share = second_line_class_share(episodes, patients, filt)
    if share.empty:
        st.warning("No second-line initiators match the current filter.")
    else:
        col_chart, col_table = st.columns([2, 1])
        with col_chart:
            fig = px.bar(
                share, x="second_line_class", y="pct",
                text=share["pct"].round(1).astype(str) + "%",
                labels={"second_line_class": "Second-line class",
                        "pct": "% of initiations"},
            )
            fig.update_traces(textposition="outside")
            fig.update_layout(yaxis_range=[0, max(share["pct"]) * 1.2 + 5],
                              showlegend=False, height=420)
            st.plotly_chart(fig, use_container_width=True)
        with col_table:
            st.dataframe(share.rename(columns={"second_line_class": "Class",
                                              "n": "N", "pct": "%"}).round(1),
                        hide_index=True, use_container_width=True)

        st.info(insight_for_class_share(share))

        st.markdown("---")
        st.markdown("**Selection by age band**")
        per_age = (
            episodes.merge(patients[["patient_id", "age_band"]], on="patient_id")
            .groupby(["age_band", "second_line_class"]).size().reset_index(name="n")
        )
        per_age["pct"] = per_age.groupby("age_band")["n"].transform(
            lambda x: 100 * x / x.sum())
        fig2 = px.bar(per_age, x="age_band", y="pct", color="second_line_class",
                     barmode="stack",
                     labels={"age_band": "Age band", "pct": "% within age band",
                            "second_line_class": "Class"})
        fig2.update_layout(height=380)
        st.plotly_chart(fig2, use_container_width=True)


# ----- Tab 2: Persistence ----------------------------------------------------

with tab_persistence:
    st.subheader("Persistence on second-line therapy (months from index)")
    st.caption(
        "Methodology demo. SynPUF's NDC randomization deflates per-patient "
        "fill density, so the absolute persistence percentages here are "
        "lower than what real APLD would show. The chart shape and the "
        "function applied are exactly what would be deployed on intact data."
    )
    curve = persistence_curve(persistence, patients, filt)
    if curve.empty:
        st.warning("No persistence data for the current filter.")
    else:
        fig = px.line(
            curve, x="follow_up_month", y="pct_on_therapy",
            color="second_line_class", markers=True,
            labels={"follow_up_month": "Months from index",
                   "pct_on_therapy": "% on therapy",
                   "second_line_class": "Class"},
        )
        fig.update_layout(height=440, yaxis_range=[0, 105])
        st.plotly_chart(fig, use_container_width=True)
        st.info(insight_for_persistence(curve, month=6))

        st.markdown("**At-risk counts by month**")
        wide = curve.pivot(index="second_line_class",
                          columns="follow_up_month", values="n_at_risk")
        st.dataframe(wide, use_container_width=True)


# ----- Tab 3: Discordance ----------------------------------------------------

with tab_discord:
    st.subheader("Guideline-discordant SU exposure in high-risk patients")

    # Apply filter to the discordance cohort
    join_cols = ["patient_id", "age_band", "state", "sex", "has_cvd", "has_ckd",
                "comorbidity_profile"]
    disc_fp = discordance.merge(
        fp[["patient_id"]], on="patient_id", how="inner")
    summary = discordance_summary(disc_fp)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("T2D-on-Rx patients", f"{summary['n_t2d_rx_patients']:,}")
    c2.metric("CVD or CKD comorbidity", f"{summary['n_high_risk']:,}")
    c3.metric("SU users", f"{summary['n_su_users']:,}")
    c4.metric("Discordant (SU + comorb.)", f"{summary['n_discordant']:,}",
             delta=f"{summary['pct_discordant_of_total']:.1f}% of cohort")

    st.info(insight_for_discordance(summary))

    st.markdown("---")
    st.markdown("**Discordance rate by state** (states with ≥50 patients in filter)")
    by_state = discordance_by_segment(disc_fp, "state", min_n=50).head(15)
    if by_state.empty:
        st.warning("No states meet the minimum sample threshold.")
    else:
        fig = px.bar(
            by_state.sort_values("pct_discordant_of_seg", ascending=True),
            x="pct_discordant_of_seg", y="state", orientation="h",
            text=by_state.sort_values("pct_discordant_of_seg", ascending=True)
                ["pct_discordant_of_seg"].round(1).astype(str) + "%",
            labels={"pct_discordant_of_seg": "% of patients on SU + with CVD/CKD",
                   "state": "State"},
        )
        fig.update_layout(height=480, yaxis_title="")
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("---")
    st.markdown("**Class exposure by comorbidity profile** (% of segment with ≥1 fill)")
    cb = class_share_by_comorbidity(disc_fp)
    if cb.empty:
        st.warning("No segments meet sample threshold.")
    else:
        wide = cb.pivot(index="drug_class", columns="comorbidity_profile",
                       values="pct_exposed").round(1)
        st.dataframe(wide, use_container_width=True)
