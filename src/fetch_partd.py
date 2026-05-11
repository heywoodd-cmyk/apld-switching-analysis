"""Pull Medicare Part D Prescribers (by Provider and Drug) data from CMS.

This is current data (most recent year is 2023, released April 2025) — it does
NOT line up temporally with the 2008-2010 SynPUF cohort. We use it for the
deck's "what this analysis would look like on contemporary data" framing slide:
HCP specialty mix and Rx volume for the modern T2D drug menu.

API docs: https://data.cms.gov/provider-summary-by-type-of-service/medicare-part-d-prescribers
Dataset:  Medicare Part D Prescribers - by Provider and Drug (RY25 / DY2023)
Endpoint: https://data.cms.gov/data-api/v1/dataset/{uuid}/data

Drugs we pull (by Brnd_Name): Januvia (sitagliptin), Metformin Hcl,
Glipizide, Glipizide Er, Glyburide, Pioglitazone Hcl, Actos, Byetta,
Victoza, Ozempic, Jardiance, Farxiga, Trulicity, Mounjaro.

Output: data/raw/partd/partd_prescribers_t2d.csv (cached locally)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "data" / "raw" / "partd"
OUT_PATH = OUT_DIR / "partd_prescribers_t2d.csv"

DATASET_UUID = "9552739e-3d05-4c1b-8eff-ecabf391e2e5"
BASE = f"https://data.cms.gov/data-api/v1/dataset/{DATASET_UUID}/data"
PAGE_SIZE = 5000
# Cap per brand. Metformin alone has ~400k+ prescriber rows and isn't worth
# pulling exhaustively — we only need top-N specialty/state composition.
MAX_ROWS_PER_BRAND = 25000

# Brand names to pull (as they appear in the CMS Brnd_Name field).
T2D_BRANDS = [
    # 2008-era / still-on-market generics relevant to the SynPUF cohort
    "Januvia", "Metformin Hcl", "Glipizide", "Glipizide Er", "Glyburide",
    "Glimepiride", "Pioglitazone Hcl", "Actos",
    # Modern T2D agents — for the "what this analysis looks like today" framing
    "Byetta", "Victoza", "Ozempic", "Trulicity", "Mounjaro",
    "Jardiance", "Farxiga", "Invokana",
]


SESSION = requests.Session()


def _get_with_retry(params: dict, max_retries: int = 4) -> list[dict]:
    last_err = None
    for attempt in range(max_retries):
        try:
            r = SESSION.get(BASE, params=params, timeout=180)
            r.raise_for_status()
            return r.json()
        except (requests.exceptions.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
                requests.exceptions.Timeout) as e:
            last_err = e
            wait = 2 ** attempt
            print(f"    transient error: {type(e).__name__} — retrying in {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"failed after {max_retries} retries: {last_err}")


def fetch_brand(brand: str) -> pd.DataFrame:
    """Fetch up to MAX_ROWS_PER_BRAND pages for a given Brnd_Name."""
    rows: list[dict] = []
    offset = 0
    while offset < MAX_ROWS_PER_BRAND:
        page = _get_with_retry({
            "filter[Brnd_Name]": brand,
            "size": PAGE_SIZE,
            "offset": offset,
        })
        if not page:
            break
        rows.extend(page)
        print(f"    {brand}: +{len(page):,} (total {len(rows):,})", flush=True)
        if len(page) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
        time.sleep(0.3)
    df = pd.DataFrame(rows)
    print(f"  {brand}: {len(df):,} prescriber-rows", flush=True)
    return df


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if OUT_PATH.exists():
        print(f"[partd] cached at {OUT_PATH} — delete to refresh")
        df = pd.read_csv(OUT_PATH, dtype=str)
        print(f"  rows: {len(df):,}  brands: {df['Brnd_Name'].nunique()}")
        return 0

    print("[partd] pulling from CMS Part D Prescribers API")
    frames = []
    for b in T2D_BRANDS:
        try:
            frames.append(fetch_brand(b))
        except Exception as e:
            print(f"  WARN {b}: {type(e).__name__}: {e}")
    if not frames:
        print("[partd] no data pulled")
        return 1
    out = pd.concat(frames, ignore_index=True)
    out.to_csv(OUT_PATH, index=False)
    print(f"[partd] wrote {len(out):,} rows -> {OUT_PATH}")

    # Build a small specialty-mix summary
    summary = (
        out.assign(Tot_Clms=pd.to_numeric(out["Tot_Clms"], errors="coerce"))
           .groupby(["Brnd_Name", "Prscrbr_Type"])["Tot_Clms"]
           .agg(["sum", "count"])
           .reset_index()
           .rename(columns={"sum": "total_claims", "count": "prescriber_count"})
           .sort_values(["Brnd_Name", "total_claims"], ascending=[True, False])
    )
    summary_path = ROOT / "data" / "processed" / "partd_specialty_mix.csv"
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary.to_csv(summary_path, index=False)
    print(f"[partd] wrote specialty mix summary -> {summary_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
