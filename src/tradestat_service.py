"""TRADESTAT Official Indian Import Data Service (Phase 3-5).

Provides:
1. Workbook loading & normalization (preserving original values, units, and country names).
2. Structural, coverage, and cross-source reconciliation validation.
3. Validated China-focused analytics for HS 8542, HS 8541, and HS 8112 (kept strictly separate).
4. Cross-source comparison with existing 2022 UN Comtrade baseline (without overwriting Comtrade).
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
TRADESTAT_DIR = _PROJECT_ROOT / "data" / "tradestat"
RAW_DIR = TRADESTAT_DIR / "raw"
PROCESSED_DIR = TRADESTAT_DIR / "processed"
VALIDATION_DIR = TRADESTAT_DIR / "validation"
METADATA_DIR = TRADESTAT_DIR / "metadata"

TARGET_HS_CODES = ("8542", "8541", "8112")
TARGET_FINANCIAL_YEARS = ("2022-23", "2023-24", "2024-25", "2025-26")

HS_CLASSIFICATION_META = {
    "8542": {
        "hs_code": "8542",
        "label": "Electronic Integrated Circuits and Micro-Assemblies",
        "role": "Primary semiconductor IC exposure for CounterVerse",
        "broad_category_warning": None,
    },
    "8541": {
        "hs_code": "8541",
        "label": "Semiconductor Devices (Diodes, Transistors, Photosensitive/LED, Piezo)",
        "role": "Supporting semiconductor import exposure",
        "broad_category_warning": None,
    },
    "8112": {
        "hs_code": "8112",
        "label": "HS 8112 — Broad Metal Category; Gallium/Germanium-specific value not isolated.",
        "role": "Broad upstream specialty metals basket (Be, Cr, Hf, Re, Tl, Cd, Ge, V, Ga, In, Nb)",
        "broad_category_warning": "HS 8112 — Broad Metal Category; Gallium/Germanium-specific value not isolated.",
    },
}


def normalize_financial_year(raw_fy: Any) -> Optional[str]:
    """Normalize FY strings like '2022 - 2023' or '2022-23' to canonical '2022-23'."""
    if raw_fy is None:
        return None
    s = str(raw_fy).strip().replace(" ", "")
    if "-" not in s:
        return None
    parts = s.split("-")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        return None
    y1 = int(parts[0])
    y2 = int(parts[1][-2:])
    if (y1 + 1) % 100 != y2:
        return None
    return f"{y1}-{y2:02d}"


def normalize_country_china(raw_country: Any) -> str:
    """Normalize country labels that clearly identify China; preserve others."""
    if raw_country is None:
        return "Unknown"
    s = str(raw_country).strip()
    upper = s.upper()
    if upper in ("CHINA P RP", "CHINA", "PEOPLE'S REPUBLIC OF CHINA", "PEOPLES REPUBLIC OF CHINA", "CHINA PR"):
        return "China"
    return s


def parse_inr_crore(val: Any) -> Optional[float]:
    """Parse numeric INR Crore values safely without inventing zeros."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    s = str(val).strip().replace(",", "")
    if not s or s.lower() in ("nan", "none", "na", "-"):
        return None
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def convert_raw_inr_to_crore(raw_inr: Any) -> Optional[float]:
    """Convert raw INR rupees (1e7 INR = 1 INR Crore) deterministically."""
    val = parse_inr_crore(raw_inr)
    if val is None:
        return None
    return round(val / 10_000_000.0, 4)


def _read_csv_records(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_tradestat_inventory() -> Dict[str, Any]:
    return _read_json(METADATA_DIR / "workbook_inventory.json") or {"workbooks": [], "missing_categories": []}


def load_validation_summary() -> Dict[str, Any]:
    return _read_json(VALIDATION_DIR / "validation_summary.json") or {"overall_status": "MISSING", "rules": []}


def load_reconciliation_report() -> List[Dict[str, Any]]:
    return _read_csv_records(VALIDATION_DIR / "reconciliation_report.csv")


def load_annual_imports(validated_only: bool = True) -> List[Dict[str, Any]]:
    rows = _read_csv_records(PROCESSED_DIR / "annual_imports.csv")
    out = []
    for r in rows:
        if validated_only and r.get("validation_status") == "FAIL":
            continue
        r["import_value_original"] = parse_inr_crore(r.get("import_value_original"))
        r["import_value_inr_crore"] = parse_inr_crore(r.get("import_value_inr_crore"))
        r["india_total_all_commodities_inr_crore"] = parse_inr_crore(r.get("india_total_all_commodities_inr_crore"))
        r["yoy_growth_pct"] = parse_inr_crore(r.get("yoy_growth_pct"))
        r["commodity_share_of_india_pct"] = parse_inr_crore(r.get("commodity_share_of_india_pct"))
        out.append(r)
    return out


def load_annual_country_imports(validated_only: bool = True) -> List[Dict[str, Any]]:
    rows = _read_csv_records(PROCESSED_DIR / "annual_country_imports.csv")
    out = []
    for r in rows:
        if validated_only and r.get("validation_status") == "FAIL":
            continue
        r["import_value_original"] = parse_inr_crore(r.get("import_value_original"))
        r["import_value_inr_crore"] = parse_inr_crore(r.get("import_value_inr_crore"))
        r["india_commodity_total_inr_crore"] = parse_inr_crore(r.get("india_commodity_total_inr_crore"))
        r["china_share_pct"] = parse_inr_crore(r.get("china_share_pct"))
        r["yoy_growth_pct"] = parse_inr_crore(r.get("yoy_growth_pct"))
        out.append(r)
    return out


def load_monthly_imports() -> Dict[str, Any]:
    path = PROCESSED_DIR / "monthly_imports.csv"
    if not path.exists():
        return {
            "available": False,
            "records": [],
            "reason": "No monthly or monthly-country TRADESTAT workbooks were uploaded in raw/monthly/ or raw/monthly_country/.",
        }
    return {"available": True, "records": _read_csv_records(path), "reason": None}


def compute_tradestat_analytics(
    hs_code: Optional[str] = None,
    financial_year: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute validated China-focused TRADESTAT analytics without altering Comtrade or PCaR."""
    annual = load_annual_imports(validated_only=True)
    country = load_annual_country_imports(validated_only=True)
    validation = load_validation_summary()
    inventory = load_tradestat_inventory()

    if hs_code:
        annual = [r for r in annual if r.get("hs_code") == hs_code]
        country = [r for r in country if r.get("hs_code") == hs_code]
    if financial_year:
        fy_norm = normalize_financial_year(financial_year) or financial_year
        annual = [r for r in annual if r.get("financial_year") == fy_norm]
        country = [r for r in country if r.get("financial_year") == fy_norm]

    # Separate datasets by HS code (never combined into a single total)
    by_hs: Dict[str, Any] = {}
    for code in ([hs_code] if hs_code in TARGET_HS_CODES else list(TARGET_HS_CODES)):
        ann_rows = sorted(
            [r for r in annual if r.get("hs_code") == code],
            key=lambda x: x.get("financial_year", ""),
        )
        cty_rows = sorted(
            [r for r in country if r.get("hs_code") == code],
            key=lambda x: x.get("financial_year", ""),
        )
        ann_map = {r["financial_year"]: r for r in ann_rows}
        series = []
        prev_china = None
        for cr in cty_rows:
            fy = cr["financial_year"]
            china_val = cr.get("import_value_inr_crore")
            india_total = (ann_map.get(fy) or {}).get("import_value_inr_crore")
            if india_total is None:
                india_total = cr.get("india_commodity_total_inr_crore")

            calc_share = None
            if china_val is not None and india_total is not None and india_total > 0:
                calc_share = round((china_val / india_total) * 100.0, 2)

            calc_yoy = cr.get("yoy_growth_pct")
            if calc_yoy is None and prev_china and china_val is not None and prev_china > 0:
                calc_yoy = round(((china_val - prev_china) / prev_china) * 100.0, 2)
            prev_china = china_val

            series.append({
                "financial_year": fy,
                "china_import_inr_crore": china_val,
                "india_total_import_inr_crore": india_total,
                "china_share_pct": calc_share if calc_share is not None else cr.get("china_share_pct"),
                "reported_china_share_pct": cr.get("china_share_pct"),
                "yoy_growth_pct": calc_yoy,
                "data_status": cr.get("data_status", "official_workbook_validated"),
                "source_file": cr.get("source_file"),
            })

        by_hs[code] = {
            "classification": HS_CLASSIFICATION_META[code],
            "annual_series": series,
            "latest_fy": series[-1] if series else None,
        }

    # Cross-source observation vs UN Comtrade 2022 (never overwrite Comtrade)
    comtrade_comparison = {
        "note": "Separate source observation only. UN Comtrade uses Calendar Year 2022 (USD * 83.0); TRADESTAT uses Indian Financial Year (Apr-Mar, INR Crore). Differences reflect CY vs FY period alignment and exchange-rate conventions.",
        "hs8542_comtrade_cy2022_inr_crore": 133814.34,
        "hs8542_tradestat_fy22_23_india_inr_crore": next(
            (r["india_total_import_inr_crore"] for r in by_hs.get("8542", {}).get("annual_series", []) if r["financial_year"] == "2022-23"),
            None,
        ),
        "hs8112_comtrade_cy2022_inr_crore": 552.84,
        "hs8112_tradestat_fy22_23_india_inr_crore": next(
            (r["india_total_import_inr_crore"] for r in by_hs.get("8112", {}).get("annual_series", []) if r["financial_year"] == "2022-23"),
            None,
        ),
    }

    return {
        "source": "Ministry of Commerce & Industry, Government of India — TRADESTAT (EIDB)",
        "country_focus": "China (CHINA P RP)",
        "hs_datasets_separate": True,
        "by_hs": by_hs,
        "monthly_status": load_monthly_imports(),
        "validation_summary": validation,
        "comtrade_cross_reference": comtrade_comparison,
        "workbook_count": len(inventory.get("workbooks", [])),
        "missing_categories": inventory.get("missing_categories", []),
        "governance_disclosures": [
            "TRADESTAT is an official Indian trade-data source (DGCI&S / Ministry of Commerce EIDB).",
            "Data is derived strictly from uploaded official workbooks; missing monthly and port/state workbooks are disclosed.",
            "CounterVerse scope remains China-focused; HS 8541, HS 8542, and HS 8112 are never combined.",
            "HS 8112 is a broad metal category; Gallium/Germanium-specific value is not isolated in the 4-digit workbooks.",
            "National import totals do not directly establish OEM-level automotive BOM dependency.",
        ],
    }


def get_hs_breakdown() -> Dict[str, Any]:
    """Return HS-code classification details and HS 8112 broad-category warning."""
    analytics = compute_tradestat_analytics()
    chapter_path = PROCESSED_DIR / "china_chapter_imports_context.csv"
    chapter_rows = _read_csv_records(chapter_path)
    return {
        "hs_classifications": HS_CLASSIFICATION_META,
        "hs8112_subheadings_available": False,
        "hs8112_warning": HS_CLASSIFICATION_META["8112"]["broad_category_warning"],
        "by_hs": analytics["by_hs"],
        "china_chapter_context_rows": len(chapter_rows),
        "china_chapter_context_note": "Uploaded 'Data' sheet contains 2-digit HS Chapter totals (e.g., Ch 85, Ch 81, Ch 87), not 4-digit or 8-digit subheadings.",
    }
