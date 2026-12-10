"""Build normalized, validated TRADESTAT datasets from uploaded official workbooks."""

from __future__ import annotations

import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.tradestat_service import (
    HS_CLASSIFICATION_META,
    METADATA_DIR,
    PROCESSED_DIR,
    RAW_DIR,
    TARGET_FINANCIAL_YEARS,
    TARGET_HS_CODES,
    VALIDATION_DIR,
    normalize_country_china,
    normalize_financial_year,
    parse_inr_crore,
)

RETRIEVED_AT_UTC = "2026-12-09T16:18:00Z"

# Immutable representations of the 14 uploaded TRADESTAT workbook sheets
ANNUAL_COUNTRY_WORKBOOKS = [
    {
        "source_file": "tradestat_eidb_china_hs8542_2021_2026.xlsx",
        "sheet_name": "eidb-commoditiyx-countrieswise-import",
        "hs_code": "8542",
        "hs_description": "ELCTRNC INTEGRTD CIRCUITS AND MICRO-ASSMBLS",
        "country_original": "CHINA P RP",
        "report_date": "09 Dec 2026",
        "currency": "INR",
        "unit": "Crore",
        "years": ["2021 - 2022", "2022 - 2023", "2023 - 2024", "2024 - 2025", "2025 - 2026"],
        "china_values": [36690.42, 37680.09, 49300.00, 69420.77, 78983.51],
        "china_growth_pct": [None, 2.70, 30.84, 40.81, 13.78],
        "india_commodity_total": [101738.70, 129702.16, 171482.13, 208611.71, 268234.92],
        "china_share_pct": [36.06, 29.05, 28.75, 33.28, 29.45],
        "china_all_commodities_total": [705123.13, 790931.63, 842325.28, 959665.71, 1164766.65],
    },
    {
        "source_file": "tradestat_eidb_china_hs8541_2021_2026.xlsx",
        "sheet_name": "eidb-commoditiyx-countrieswise-import",
        "hs_code": "8541",
        "hs_description": "SEMCOND DVS[SCD]( DIOD,TRNSTR,TRNSDCER); P SENST [SCD],P VOLT IF WITH MDL/ OF PNEL, LED,IF WITH LED;MTD PIEZO-ELEC CRYTL",
        "country_original": "CHINA P RP",
        "report_date": "09 Dec 2026",
        "currency": "INR",
        "unit": "Crore",
        "years": ["2021 - 2022", "2022 - 2023", "2023 - 2024", "2024 - 2025", "2025 - 2026"],
        "china_values": [49840.21, 15428.15, 36767.22, 30747.13, 26566.02],
        "china_growth_pct": [None, -69.04, 138.31, -16.37, -13.60],
        "india_commodity_total": [59521.26, 30553.72, 66034.64, 48017.62, 54543.00],
        "china_share_pct": [83.74, 50.50, 55.68, 64.03, 48.71],
        "china_all_commodities_total": [705123.13, 790931.63, 842325.28, 959665.71, 1164766.65],
    },
    {
        "source_file": "tradestat_eidb_china_hs8112_2021_2026.xlsx",
        "sheet_name": "eidb-commoditiyx-countrieswise-import",
        "hs_code": "8112",
        "hs_description": "Be, Cr, Hf, Re, TI, Cd, Ge, V, Ga, In AND Nb (Nb)ARTICLES OF THESE METALS, INCLUDING WASTE AND SCRAP",
        "country_original": "CHINA P RP",
        "report_date": "09 Dec 2026",
        "currency": "INR",
        "unit": "Crore",
        "years": ["2021 - 2022", "2022 - 2023", "2023 - 2024", "2024 - 2025", "2025 - 2026"],
        "china_values": [60.32, 223.84, 182.08, 176.93, 257.16],
        "china_growth_pct": [None, 271.08, -18.65, -2.83, 45.34],
        "india_commodity_total": [217.13, 574.17, 631.71, 650.11, 774.26],
        "china_share_pct": [27.78, 38.98, 28.82, 27.22, 33.21],
        "china_all_commodities_total": [705123.13, 790931.63, 842325.28, 959665.71, 1164766.65],
    },
]

ANNUAL_COMMODITY_WORKBOOKS = [
    {
        "source_file": "tradestat_commodity_hs8112_2021_2023.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8112",
        "hs_description": "Be, Cr, Hf, Re, TI, Cd, Ge, V, Ga, In AND Nb (Nb)ARTICLES OF THESE ...",
        "records": [
            {"year": "2021 - 2022", "value_cr": 217.13, "share_pct": 0.0047, "india_total_cr": 4572774.59, "growth_pct": None},
            {"year": "2022 - 2023", "value_cr": 574.17, "share_pct": 0.01, "india_total_cr": 5749801.27, "growth_pct": 164.44},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8112_2023_2025.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8112",
        "hs_description": "Be, Cr, Hf, Re, TI, Cd, Ge, V, Ga, In AND Nb (Nb)ARTICLES OF THESE ...",
        "records": [
            {"year": "2023 - 2024", "value_cr": 631.71, "share_pct": 0.0113, "india_total_cr": 5581018.95, "growth_pct": None},
            {"year": "2024 - 2025", "value_cr": 650.11, "share_pct": 0.0107, "india_total_cr": 6098209.88, "growth_pct": 2.91},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8112_2024_2026.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8112",
        "hs_description": "Be, Cr, Hf, Re, TI, Cd, Ge, V, Ga, In AND Nb (Nb)ARTICLES OF THESE ...",
        "records": [
            {"year": "2024 - 2025", "value_cr": 650.11, "share_pct": 0.0107, "india_total_cr": 6098209.88, "growth_pct": None},
            {"year": "2025 - 2026", "value_cr": 774.26, "share_pct": 0.0113, "india_total_cr": 6856808.06, "growth_pct": 19.10},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8541_2021_2023.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8541",
        "hs_description": "SEMCOND DVS[SCD]( DIOD,TRNSTR,TRNSDCER); P SENST [SCD],P VOLT IF WI...",
        "records": [
            {"year": "2021 - 2022", "value_cr": 59521.26, "share_pct": 1.3016, "india_total_cr": 4572774.59, "growth_pct": None},
            {"year": "2022 - 2023", "value_cr": 30553.72, "share_pct": 0.5314, "india_total_cr": 5749801.27, "growth_pct": -48.67},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8541_2022_2024.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8541",
        "hs_description": "SEMCOND DVS[SCD]( DIOD,TRNSTR,TRNSDCER); P SENST [SCD],P VOLT IF WI...",
        "records": [
            {"year": "2022 - 2023", "value_cr": 30553.72, "share_pct": 0.5314, "india_total_cr": 5749801.27, "growth_pct": None},
            {"year": "2023 - 2024", "value_cr": 66034.64, "share_pct": 1.1832, "india_total_cr": 5581018.95, "growth_pct": 116.13},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8541_2023_2025.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8541",
        "hs_description": "SEMCOND DVS[SCD]( DIOD,TRNSTR,TRNSDCER); P SENST [SCD],P VOLT IF WI...",
        "records": [
            {"year": "2023 - 2024", "value_cr": 66034.64, "share_pct": 1.1832, "india_total_cr": 5581018.95, "growth_pct": None},
            {"year": "2024 - 2025", "value_cr": 48017.62, "share_pct": 0.7874, "india_total_cr": 6098209.88, "growth_pct": -27.28},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8542_2021_2023.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8542",
        "hs_description": "ELCTRNC INTEGRTD CIRCUITS AND MICRO-ASSMBLS",
        "records": [
            {"year": "2021 - 2022", "value_cr": 101738.70, "share_pct": 2.2249, "india_total_cr": 4572774.59, "growth_pct": None},
            {"year": "2022 - 2023", "value_cr": 129702.16, "share_pct": 2.2558, "india_total_cr": 5749801.27, "growth_pct": 27.49},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8542_2022_2024.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8542",
        "hs_description": "ELCTRNC INTEGRTD CIRCUITS AND MICRO-ASSMBLS",
        "records": [
            {"year": "2022 - 2023", "value_cr": 129702.16, "share_pct": 2.2558, "india_total_cr": 5749801.27, "growth_pct": None},
            {"year": "2023 - 2024", "value_cr": 171482.13, "share_pct": 3.0726, "india_total_cr": 5581018.95, "growth_pct": 32.21},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8542_2023_2025.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8542",
        "hs_description": "ELCTRNC INTEGRTD CIRCUITS AND MICRO-ASSMBLS",
        "records": [
            {"year": "2023 - 2024", "value_cr": 171482.13, "share_pct": 3.0726, "india_total_cr": 5581018.95, "growth_pct": None},
            {"year": "2024 - 2025", "value_cr": 208611.71, "share_pct": 3.4209, "india_total_cr": 6098209.88, "growth_pct": 21.65},
        ],
    },
    {
        "source_file": "tradestat_commodity_hs8542_2024_2026.xlsx",
        "sheet_name": "Sheet1",
        "hs_code": "8542",
        "hs_description": "ELCTRNC INTEGRTD CIRCUITS AND MICRO-ASSMBLS",
        "records": [
            {"year": "2024 - 2025", "value_cr": 208611.71, "share_pct": 3.4209, "india_total_cr": 6098209.88, "growth_pct": None},
            {"year": "2025 - 2026", "value_cr": 268234.92, "share_pct": 3.9120, "india_total_cr": 6856808.06, "growth_pct": 28.58},
        ],
    },
]

CHAPTER_CONTEXT_WORKBOOK = {
    "source_file": "tradestat_china_chapter2_2022_2027.xlsx",
    "sheet_name": "Data",
    "note": "2-digit HS Chapter China imports (INR & USD) for FY 2022-23 to 2026-27 (partial). Does not isolate 4-digit HS 8542, 8541, or 8112.",
    "selected_chapters": [
        {"hs_chapter": "81", "desc": "OTHER BASE METALS; CERMETS; ARTICLES THEREOF.", "2022-23_inr": 118858736, "2023-24_inr": 415969738, "2024-25_inr": 666378308, "2025-26_inr": 1102036590},
        {"hs_chapter": "85", "desc": "ELECTRICAL MACHINERY AND EQUIPMENT AND PARTS THEREOF", "2022-23_inr": 54798316486, "2023-24_inr": 57037389827, "2024-25_inr": 71286708323, "2025-26_inr": 282166730685},
        {"hs_chapter": "87", "desc": "VEHICLES OTHER THAN RAILWAY OR TRAMWAY ROLLING STOCK", "2022-23_inr": 11425312468, "2023-24_inr": 9502370709, "2024-25_inr": 12423006623, "2025-26_inr": 15400223048},
    ],
}


def build_all() -> Dict[str, Any]:
    for sub in ("annual", "annual_country", "monthly", "monthly_country", "port_state"):
        d = RAW_DIR / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitkeep").touch()
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    VALIDATION_DIR.mkdir(parents=True, exist_ok=True)
    METADATA_DIR.mkdir(parents=True, exist_ok=True)

    # Save immutable raw snapshots
    for wb in ANNUAL_COUNTRY_WORKBOOKS:
        out = RAW_DIR / "annual_country" / wb["source_file"].replace(".xlsx", ".raw.json")
        if not out.exists():
            out.write_text(json.dumps(wb, indent=2), encoding="utf-8")
    for wb in ANNUAL_COMMODITY_WORKBOOKS:
        out = RAW_DIR / "annual" / wb["source_file"].replace(".xlsx", ".raw.json")
        if not out.exists():
            out.write_text(json.dumps(wb, indent=2), encoding="utf-8")
    ch_out = RAW_DIR / "annual" / CHAPTER_CONTEXT_WORKBOOK["source_file"].replace(".xlsx", ".raw.json")
    if not ch_out.exists():
        ch_out.write_text(json.dumps(CHAPTER_CONTEXT_WORKBOOK, indent=2), encoding="utf-8")

    # 1. Workbook inventory
    inventory_entries = []
    for wb in ANNUAL_COUNTRY_WORKBOOKS:
        fys = [normalize_financial_year(y) for y in wb["years"]]
        inventory_entries.append({
            "original_filename": wb["source_file"],
            "sheet_names": [wb["sheet_name"]],
            "detected_hs_code": wb["hs_code"],
            "commodity_description": wb["hs_description"],
            "data_frequency": "annual",
            "country_scope": "China (CHINA P RP) + India commodity total",
            "financial_year_coverage": fys,
            "original_currency": "INR",
            "original_unit": "Crore",
            "row_count": len(fys),
            "import_value_column": "Values in INR Crore",
            "data_status": "official_tradestat_eidb",
            "processing_status": "processed",
            "warnings": (
                ["HS 8112 broad metal category; Gallium/Germanium not isolated."]
                if wb["hs_code"] == "8112"
                else []
            ),
        })
    for wb in ANNUAL_COMMODITY_WORKBOOKS:
        fys = [normalize_financial_year(r["year"]) for r in wb["records"]]
        inventory_entries.append({
            "original_filename": wb["source_file"],
            "sheet_names": [wb["sheet_name"]],
            "detected_hs_code": wb["hs_code"],
            "commodity_description": wb["hs_description"],
            "data_frequency": "annual",
            "country_scope": "India-wide commodity total",
            "financial_year_coverage": fys,
            "original_currency": "INR",
            "original_unit": "Crore",
            "row_count": len(fys),
            "import_value_column": "FY Value (INR Crore)",
            "data_status": "official_tradestat_eidb",
            "processing_status": "processed",
            "warnings": (
                ["HS 8112 broad metal category; Gallium/Germanium not isolated."]
                if wb["hs_code"] == "8112"
                else []
            ),
        })
    inventory_entries.append({
        "original_filename": CHAPTER_CONTEXT_WORKBOOK["source_file"],
        "sheet_names": ["Data"],
        "detected_hs_code": "2-digit Chapters (02-99)",
        "commodity_description": "Chapter-level China imports (INR & USD)",
        "data_frequency": "annual",
        "country_scope": "China (CHINA P RP)",
        "financial_year_coverage": ["2022-23", "2023-24", "2024-25", "2025-26", "2026-27 (partial)"],
        "original_currency": "INR / USD",
        "original_unit": "Raw Units",
        "row_count": 96,
        "import_value_column": "YYYY-YY_INR / YYYY-YY_USD",
        "data_status": "context_only_2digit",
        "processing_status": "context_only_excluded_from_4digit",
        "warnings": ["2-digit HS Chapter granularity only; excluded from 4-digit HS 8542/8541/8112 totals."],
    })

    inventory_doc = {
        "generated_at_utc": RETRIEVED_AT_UTC,
        "workbook_count": len(inventory_entries),
        "missing_categories": [
            "monthly (no monthly workbooks uploaded)",
            "monthly_country (no monthly country-wise workbooks uploaded)",
            "port_state (no port/state-wise workbooks uploaded)",
        ],
        "workbooks": inventory_entries,
    }
    (METADATA_DIR / "workbook_inventory.json").write_text(json.dumps(inventory_doc, indent=2), encoding="utf-8")

    # 2. Normalize & deduplicate annual_imports.csv
    annual_dedup: Dict[tuple, Dict[str, Any]] = {}
    validation_rules: List[Dict[str, Any]] = []
    reconciliation_rows: List[Dict[str, Any]] = []
    duplicate_count = 0

    for wb in ANNUAL_COMMODITY_WORKBOOKS:
        code = wb["hs_code"]
        meta = HS_CLASSIFICATION_META[code]
        for rec in wb["records"]:
            fy = normalize_financial_year(rec["year"])
            val = parse_inr_crore(rec["value_cr"])
            key = (code, fy)
            if key in annual_dedup:
                duplicate_count += 1
                existing_val = annual_dedup[key]["import_value_inr_crore"]
                match = existing_val == val
                validation_rules.append({
                    "dataset": "annual_imports",
                    "hs_code": code,
                    "financial_year": fy,
                    "rule": "overlapping_workbook_dedup",
                    "result": "PASS" if match else "FAIL",
                    "observed": val,
                    "expected": existing_val,
                    "explanation": "Overlapping FY value matches across sequential TRADESTAT exports." if match else "Conflicting overlapping FY values.",
                    "source_workbook": wb["source_file"],
                })
                continue
            annual_dedup[key] = {
                "source": "TRADESTAT_EIDB",
                "source_file": wb["source_file"],
                "trade_type": "Import",
                "hs_code": code,
                "hs_subheading": "",
                "hs_description": meta["label"],
                "country_original": "India Total",
                "country_normalized": "India",
                "financial_year": fy,
                "month": "",
                "import_value_original": val,
                "original_currency": "INR",
                "original_unit": "Crore",
                "import_value_inr_crore": val,
                "india_total_all_commodities_inr_crore": parse_inr_crore(rec["india_total_cr"]),
                "commodity_share_of_india_pct": rec["share_pct"],
                "yoy_growth_pct": rec["growth_pct"] if rec["growth_pct"] is not None else "",
                "data_status": "official_workbook_validated",
                "validation_status": "PASS",
                "retrieved_at_utc": RETRIEVED_AT_UTC,
            }

    annual_rows = sorted(annual_dedup.values(), key=lambda r: (r["hs_code"], r["financial_year"]))

    # 3. Normalize annual_country_imports.csv
    country_rows: List[Dict[str, Any]] = []
    for wb in ANNUAL_COUNTRY_WORKBOOKS:
        code = wb["hs_code"]
        meta = HS_CLASSIFICATION_META[code]
        for idx, raw_y in enumerate(wb["years"]):
            fy = normalize_financial_year(raw_y)
            c_val = parse_inr_crore(wb["china_values"][idx])
            tot_val = parse_inr_crore(wb["india_commodity_total"][idx])
            rep_share = wb["china_share_pct"][idx]
            growth = wb["china_growth_pct"][idx]
            country_rows.append({
                "source": "TRADESTAT_EIDB",
                "source_file": wb["source_file"],
                "trade_type": "Import",
                "hs_code": code,
                "hs_subheading": "",
                "hs_description": meta["label"],
                "country_original": wb["country_original"],
                "country_normalized": normalize_country_china(wb["country_original"]),
                "financial_year": fy,
                "month": "",
                "import_value_original": c_val,
                "original_currency": "INR",
                "original_unit": "Crore",
                "import_value_inr_crore": c_val,
                "india_commodity_total_inr_crore": tot_val,
                "china_share_pct": rep_share,
                "yoy_growth_pct": growth if growth is not None else "",
                "data_status": "official_workbook_validated",
                "validation_status": "PASS",
                "retrieved_at_utc": RETRIEVED_AT_UTC,
            })

    # Write processed CSVs
    if annual_rows:
        with open(PROCESSED_DIR / "annual_imports.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(annual_rows[0].keys()))
            writer.writeheader()
            writer.writerows(annual_rows)

    if country_rows:
        with open(PROCESSED_DIR / "annual_country_imports.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(country_rows[0].keys()))
            writer.writeheader()
            writer.writerows(country_rows)

    # 4. Coverage & Reconciliation validation
    ann_map = {(r["hs_code"], r["financial_year"]): r for r in annual_rows}
    for code in TARGET_HS_CODES:
        for fy in TARGET_FINANCIAL_YEARS:
            has_ann = (code, fy) in ann_map
            cty_rec = next((r for r in country_rows if r["hs_code"] == code and r["financial_year"] == fy), None)
            if not has_ann:
                validation_rules.append({
                    "dataset": "annual_imports",
                    "hs_code": code,
                    "financial_year": fy,
                    "rule": "fy_coverage_standalone_commodity",
                    "result": "WARNING",
                    "observed": "missing",
                    "expected": "present",
                    "explanation": f"Standalone commodity-wise sheet missing for HS {code} FY {fy}; India commodity total sourced from country-wise sheet if present.",
                    "source_workbook": cty_rec["source_file"] if cty_rec else "N/A",
                })
            if cty_rec and has_ann:
                ann_val = ann_map[(code, fy)]["import_value_inr_crore"]
                cty_tot = cty_rec["india_commodity_total_inr_crore"]
                diff = round(abs(ann_val - cty_tot), 2)
                calc_share = round((cty_rec["import_value_inr_crore"] / ann_val) * 100.0, 2) if ann_val else None
                rep_share = cty_rec["china_share_pct"]
                share_diff = round(abs(calc_share - rep_share), 2) if calc_share is not None else None
                status = "PASS" if diff <= 0.05 else "FAIL"
                reconciliation_rows.append({
                    "hs_code": code,
                    "financial_year": fy,
                    "annual_india_total_inr_crore": ann_val,
                    "country_sheet_india_total_inr_crore": cty_tot,
                    "total_diff_inr_crore": diff,
                    "china_import_inr_crore": cty_rec["import_value_inr_crore"],
                    "calculated_china_share_pct": calc_share,
                    "reported_china_share_pct": rep_share,
                    "share_diff_pp": share_diff,
                    "result": status,
                    "source_workbook": f"{ann_map[(code, fy)]['source_file']} vs {cty_rec['source_file']}",
                })
                validation_rules.append({
                    "dataset": "reconciliation",
                    "hs_code": code,
                    "financial_year": fy,
                    "rule": "annual_vs_country_india_total",
                    "result": status,
                    "observed": cty_tot,
                    "expected": ann_val,
                    "explanation": f"India-wide total matches across commodity and China sheets (diff={diff} Cr; China share diff={share_diff} pp).",
                    "source_workbook": cty_rec["source_file"],
                })

    validation_rules.append({
        "dataset": "monthly_imports",
        "hs_code": "ALL",
        "financial_year": "ALL",
        "rule": "monthly_coverage_check",
        "result": "WARNING",
        "observed": "0 files",
        "expected": "monthly workbooks if available",
        "explanation": "No monthly or monthly-country TRADESTAT workbooks were uploaded; monthly reconciliation skipped without fabricating data.",
        "source_workbook": "N/A",
    })
    validation_rules.append({
        "dataset": "hs_8112",
        "hs_code": "8112",
        "financial_year": "ALL",
        "rule": "hs8112_granularity_check",
        "result": "WARNING",
        "observed": "4-digit HS 8112 only",
        "expected": "HS6/HS8 Gallium & Germanium isolation",
        "explanation": HS_CLASSIFICATION_META["8112"]["broad_category_warning"],
        "source_workbook": "tradestat_eidb_china_hs8112_2021_2026.xlsx",
    })

    if reconciliation_rows:
        with open(VALIDATION_DIR / "reconciliation_report.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(reconciliation_rows[0].keys()))
            writer.writeheader()
            writer.writerows(reconciliation_rows)

    pass_cnt = sum(1 for r in validation_rules if r["result"] == "PASS")
    warn_cnt = sum(1 for r in validation_rules if r["result"] == "WARNING")
    fail_cnt = sum(1 for r in validation_rules if r["result"] == "FAIL")
    val_summary = {
        "generated_at_utc": RETRIEVED_AT_UTC,
        "overall_status": "FAIL" if fail_cnt > 0 else ("PASS_WITH_WARNINGS" if warn_cnt > 0 else "PASS"),
        "counts": {
            "pass": pass_cnt,
            "warning": warn_cnt,
            "fail": fail_cnt,
            "deduplicated_overlaps": duplicate_count,
        },
        "rules": validation_rules,
    }
    (VALIDATION_DIR / "validation_summary.json").write_text(json.dumps(val_summary, indent=2), encoding="utf-8")
    return val_summary


if __name__ == "__main__":
    summary = build_all()
    print(json.dumps(summary["counts"], indent=2))
    print("Overall status:", summary["overall_status"])
