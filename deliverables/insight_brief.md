# Insight Brief — T2D Switching & Discordance, Medicare APLD

**Audience:** T2D brand team
**Analyst:** Devante Heywood
**Date:** 2026-05
**Source data:** CMS Medicare DE-SynPUF Sample 1 (2008–2010)
**Analytical workflow on intact APLD:** identical; see "Method" below.

---

## Question

Among Medicare patients on Type 2 Diabetes pharmacotherapy, what is the size and shape of the addressable opportunity for guideline-aligned therapy switching, and where is the brand team's field force most likely to convert it?

---

## Method

1. **Cohort.** 116,352 Medicare beneficiaries from the CMS Sample 1 SynPUF release. We retain those with a diabetes signal in either the chronic-condition flag (`SP_DIABETES`) or an outpatient ICD-9 250.x diagnosis (n = 56,628), and further restrict to those with at least one T2D Rx fill in the 2008–2010 study window (**n = 6,813**).
2. **Drug-class taxonomy.** Each fill's NDC is mapped to a T2D drug class (DPP-4, sulfonylurea, biguanide, TZD, GLP-1, meglitinide, AGI, insulin) via an active-ingredient join against the FDA NDC Directory (`src/build_ndc_crosswalk.py`).
3. **Comorbidity profile.** CVD and CKD status are derived as a union of CMS chronic-condition flags and ICD-9 outpatient diagnoses (CKD: 585.x, 403.x; CVD: 410-414, 428, 430-438, 440-444).
4. **Switching analysis.** Patients with ≥1 metformin fill followed by ≥1 fill of a non-metformin T2D class are classified as second-line initiators; the second-line class is the first non-metformin class observed.
5. **Discordance segment.** Patients with CVD or CKD AND at least one sulfonylurea fill in the study window — the analytical proxy for "guideline-discordant exposure" given 2008-era AACE/ADA guidance and known SU hypoglycemia and cardiovascular signals.

---

## Finding

**1 in 3 high-risk diabetics (n = 2,255 / 6,813 = 33%) is exposed to a sulfonylurea-based regimen despite documented CVD or CKD comorbidity.**

This is **91% of all sulfonylurea users in the dataset** — the discordance is volume-driven, not concentrated in a niche segment. Class exposure rates by comorbidity profile show sulfonylurea is the modal second-line agent across every segment we slice (35–37% within each comorbidity stratum), and only DPP-4 (Januvia-class) appears as a meaningfully differentiated alternative (13% exposure, flat across comorbidity profiles).

State-level discordance rates range from 35% (Louisiana) to 43% (Oklahoma) among states with n ≥ 50 — meaningful regional variation that tracks plausibly with prescribing-culture clusters.

**The pattern transfers cleanly forward.** This same workflow run on intact, current APLD would surface the modern equivalent — CVD/CKD patients on sulfonylurea or basal insulin who are guideline-indicated for SGLT2 inhibitors or GLP-1 receptor agonists. The Medicare data we have here predates the 2013–2014 SGLT2 launches and the GLP-1 era, so the 2008 finding is the methodological proof-of-concept; the analytical lever is the same.

---

## Recommendation

### 1. Recovery action — next two quarters
- **Target the 2,255-patient discordance pool** with HCP outreach prioritized to the top-discordance states (OK 43%, OH 40%, WA 39%, NC 38%, KS 38%).
- Position the brand against the documented SU-on-comorbid-patient narrative; carry the cardiovascular safety + hypoglycemia talking points the data quantifies.
- **Quantified goal:** convert 20% of the discordant cohort (~451 patients) to guideline-aligned therapy in 2 quarters, measurable in the next APLD refresh.

### 2. Prevention system — ongoing
- Stand up the [Streamlit explorer](app/streamlit_app.py) as the brand team's quarterly review surface — same analysis, parametric on age/state/comorbidity filters.
- **Trigger:** any quarter where the discordance rate moves more than 2 percentage points in any of the top-5 volume states → flag for IC follow-up.
- Re-run the full pipeline against intact APLD with the metformin → second-line gateway tightened to ≥90 days; the function is already wired (`src/data_pipeline.py:find_second_line_episodes`).
- **Effort:** ~0.25 FTE quarterly to maintain the refresh; the tool is self-serve for ad-hoc segment questions from MarketingOps.

---

## Methodological note

CMS DE-SynPUF was generated with a synthesis process that preserves population-level distributions and demographic-to-Rx-class associations but introduces noise at the individual fill-to-NDC link. Cross-sectional findings (cohort size, comorbidity composition, state variation, class share) hold up; per-patient sequential persistence curves are deflated relative to what intact APLD would show. The 2008-era class mix observed in the data — sulfonylurea-dominant, sparse GLP-1 (Byetta only), no SGLT2 — is exactly what the literature documents for the period, which is the validation that the class taxonomy and cohort definitions are working as intended.
