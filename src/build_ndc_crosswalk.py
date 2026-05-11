"""Build an NDC -> T2D drug class crosswalk from the FDA NDC Directory.

The FDA NDC Directory (https://www.accessdata.fda.gov/cder/ndctext.zip) is the
authoritative source for U.S. prescription product NDCs and their active
ingredients. We use it to classify every NDC into one of the canonical T2D
drug classes used downstream in the analysis.

Output: data/processed/ndc_t2d_crosswalk.csv with columns:
    ndc11      11-digit NDC (zero-padded, no dashes — matches PDE PROD_SRVC_ID)
    ndc9       9-digit product NDC (labeler+product)
    drug_class one of {DPP4, METFORMIN, SULFONYLUREA, TZD, GLP1, INSULIN,
                       MEGLITINIDE, AGI, AMYLIN, OTHER_T2D}
    ingredient lower-cased active ingredient string (joined for combos)
    brand      proprietary name
    generic    non-proprietary name
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd
import requests

FDA_NDC_URL = "https://www.accessdata.fda.gov/cder/ndctext.zip"

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw" / "fda_ndc"
OUT_PATH = ROOT / "data" / "processed" / "ndc_t2d_crosswalk.csv"

# Active-ingredient keywords (lowercase, plain substring match on SUBSTANCENAME).
# Order matters: we evaluate combinations first, then pure single-ingredient.
T2D_INGREDIENTS = {
    "DPP4": [
        "sitagliptin", "saxagliptin", "linagliptin", "alogliptin",
    ],
    "METFORMIN": ["metformin"],
    "SULFONYLUREA": [
        "glipizide", "glyburide", "glibenclamide", "glimepiride",
        "chlorpropamide", "tolazamide", "tolbutamide",
    ],
    "TZD": ["pioglitazone", "rosiglitazone", "troglitazone"],
    "GLP1": [
        "exenatide", "liraglutide", "dulaglutide", "semaglutide",
        "lixisenatide", "albiglutide", "tirzepatide",
    ],
    "INSULIN": ["insulin"],
    "MEGLITINIDE": ["repaglinide", "nateglinide"],
    "AGI": ["acarbose", "miglitol"],
    "AMYLIN": ["pramlintide"],
    # SGLT2 — not on market in 2008-2010 but useful for forward-looking framing
    "SGLT2": [
        "canagliflozin", "dapagliflozin", "empagliflozin", "ertugliflozin",
    ],
}


def download_fda_ndc() -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    product_path = RAW_DIR / "product.txt"
    if product_path.exists() and product_path.stat().st_size > 1_000_000:
        print(f"  using cached {product_path}")
        return product_path
    print(f"  downloading {FDA_NDC_URL}")
    r = requests.get(FDA_NDC_URL, timeout=120)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        z.extractall(RAW_DIR)
    return product_path


def normalize_ndc11(productndc: str) -> list[str]:
    """FDA NDCs come as labeler-product (9-digit) like "0006-0277" or "00006-0277".
    Claims data uses the 11-digit form: 5-4-2 with package code appended.
    Without package info we can only generate the 9-digit prefix; the crosswalk
    is keyed by ndc9 and joined to PDE on the first 9 digits."""
    if not isinstance(productndc, str) or "-" not in productndc:
        return []
    labeler, product = productndc.split("-", 1)
    return [labeler.zfill(5) + product.zfill(4)]


def classify(substance: str) -> tuple[str | None, str]:
    if not isinstance(substance, str):
        return None, ""
    s = substance.lower()
    matched_classes: list[str] = []
    for cls, ingredients in T2D_INGREDIENTS.items():
        for kw in ingredients:
            if kw in s:
                matched_classes.append(cls)
                break
    if not matched_classes:
        return None, s
    # If it's a combination, prefer the more specific second-line agent
    # (DPP4/GLP1/SGLT2/TZD/SU) over the metformin component, since combos like
    # Janumet (sitagliptin+metformin) are clinically classified as DPP4.
    priority = ["GLP1", "DPP4", "SGLT2", "TZD", "SULFONYLUREA",
                "MEGLITINIDE", "AGI", "AMYLIN", "INSULIN", "METFORMIN"]
    for cls in priority:
        if cls in matched_classes:
            return cls, s
    return matched_classes[0], s


def main() -> int:
    print("[ndc_crosswalk] building FDA NDC -> T2D drug class crosswalk")
    product_path = download_fda_ndc()
    df = pd.read_csv(
        product_path,
        sep="\t",
        encoding="latin-1",
        dtype=str,
        on_bad_lines="skip",
        low_memory=False,
    )
    print(f"  loaded {len(df):,} FDA NDC products")

    rows: list[dict] = []
    for _, r in df.iterrows():
        cls, ingredient = classify(r.get("SUBSTANCENAME", ""))
        if cls is None:
            continue
        for ndc9 in normalize_ndc11(r.get("PRODUCTNDC", "")):
            rows.append({
                "ndc9": ndc9,
                "drug_class": cls,
                "ingredient": ingredient,
                "brand": (r.get("PROPRIETARYNAME") or "").strip(),
                "generic": (r.get("NONPROPRIETARYNAME") or "").strip(),
                "route": (r.get("ROUTENAME") or "").strip(),
                "dosage_form": (r.get("DOSAGEFORMNAME") or "").strip(),
            })

    out = pd.DataFrame(rows).drop_duplicates(subset=["ndc9"])
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_PATH, index=False)
    print(f"  wrote {len(out):,} ndc9 rows -> {OUT_PATH}")
    print()
    print("Class distribution:")
    print(out["drug_class"].value_counts().to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
