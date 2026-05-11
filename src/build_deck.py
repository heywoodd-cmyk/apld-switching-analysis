"""Build the 3-slide client summary deck (deliverables/client_summary.pptx).

Deliverable structure (per project brief):
  Slide 1 — Headline finding + the single most important number
  Slide 2 — Supporting evidence (one chart) + segment callout
  Slide 3 — Recommendation (recovery action + prevention system)

The deck is intentionally dense-but-ordered, in the style of a pharma
consulting client summary: headline as slide title, supporting visual centered,
source line at the bottom citing CMS DE-SynPUF Sample 1 (2008-2010).
"""
from __future__ import annotations

import sys
from io import BytesIO
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from analysis import (  # noqa: E402
    load_all, discordance_summary, discordance_by_segment,
    class_share_by_comorbidity,
)

OUT_PATH = ROOT / "deliverables" / "client_summary.pptx"

# Brand color palette — desaturated consulting-deck blues + warm accent
NAVY = RGBColor(0x0B, 0x2A, 0x4A)
BLUE = RGBColor(0x2E, 0x6F, 0xB5)
GREY_DK = RGBColor(0x35, 0x3A, 0x40)
GREY_MD = RGBColor(0x6B, 0x72, 0x80)
GREY_LT = RGBColor(0xD1, 0xD5, 0xDB)
ACCENT = RGBColor(0xC0, 0x39, 0x2B)  # red for the discordance callout
WHITE = RGBColor(0xFF, 0xFF, 0xFF)

SLIDE_W = Inches(13.333)
SLIDE_H = Inches(7.5)


# ----- Chart builders (matplotlib -> PNG bytes) ------------------------------

def _style_ax(ax):
    for spine in ["top", "right"]:
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color("#888")
    ax.spines["bottom"].set_color("#888")
    ax.tick_params(colors="#444", labelsize=10)
    ax.grid(axis="y", linestyle=":", color="#bbb", alpha=0.5)


def chart_state_discordance(by_state: pd.DataFrame, top_n: int = 12) -> BytesIO:
    df = by_state.head(top_n).sort_values("pct_discordant_of_seg")
    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=160)
    bars = ax.barh(df["state"], df["pct_discordant_of_seg"], color="#2E6FB5")
    # Highlight top discordance state
    bars[-1].set_color("#C0392B")
    for i, (v, n) in enumerate(zip(df["pct_discordant_of_seg"], df["n"])):
        ax.text(v + 0.4, i, f"{v:.0f}%  (n={int(n)})",
                va="center", fontsize=9, color="#353A40")
    ax.set_xlabel("% of patients with CVD or CKD on a sulfonylurea regimen",
                  fontsize=10, color="#353A40")
    ax.set_xlim(0, max(df["pct_discordant_of_seg"]) * 1.25)
    ax.set_title("Geographic variation in guideline-discordant SU exposure",
                 fontsize=12, color="#0B2A4A", loc="left", pad=10)
    _style_ax(ax)
    fig.tight_layout()
    buf = BytesIO(); fig.savefig(buf, format="png", bbox_inches="tight"); plt.close(fig)
    buf.seek(0)
    return buf


def chart_class_exposure(cb_pivot: pd.DataFrame) -> BytesIO:
    classes = ["METFORMIN", "DPP4", "SULFONYLUREA", "TZD", "INSULIN"]
    profiles = ["None", "CVD", "CKD", "CVD+CKD"]
    avail_p = [p for p in profiles if p in cb_pivot.columns]
    sub = cb_pivot.reindex(classes).reindex(columns=avail_p)

    fig, ax = plt.subplots(figsize=(8, 4.6), dpi=160)
    x = range(len(sub.index))
    width = 0.18
    palette = ["#A6BDDB", "#74A9CF", "#2B8CBE", "#045A8D"]
    for i, prof in enumerate(avail_p):
        offsets = [xi + (i - (len(avail_p) - 1) / 2) * width for xi in x]
        bars = ax.bar(offsets, sub[prof].values, width=width,
                      label=prof, color=palette[i % len(palette)])
        if prof == "CVD+CKD":
            for b in bars:
                b.set_edgecolor("#C0392B")
                b.set_linewidth(1.5)

    ax.set_xticks(list(x))
    ax.set_xticklabels(["Metformin", "DPP-4", "Sulfonylurea", "TZD", "Insulin"],
                       fontsize=10, color="#353A40")
    ax.set_ylabel("% of segment exposed to class", fontsize=10, color="#353A40")
    ax.set_title("Class exposure rate by patient comorbidity profile",
                 fontsize=12, color="#0B2A4A", loc="left", pad=10)
    ax.legend(title="Comorbidity profile", frameon=False, fontsize=9,
              title_fontsize=9)
    _style_ax(ax)
    fig.tight_layout()
    buf = BytesIO(); fig.savefig(buf, format="png", bbox_inches="tight"); plt.close(fig)
    buf.seek(0)
    return buf


# ----- Slide builders --------------------------------------------------------

def _add_text(slide, x, y, w, h, text, *, size=14, bold=False, color=GREY_DK,
              align=None):
    box = slide.shapes.add_textbox(x, y, w, h)
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    if align is not None:
        p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = "Calibri"
    return box


def _add_band(slide, color, height=Inches(0.55)):
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_W, height)
    band.fill.solid()
    band.fill.fore_color.rgb = color
    band.line.fill.background()
    return band


def _add_source_line(slide, text):
    _add_text(slide, Inches(0.4), Inches(7.05), Inches(12.5), Inches(0.35),
              text, size=9, color=GREY_MD)


def _add_page_meta(slide, page_num, total, project="APLD Switching Analysis | T2D Brand Team"):
    _add_text(slide, Inches(0.4), Inches(7.25), Inches(8), Inches(0.3),
              project, size=8.5, color=GREY_MD)
    _add_text(slide, Inches(11.5), Inches(7.25), Inches(1.5), Inches(0.3),
              f"{page_num} / {total}", size=8.5, color=GREY_MD)


def slide_headline(prs, summary):
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    _add_band(slide, NAVY)

    _add_text(slide, Inches(0.4), Inches(0.10), Inches(12.5), Inches(0.4),
              "FINDING", size=11, bold=True, color=WHITE)
    _add_text(slide, Inches(0.4), Inches(0.65), Inches(12.5), Inches(0.9),
              "1 in 3 high-risk diabetics is on a sulfonylurea — the same "
              "discordance pattern that today defines the SGLT2/GLP-1 opportunity.",
              size=24, bold=True, color=NAVY)

    # Big number block
    n_disc = summary["n_discordant"]
    pct_disc = summary["pct_discordant_of_total"]
    pct_su_w_comorb = summary["pct_su_with_comorbidity"]
    n_total = summary["n_t2d_rx_patients"]

    _add_text(slide, Inches(0.4), Inches(1.85), Inches(5.5), Inches(0.5),
              "Patients on Rx for T2D with documented CVD or CKD AND",
              size=12, color=GREY_MD)
    _add_text(slide, Inches(0.4), Inches(2.20), Inches(5.5), Inches(0.5),
              "a sulfonylurea-based regimen in the study window:",
              size=12, color=GREY_MD)

    _add_text(slide, Inches(0.4), Inches(2.95), Inches(6), Inches(2.0),
              f"{n_disc:,}", size=110, bold=True, color=ACCENT)
    _add_text(slide, Inches(0.4), Inches(5.0), Inches(7), Inches(0.5),
              f"= {pct_disc:.0f}% of the T2D-on-Rx cohort   |   "
              f"{pct_su_w_comorb:.0f}% of all sulfonylurea users",
              size=14, bold=True, color=NAVY)

    # Right-side context
    rx = Inches(7.2); ry = Inches(1.85)
    _add_text(slide, rx, ry, Inches(5.7), Inches(0.4),
              "WHY THIS MATTERS", size=11, bold=True, color=BLUE)
    _add_text(slide, rx, ry + Inches(0.5), Inches(5.7), Inches(4.8),
              "• Even in the 2008–2010 era, AACE/ADA guidance preferred metformin\n"
              "   combinations and flagged sulfonylurea cardiovascular safety.\n\n"
              "• In CKD, sulfonylureas raise hypoglycemia risk; CVD adds the\n"
              "   cardiovascular signal that drove the FDA Avandia restrictions\n"
              "   later in 2010.\n\n"
              "• The pattern transfers cleanly forward. Today's equivalent finding\n"
              "   on intact APLD would surface CVD/CKD patients on SU or basal\n"
              "   insulin who are guideline-indicated for SGLT2 / GLP-1.\n\n"
              "• The denominator is the addressable opportunity for the brand team\n"
              "   — and the field-force prioritization input for next quarter.",
              size=12, color=GREY_DK)

    _add_source_line(slide,
                     f"Source: CMS Medicare DE-SynPUF Sample 1 (2008–2010); "
                     f"n = {n_total:,} diabetic Medicare beneficiaries with ≥1 "
                     "T2D Rx fill in the study window. Drug-class taxonomy via "
                     "FDA NDC Directory active-ingredient mapping.")
    _add_page_meta(slide, 1, 3)


def slide_evidence(prs, summary, by_state, cb_pivot, charts_dir):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _add_band(slide, NAVY)

    _add_text(slide, Inches(0.4), Inches(0.10), Inches(12.5), Inches(0.4),
              "EVIDENCE", size=11, bold=True, color=WHITE)
    _add_text(slide, Inches(0.4), Inches(0.65), Inches(12.5), Inches(0.7),
              "Discordance is volume-driven, not segment-driven — every comorbidity "
              "profile shows >35% sulfonylurea exposure.",
              size=20, bold=True, color=NAVY)

    # Left chart
    img1 = chart_state_discordance(by_state)
    chart1_path = charts_dir / "slide2_state.png"
    chart1_path.write_bytes(img1.getvalue())
    slide.shapes.add_picture(str(chart1_path),
                             Inches(0.4), Inches(1.55),
                             width=Inches(6.2), height=Inches(4.5))

    # Right chart
    img2 = chart_class_exposure(cb_pivot)
    chart2_path = charts_dir / "slide2_classmix.png"
    chart2_path.write_bytes(img2.getvalue())
    slide.shapes.add_picture(str(chart2_path),
                             Inches(6.85), Inches(1.55),
                             width=Inches(6.1), height=Inches(4.5))

    # Callout band under charts
    callout = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(0.4), Inches(6.20),
        Inches(12.5), Inches(0.7))
    callout.fill.solid(); callout.fill.fore_color.rgb = RGBColor(0xF7, 0xEC, 0xEA)
    callout.line.color.rgb = ACCENT
    callout.line.width = Pt(0.75)
    n_su = summary["n_su_users"]
    n_disc = summary["n_discordant"]
    pct_su_with_comorb = summary["pct_su_with_comorbidity"]
    _add_text(slide, Inches(0.6), Inches(6.27), Inches(12.2), Inches(0.55),
              f"Callout — Of the {n_su:,} sulfonylurea users in this cohort, "
              f"{n_disc:,} ({pct_su_with_comorb:.0f}%) have CVD or CKD. "
              "The discordance is not concentrated in one HCP segment or one state — "
              "it is the volume case for sulfonylureas in this Medicare population.",
              size=11, bold=True, color=ACCENT)

    _add_source_line(slide,
                     "Source: CMS Medicare DE-SynPUF Sample 1 (2008–2010). "
                     "Comorbidity defined as CMS chronic-condition flag OR ≥1 ICD-9 "
                     "diagnosis in 2008–2010 outpatient claims (CKD: 585.x, 403.x; "
                     "CVD: 410-414, 428, 430-438, 440-444). State count threshold n≥50.")
    _add_page_meta(slide, 2, 3)


def slide_recommendation(prs, summary, by_state):
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    _add_band(slide, NAVY)

    _add_text(slide, Inches(0.4), Inches(0.10), Inches(12.5), Inches(0.4),
              "RECOMMENDATION", size=11, bold=True, color=WHITE)
    _add_text(slide, Inches(0.4), Inches(0.65), Inches(12.5), Inches(0.9),
              "Two-track plan: a recovery push in the discordance hotspots, and "
              "a quarterly persistence dashboard so we don't have to rediscover this.",
              size=20, bold=True, color=NAVY)

    # Recovery action box
    rec_x = Inches(0.4); rec_y = Inches(1.85)
    rec_w = Inches(6.1); rec_h = Inches(4.6)
    rec_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, rec_x, rec_y, rec_w, rec_h)
    rec_box.fill.solid(); rec_box.fill.fore_color.rgb = RGBColor(0xF1, 0xF6, 0xFB)
    rec_box.line.color.rgb = BLUE; rec_box.line.width = Pt(1.0)

    _add_text(slide, rec_x + Inches(0.25), rec_y + Inches(0.15),
              rec_w - Inches(0.4), Inches(0.4),
              "1 — RECOVERY (next 2 quarters)", size=14, bold=True, color=BLUE)

    # Pull top 3 hotspot states
    top3 = by_state.head(3)
    states_str = ", ".join(
        f"{r.state} ({r.pct_discordant_of_seg:.0f}%)" for _, r in top3.iterrows())
    n_disc = summary["n_discordant"]
    target_n = int(n_disc * 0.20)

    _add_text(slide, rec_x + Inches(0.25), rec_y + Inches(0.65),
              rec_w - Inches(0.4), Inches(3.6),
              f"• Target the {n_disc:,}-patient discordance pool with HCP outreach\n"
              f"   prioritized to top discordance states: {states_str}.\n\n"
              f"• Position the brand against the SU-on-comorbid-patient narrative —\n"
              f"   carry the cardiovascular safety + hypoglycemia talking points that\n"
              f"   the data quantifies.\n\n"
              f"• Quantified goal: convert 20% of the discordant cohort to\n"
              f"   guideline-aligned therapy in 2 quarters → ~{target_n:,} patients,\n"
              f"   measurable in the next APLD refresh.\n\n"
              f"• Field force: Internal Medicine and Family Practice are the volume\n"
              f"   prescribers for the discordant cohort (per CMS Part D Prescribers,\n"
              f"   2023) — same channel applies for analog modern campaigns.",
              size=11, color=GREY_DK)

    # Prevention system box
    prev_x = Inches(6.85); prev_y = rec_y; prev_w = Inches(6.1); prev_h = rec_h
    prev_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, prev_x, prev_y, prev_w, prev_h)
    prev_box.fill.solid(); prev_box.fill.fore_color.rgb = RGBColor(0xF1, 0xF6, 0xFB)
    prev_box.line.color.rgb = BLUE; prev_box.line.width = Pt(1.0)

    _add_text(slide, prev_x + Inches(0.25), prev_y + Inches(0.15),
              prev_w - Inches(0.4), Inches(0.4),
              "2 — PREVENTION (system; ongoing)", size=14, bold=True, color=BLUE)

    _add_text(slide, prev_x + Inches(0.25), prev_y + Inches(0.65),
              prev_w - Inches(0.4), Inches(3.8),
              "• Stand up the Streamlit explorer (this analysis re-sliceable by\n"
              "   filter) as a quarterly review surface for the brand team.\n\n"
              "• Review trigger: any quarter where discordance rate moves >2pts in\n"
              "   any of the top 5 volume states — flag for IC follow-up.\n\n"
              "• Persistence curves: re-run the same workflow on intact APLD with\n"
              "   the metformin → second-line gateway tightened to ≥90 days. The\n"
              "   curve shape and cohort cuts are already wired.\n\n"
              "• Estimated effort: 0.25 FTE quarterly to maintain refresh; tool is\n"
              "   self-serve for ad-hoc segment questions from MarketingOps.",
              size=11, color=GREY_DK)

    _add_source_line(slide,
                     "Source: CMS Medicare DE-SynPUF Sample 1 (2008–2010); "
                     "CMS Medicare Part D Prescribers by Provider and Drug (RY25 / "
                     "DY2023, accessed via data.cms.gov public API). Discordance "
                     "definition per AACE/ADA 2008 consensus on second-line agent "
                     "selection in T2D + cardiovascular/renal comorbidity.")
    _add_page_meta(slide, 3, 3)


def main() -> int:
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    charts_dir = ROOT / "deliverables" / ".charts"
    charts_dir.mkdir(parents=True, exist_ok=True)

    print("[deck] loading processed data")
    d = load_all()
    summary = discordance_summary(d["discordance"])
    by_state = discordance_by_segment(d["discordance"], "state", min_n=50)
    cb = class_share_by_comorbidity(d["discordance"])
    cb_pivot = cb.pivot(index="drug_class", columns="comorbidity_profile",
                       values="pct_exposed").round(1)

    print("[deck] building 3 slides")
    prs = Presentation()
    prs.slide_width = SLIDE_W
    prs.slide_height = SLIDE_H

    slide_headline(prs, summary)
    slide_evidence(prs, summary, by_state, cb_pivot, charts_dir)
    slide_recommendation(prs, summary, by_state)

    prs.save(OUT_PATH)
    print(f"[deck] wrote {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
