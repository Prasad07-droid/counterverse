"""
Build script for CounterVerse Automotive End-Use Intelligence Layer (Phases 1-8).
Reads existing validated TRADESTAT CSVs, preserved SIAM 2021 backtest, and the
official MoSPI SUT 2022-23 / 2023-24 XLSX workbooks (plus verified session PDFs)
to produce all standardized datasets, evidence registers, and validation reports.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from src.automotive_end_use_service import (
    AUTO_END_USE_DIR,
    AUTO_PROCESSED_DIR,
    AUTO_VALIDATION_DIR,
    SIAM_BACKTEST_PATH,
    TRADESTAT_PROCESSED_DIR,
    VALID_FINANCIAL_YEARS,
    VALID_HS_CODES,
    run_automated_validation,
)

USER_UPLOADED_DIR = Path(
    r"C:\Users\Dattaprasad\.gemini\antigravity\brain\3c845530-6a2d-4652-959e-203ae5856a7a\.user_uploaded"
)

SUT_2022_23_XLSX = (
    USER_UPLOADED_DIR / "media_1796836874626_3829dc8d.xlsx"
)
SUT_2023_24_XLSX = (
    USER_UPLOADED_DIR / "media_1796836874648_d62eb42b.xlsx"
)


def _sha256_file(path: Path) -> Optional[str]:
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _col_letters_to_idx(col_ref: str) -> int:
    idx = 0
    for ch in col_ref:
        if ch.isalpha():
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx - 1


def _parse_xlsx_sheets(xlsx_path: Path) -> Dict[str, List[List[str]]]:
    """Pure-stdlib XLSX reader returning {sheet_name: rows_as_str_lists}."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall("m:si", ns):
                texts = [t.text or "" for t in si.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")]
                shared_strings.append("".join(texts))

        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rel_map = {
            rel.attrib["Id"]: rel.attrib["Target"]
            for rel in rels_root
            if "Id" in rel.attrib and "Target" in rel.attrib
        }

        out: Dict[str, List[List[str]]] = {}
        for sheet_el in wb_root.findall(".//m:sheet", ns):
            name = sheet_el.attrib["name"]
            rid = sheet_el.attrib.get(
                "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", ""
            )
            target = rel_map.get(rid, "").lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            s_root = ET.fromstring(zf.read(target))
            rows_dict: Dict[int, Dict[int, str]] = {}
            max_col = 0
            for c_el in s_root.findall(".//m:c", ns):
                ref = c_el.attrib.get("r", "")
                col_str = "".join(ch for ch in ref if ch.isalpha())
                row_str = "".join(ch for ch in ref if ch.isdigit())
                if not col_str or not row_str:
                    continue
                r_idx = int(row_str) - 1
                c_idx = _col_letters_to_idx(col_str)
                max_col = max(max_col, c_idx)
                t_attr = c_el.attrib.get("t", "")
                v_el = c_el.find("m:v", ns)
                val = ""
                if v_el is not None and v_el.text is not None:
                    if t_attr == "s":
                        val = shared_strings[int(v_el.text)]
                    else:
                        val = v_el.text
                elif t_attr == "inlineStr":
                    is_el = c_el.find("m:is", ns)
                    if is_el is not None:
                        val = "".join(
                            t.text or ""
                            for t in is_el.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")
                        )
                rows_dict.setdefault(r_idx, {})[c_idx] = val

            max_row = max(rows_dict.keys()) if rows_dict else -1
            matrix: List[List[str]] = []
            for r in range(max_row + 1):
                row_map = rows_dict.get(r, {})
                matrix.append([row_map.get(c, "") for c in range(max_col + 1)])
            out[name] = matrix
        return out


def _num_or_none(val: str) -> Optional[float]:
    s = (val or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _extract_sut_year(xlsx_path: Path, fy_label: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """Extract Supply & Use metrics for Manufacture of Transport and electronic inputs."""
    sheets = _parse_xlsx_sheets(xlsx_path)
    supply_sheet_name = f"Supply Table {fy_label}"
    use_sheet_name = f"Use Table {fy_label}"
    supply_rows = sheets[supply_sheet_name]
    use_rows = sheets[use_sheet_name]

    use_headers = use_rows[1]
    supply_headers = supply_rows[1]

    def find_col(headers: List[str], exact_or_sub: str) -> int:
        for i, h in enumerate(headers):
            if h.strip() == exact_or_sub:
                return i
        for i, h in enumerate(headers):
            if exact_or_sub.lower() in h.strip().lower():
                return i
        raise KeyError(f"Column '{exact_or_sub}' not found in headers")

    ae_use_col = find_col(use_headers, "Manufacture of Transport")
    ic_total_col = find_col(use_headers, "Intermediate Consumption")
    use_total_col = find_col(use_headers, "Total Use at PP")

    ae_supply_col = find_col(supply_headers, "Manufacture of Transport")
    imp_supply_col = find_col(supply_headers, "Imports")

    # Locate Total Use, GVA, Output rows
    total_auto_ic = None
    total_auto_gva = None
    for row in use_rows[2:]:
        label = row[1].strip()
        if label == "Total Use":
            total_auto_ic = _num_or_none(row[ae_use_col])
        elif label.startswith("GVA (by Production Approach)"):
            total_auto_gva = _num_or_none(row[ae_use_col])

    total_auto_output = None
    for row in supply_rows[2:]:
        if row[1].strip() == "Total Output":
            total_auto_output = _num_or_none(row[ae_supply_col])

    target_products = [
        (109, "Electrical industrial machinery", "PROXY_BROAD_ELECTRICAL", "Includes industrial electrical machinery, motors, generators, switchgear; not isolated to ICs."),
        (110, "Electrical cables, wires", "PROXY_HARNESS_RELATED", "Includes insulated cables/wiring; relevant to automotive wiring harnesses, not semiconductors."),
        (111, "Batteries", "PROXY_ENERGY_STORAGE", "Includes batteries/accumulators; not HS 8542/8541 semiconductors."),
        (112, "Electrical appliances", "PROXY_ELECTRICAL_EQUIPMENT", "Includes electrical apparatus/appliances; broad electrical equipment."),
        (113, "Communication equipment", "PROXY_TELECOM_ELECTRONICS", "Communication equipment; zero/blank recorded for Manufacture of Transport in Use Table."),
        (114, "Other electrical machinery", "PROXY_NEAREST_ELECTRONIC_COMPONENTS", "Supplied heavily by 'Manufacture of electronic component, consumer electronics, magnetic and optical media' (Supply Col Y), plus electrical machinery; nearest broad SUT proxy for automotive electronic/electrical components, NOT exclusive to HS 8542/8541."),
        (115, "Electronic equipment including T.V", "PROXY_ELECTRONIC_ASSEMBLIES", "Includes electronic assemblies/audio-video/infotainment-adjacent equipment; NOT exclusive to HS 8542/8541."),
        (116, "Medical precision, optical instrument", "PROXY_PRECISION_SENSORS_OPTICAL", "Includes precision, optical, measuring, and sensor-adjacent instruments; broad category."),
    ]

    supply_by_sl: Dict[int, List[str]] = {}
    for row in supply_rows[2:]:
        sl = _num_or_none(row[0])
        if sl is not None:
            supply_by_sl[int(sl)] = row

    use_by_sl: Dict[int, List[str]] = {}
    for row in use_rows[2:]:
        sl = _num_or_none(row[0])
        if sl is not None:
            use_by_sl[int(sl)] = row

    extracted_rows: List[Dict[str, Any]] = []
    for sl_no, prod_name, mapping_tier, note in target_products:
        u_row = use_by_sl[sl_no]
        s_row = supply_by_sl[sl_no]
        auto_cons = _num_or_none(u_row[ae_use_col])
        tot_ic = _num_or_none(u_row[ic_total_col])
        tot_use = _num_or_none(u_row[use_total_col])
        prod_imports = _num_or_none(s_row[imp_supply_col])

        input_share_pct = (
            round((auto_cons / tot_ic) * 100.0, 4)
            if (auto_cons is not None and tot_ic and tot_ic > 0)
            else None
        )
        input_intensity_pct = (
            round((auto_cons / total_auto_ic) * 100.0, 4)
            if (auto_cons is not None and total_auto_ic and total_auto_ic > 0)
            else None
        )

        extracted_rows.append(
            {
                "financial_year": fy_label,
                "sut_sheet_use": use_sheet_name,
                "sut_sheet_supply": supply_sheet_name,
                "sut_sl_no": sl_no,
                "sut_product_category": prod_name,
                "automotive_industry_category": "Manufacture of Transport",
                "mapping_tier": mapping_tier,
                "automotive_consumption_inr_cr": auto_cons,
                "total_product_ic_inr_cr": tot_ic,
                "total_product_use_pp_inr_cr": tot_use,
                "total_automotive_ic_inr_cr": total_auto_ic,
                "automotive_input_share_pct": input_share_pct,
                "automotive_input_intensity_pct": input_intensity_pct,
                "product_imports_inr_cr": prod_imports,
                "evidence_status": "OFFICIAL" if auto_cons is not None else "UNAVAILABLE",
                "calculation_status": (
                    "CALCULATED_FROM_OFFICIAL_SUT"
                    if input_share_pct is not None
                    else "NOT_CALCULABLE_WITH_AVAILABLE_DATA"
                ),
                "limitations": (
                    f"{note} Industry column 'Manufacture of Transport' aggregates Motor vehicles, "
                    "Motor cycles & scooters, Bicycles, Rail, Ships, and Aircraft."
                ),
            }
        )

    year_meta = {
        "financial_year": fy_label,
        "industry_column": "Manufacture of Transport",
        "total_output_inr_cr": total_auto_output,
        "total_intermediate_consumption_inr_cr": total_auto_ic,
        "total_gva_inr_cr": total_auto_gva,
    }
    return year_meta, extracted_rows


def build_source_inventory() -> Dict[str, Any]:
    now_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    specs = [
        {
            "source_id": "MOSPI_SUT_2022_23",
            "filename": "Supply_Use_table_2022-23_(1).xlsx",
            "actual_path": str(SUT_2022_23_XLSX),
            "publisher": "Ministry of Statistics and Programme Implementation (MoSPI), National Accounts Division",
            "publication_date": "2026-05-15",
            "reference_period": "FY 2022-23",
            "file_format": "XLSX",
            "intended_analytical_use": "Official 155x67 Supply and Use Tables for intermediate consumption and Transport industry inputs",
        },
        {
            "source_id": "MOSPI_SUT_2023_24",
            "filename": "Supply_Use_table_2023-24_(1).xlsx",
            "actual_path": str(SUT_2023_24_XLSX),
            "publisher": "Ministry of Statistics and Programme Implementation (MoSPI), National Accounts Division",
            "publication_date": "2026-05-15",
            "reference_period": "FY 2023-24",
            "file_format": "XLSX",
            "intended_analytical_use": "Official 155x67 Supply and Use Tables for year-wise comparison of Transport industry inputs",
        },
        {
            "source_id": "MOSPI_SUT_NOTE",
            "filename": "Note_Supply_Use_Tables_2022-23,2023-24_(1).pdf",
            "actual_path": str(USER_UPLOADED_DIR / "media_1796836851055_dfab71bf.pdf"),
            "publisher": "Ministry of Statistics and Programme Implementation (MoSPI), National Accounts Division",
            "publication_date": "2026-05-15",
            "reference_period": "FY 2022-23 & FY 2023-24 (2022-23 base)",
            "file_format": "PDF",
            "intended_analytical_use": "SUT methodology, NIC 2008 / NPCMS 2011 / ITC-HS concordance, and GDP reconciliation",
        },
        {
            "source_id": "EY_SEMICON_2_0",
            "filename": "ey-semicon-india-2-0-from-capacity-creation-to-ecosystem-leadership.pdf",
            "actual_path": str(USER_UPLOADED_DIR / "media_1796836815966_27c7a0bf.pdf"),
            "publisher": "EY India & India Electronics and Semiconductor Association (IESA)",
            "publication_date": "2026-09",
            "reference_period": "2021-2035 (End-use share: 2025)",
            "file_format": "PDF",
            "intended_analytical_use": "Indicative Indian (16%) and Global (10%-13%) automotive semiconductor demand-share benchmarks",
        },
        {
            "source_id": "ICRA_COMPENDIUM_JUN2026",
            "filename": "CR-FY2027-June_26-Cross_Sector-Research_Compendium.pdf",
            "actual_path": str(USER_UPLOADED_DIR / "media_1796836798320_e42628c2.pdf"),
            "publisher": "ICRA Limited",
            "publication_date": "2026-06",
            "reference_period": "FY2026E - FY2030P",
            "file_format": "PDF",
            "intended_analytical_use": "Automotive electrics & electronics (E&E) component market share (12% in FY26E, 14-16% in FY30P) and West Asia impact",
        },
        {
            "source_id": "PIB_MAKE_IN_INDIA_AUTO",
            "filename": "IMPACT_OF_'MAKE_IN_INDIA'_ON_AUTOMOBILE_INDUSTRY.pdf",
            "actual_path": str(USER_UPLOADED_DIR / "media_1796836824911_c3ea68f2.pdf"),
            "publisher": "Ministry of Heavy Industries / Press Information Bureau (PIB Delhi, PRID 2224549)",
            "publication_date": "2026-02-06",
            "reference_period": "FY 2020-21 to FY 2024-25",
            "file_format": "PDF",
            "intended_analytical_use": "Official SIAM-sourced vehicle production (PV, CV, 3W, 2W), EV registration shares, and ACMA auto-component exports",
        },
        {
            "source_id": "ACMA_PRESS_RELEASE_FY25",
            "filename": "Press_Release_FY25.pdf",
            "actual_path": str(USER_UPLOADED_DIR / "media_1796836834415_68c89b80.pdf"),
            "publisher": "Automotive Component Manufacturers Association of India (ACMA)",
            "publication_date": "2025-07-08",
            "reference_period": "FY 2024-25",
            "file_format": "PDF",
            "intended_analytical_use": "Indian auto component turnover (Rs. 6.73 lakh Cr / USD 80.2B), domestic OEM sales (Rs. 5.70 lakh Cr), exports & imports",
        },
        {
            "source_id": "SIAM_2021_BACKTEST",
            "filename": "siam_backtest_results.json",
            "actual_path": str(SIAM_BACKTEST_PATH),
            "publisher": "CounterVerse Historical Validation (citing SIAM Aug-Oct 2021 Press Releases)",
            "publication_date": "2026-10-03",
            "reference_period": "Sep 2021",
            "file_format": "JSON",
            "intended_analytical_use": "Preserved historical chip-shortage validation (-37.46% PV drop vs -28.24% mean / -41.24% P95)",
        },
        {
            "source_id": "TRADESTAT_ANNUAL_IMPORTS",
            "filename": "annual_imports.csv",
            "actual_path": str(TRADESTAT_PROCESSED_DIR / "annual_imports.csv"),
            "publisher": "DGCI&S / Department of Commerce TRADESTAT EIDB (processed)",
            "publication_date": "2026-12-09",
            "reference_period": "FY 2021-22 to FY 2025-26",
            "file_format": "CSV",
            "intended_analytical_use": "India total imports for HS 8542, HS 8541, HS 8112",
        },
        {
            "source_id": "TRADESTAT_COUNTRY_IMPORTS",
            "filename": "annual_country_imports.csv",
            "actual_path": str(TRADESTAT_PROCESSED_DIR / "annual_country_imports.csv"),
            "publisher": "DGCI&S / Department of Commerce TRADESTAT EIDB (processed)",
            "publication_date": "2026-12-09",
            "reference_period": "FY 2021-22 to FY 2025-26",
            "file_format": "CSV",
            "intended_analytical_use": "China-origin imports and shares for HS 8542, HS 8541, HS 8112",
        },
    ]

    sources_out = []
    for s in specs:
        p = Path(s["actual_path"])
        exists = p.exists()
        sources_out.append(
            {
                **s,
                "file_size_bytes": p.stat().st_size if exists else None,
                "file_hash_sha256": _sha256_file(p),
                "availability_status": "AVAILABLE" if exists else "NOT_AVAILABLE",
                "extraction_status": "EXTRACTED" if exists else "NOT_AVAILABLE",
                "inventoried_at_utc": now_utc,
            }
        )

    return {
        "layer": "automotive_end_use_intelligence",
        "generated_at_utc": now_utc,
        "sources": sources_out,
    }


def build_source_register(sut_rows: List[Dict[str, Any]], sut_meta: Dict[str, Any]) -> Dict[str, Any]:
    records: List[Dict[str, Any]] = []

    def add(
        source_id: str,
        source_name: str,
        publisher: str,
        pub_date: str,
        ref_period: str,
        page_or_sheet: str,
        table_name: str,
        metric_name: str,
        orig_val: Any,
        orig_unit: str,
        norm_val: Any,
        norm_unit: str,
        method: str,
        confidence: str,
        limitations: str,
        status: str,
    ) -> None:
        records.append(
            {
                "source_id": source_id,
                "source_name": source_name,
                "publisher": publisher,
                "publication_date": pub_date,
                "reference_period": ref_period,
                "page_number_or_sheet": page_or_sheet,
                "table_name": table_name,
                "metric_name": metric_name,
                "original_value": orig_val,
                "original_unit": orig_unit,
                "normalized_value": norm_val,
                "normalized_unit": norm_unit,
                "extraction_method": method,
                "confidence": confidence,
                "limitations": limitations,
                "verification_status": status,
            }
        )

    # MoSPI SUT rows
    for r in sut_rows:
        sid = "MOSPI_SUT_2022_23" if r["financial_year"] == "2022-23" else "MOSPI_SUT_2023_24"
        if r["automotive_consumption_inr_cr"] is not None:
            add(
                sid,
                f"MoSPI Supply and Use Table {r['financial_year']}",
                "MoSPI National Accounts Division",
                "2026-05-15",
                f"FY {r['financial_year']}",
                r["sut_sheet_use"],
                "Use Table at Current Prices",
                f"Manufacture of Transport consumption of {r['sut_product_category']}",
                r["automotive_consumption_inr_cr"],
                "INR Crore",
                r["automotive_consumption_inr_cr"],
                "INR Crore",
                "Direct XLSX XML cell extraction (Column AE 'Manufacture of Transport')",
                "HIGH",
                r["limitations"],
                "OFFICIAL",
            )
            add(
                sid,
                f"MoSPI Supply and Use Table {r['financial_year']}",
                "MoSPI National Accounts Division",
                "2026-05-15",
                f"FY {r['financial_year']}",
                r["sut_sheet_use"],
                "Use Table at Current Prices",
                f"Transport Industry Input Share of {r['sut_product_category']}",
                r["automotive_input_share_pct"],
                "Percent (%)",
                r["automotive_input_share_pct"],
                "Percent (%)",
                "Derived from official SUT Use Table: Transport Consumption / Total Product IC * 100",
                "MEDIUM",
                r["limitations"],
                "PROXY",
            )

    # EY Semicon India 2.0 benchmarks
    add(
        "EY_SEMICON_2_0",
        "Semicon India 2.0: From capacity creation to ecosystem leadership",
        "EY India & IESA",
        "2026-09",
        "2025",
        "Page 25",
        "Indian semiconductor market share by end-user (2025)",
        "Automotive share of Indian semiconductor market",
        16,
        "Percent (%)",
        16.0,
        "Percent (%)",
        "PDF chart and text extraction (citing Report 2034, footnote 69)",
        "MEDIUM",
        "Measures total Indian semiconductor market share by end-user, NOT HS 8542 import share or China-origin import share.",
        "SOURCE_BASED_ESTIMATE",
    )
    add(
        "EY_SEMICON_2_0",
        "Semicon India 2.0: From capacity creation to ecosystem leadership",
        "EY India & IESA",
        "2026-09",
        "2025",
        "Page 38",
        "Global demand share (SIA Factbook 2025)",
        "Automotive share of global semiconductor demand (chart / text)",
        "10% (chart) / ~13% (text)",
        "Percent (%)",
        10.0,
        "Percent (%)",
        "PDF chart extraction (Page 38 pie chart shows 10%, accompanying bullet says ~13%)",
        "MEDIUM",
        "Global demand benchmark from SIA 2025; not India import share.",
        "SOURCE_BASED_ESTIMATE",
    )
    add(
        "EY_SEMICON_2_0",
        "Semicon India 2.0: From capacity creation to ecosystem leadership",
        "EY India & IESA",
        "2026-09",
        "2026",
        "Page 25",
        "India's demand for semiconductors",
        "Indian semiconductor market size (2026)",
        64,
        "USD Billion",
        64.0,
        "USD Billion",
        "PDF text extraction (citing NITI Aayog)",
        "MEDIUM",
        "Broad domestic market valuation across all end-user sectors.",
        "SOURCE_BASED_ESTIMATE",
    )
    add(
        "EY_SEMICON_2_0",
        "Semicon India 2.0: From capacity creation to ecosystem leadership",
        "EY India & IESA",
        "2026-09",
        "FY25",
        "Page 26",
        "India's import of semiconductor products",
        "India total semiconductor product imports (FY25)",
        30.3,
        "USD Billion",
        30.3,
        "USD Billion",
        "PDF chart and text extraction",
        "MEDIUM",
        "Aggregate semiconductor imports across all origins and HS headings.",
        "SOURCE_BASED_ESTIMATE",
    )
    add(
        "EY_SEMICON_2_0",
        "Semicon India 2.0: From capacity creation to ecosystem leadership",
        "EY India & IESA",
        "2026-09",
        "2026",
        "Page 43",
        "Key bottlenecks — critical raw materials",
        "China share of global primary gallium production",
        99,
        "Percent (%)",
        99.0,
        "Percent (%)",
        "PDF text extraction",
        "MEDIUM",
        "Global primary production share; does not provide India HS 8112 Gallium/Germanium import split.",
        "SOURCE_BASED_ESTIMATE",
    )

    # ICRA June 2026 Compendium
    add(
        "ICRA_COMPENDIUM_JUN2026",
        "ICRA Monthly Research Compendium (June 2026)",
        "ICRA Limited",
        "2026-06",
        "FY2026E",
        "Page 5",
        "Auto Component: Silicon on Wheels",
        "E&E share in overall Indian auto component market (FY2026E)",
        12,
        "Percent (%)",
        12.0,
        "Percent (%)",
        "PDF exhibit & text extraction (Source: ACMA, ICRA Research)",
        "MEDIUM",
        "Covers electrics & electronics (sensors, ECUs, power electronics, wiring harnesses), broader than semiconductors alone.",
        "SOURCE_BASED_ESTIMATE",
    )
    add(
        "ICRA_COMPENDIUM_JUN2026",
        "ICRA Monthly Research Compendium (June 2026)",
        "ICRA Limited",
        "2026-06",
        "FY2030P",
        "Page 5",
        "Auto Component: Silicon on Wheels",
        "Projected E&E share in Indian auto component market (FY2030P)",
        "14-16",
        "Percent (%)",
        15.0,
        "Percent (%)",
        "PDF exhibit extraction (midpoint 15.0% of reported 14-16% range)",
        "LOW",
        "Projection for FY2030P; includes wiring harnesses and power electronics.",
        "SOURCE_BASED_ESTIMATE",
    )

    # PIB Make in India Auto
    pv_prod = [("2020-21", 3062), ("2021-22", 3651), ("2022-23", 4587), ("2023-24", 4902), ("2024-25", 5061)]
    for fy, val in pv_prod:
        add(
            "PIB_MAKE_IN_INDIA_AUTO",
            "IMPACT OF 'MAKE IN INDIA' ON AUTOMOBILE INDUSTRY",
            "Ministry of Heavy Industries / PIB (citing SIAM)",
            "2026-02-06",
            f"FY {fy}",
            "Page 1",
            "Category-wise automobile production (Nos. in '000)",
            f"Passenger Vehicles production ({fy})",
            val,
            "Thousand Units",
            float(val),
            "Thousand Units",
            "PDF table extraction",
            "HIGH",
            "Vehicle production volume; cannot be equated directly to semiconductor import tonnage/value.",
            "OFFICIAL",
        )

    # ACMA FY25
    add(
        "ACMA_PRESS_RELEASE_FY25",
        "ACMA Industry Performance Review FY 2024-25",
        "ACMA",
        "2025-07-08",
        "FY 2024-25",
        "Page 1-2",
        "Key findings of the ACMA Industry Performance Review",
        "Indian auto component industry turnover (FY25)",
        6.73,
        "INR Lakh Crore",
        673000.0,
        "INR Crore",
        "PDF text extraction (1 lakh crore = 100,000 crore)",
        "HIGH",
        "Excludes tyres, batteries, paints, consumables; covers all auto components, not semiconductors alone.",
        "OFFICIAL",
    )
    add(
        "ACMA_PRESS_RELEASE_FY25",
        "ACMA Industry Performance Review FY 2024-25",
        "ACMA",
        "2025-07-08",
        "FY 2024-25",
        "Page 1-2",
        "Key findings of the ACMA Industry Performance Review",
        "Auto component supplies to domestic OEMs (FY25)",
        5.70,
        "INR Lakh Crore",
        570000.0,
        "INR Crore",
        "PDF text extraction",
        "HIGH",
        "Includes EV components excluding batteries.",
        "OFFICIAL",
    )

    return {
        "layer": "automotive_end_use_intelligence",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "record_count": len(records),
        "records": records,
    }


def _build_benchmarks_csv() -> List[Dict[str, Any]]:
    return [
        {
            "metric_id": "EY_INDIA_AUTO_SEMI_SHARE_2025",
            "metric_name": "Automotive share of Indian semiconductor market",
            "value": 16.0,
            "unit": "Percent (%)",
            "geography": "India",
            "reference_period": "2025",
            "market_definition": "Indian semiconductor market revenue/demand by end-user sector",
            "semiconductor_category": "All semiconductors",
            "source_id": "EY_SEMICON_2_0",
            "page_number": "25",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Not an HS 8542 customs import share or China-origin allocation factor.",
        },
        {
            "metric_id": "EY_GLOBAL_AUTO_SEMI_SHARE_2025",
            "metric_name": "Automotive share of global semiconductor demand (SIA chart)",
            "value": 10.0,
            "unit": "Percent (%)",
            "geography": "Global",
            "reference_period": "2025",
            "market_definition": "Global semiconductor demand share by end-user (SIA Factbook 2025)",
            "semiconductor_category": "All semiconductors",
            "source_id": "EY_SEMICON_2_0",
            "page_number": "38",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Page 38 pie chart shows 10% while accompanying bullet cites ~13%.",
        },
        {
            "metric_id": "EY_INDIA_SEMI_MARKET_2026",
            "metric_name": "Indian domestic semiconductor market size",
            "value": 64.0,
            "unit": "USD Billion",
            "geography": "India",
            "reference_period": "2026",
            "market_definition": "Total Indian semiconductor market valuation across all sectors",
            "semiconductor_category": "All semiconductors",
            "source_id": "EY_SEMICON_2_0",
            "page_number": "25",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Cross-sector market valuation; automotive is a subset.",
        },
        {
            "metric_id": "EY_INDIA_SEMI_IMPORTS_FY25",
            "metric_name": "India total semiconductor product imports",
            "value": 30.3,
            "unit": "USD Billion",
            "geography": "India",
            "reference_period": "FY 2024-25",
            "market_definition": "India aggregate semiconductor product imports (all origins)",
            "semiconductor_category": "Semiconductor products",
            "source_id": "EY_SEMICON_2_0",
            "page_number": "26",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Aggregate import figure; not separated by HS 8542/8541 or automotive use.",
        },
        {
            "metric_id": "EY_CHINA_PRIMARY_GALLIUM_SHARE",
            "metric_name": "China share of global primary gallium production",
            "value": 99.0,
            "unit": "Percent (%)",
            "geography": "China / Global",
            "reference_period": "2026 report",
            "market_definition": "Share of global primary gallium production",
            "semiconductor_category": "Critical raw material (Gallium)",
            "source_id": "EY_SEMICON_2_0",
            "page_number": "43",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Upstream global concentration; cannot isolate Gallium inside India HS 8112 imports.",
        },
        {
            "metric_id": "ICRA_AUTO_EE_SHARE_FY26E",
            "metric_name": "Electrics & electronics share of Indian auto component market",
            "value": 12.0,
            "unit": "Percent (%)",
            "geography": "India",
            "reference_period": "FY2026E",
            "market_definition": "Share of E&E components in overall Indian auto component market",
            "semiconductor_category": "Automotive electrics & electronics (broader than ICs)",
            "source_id": "ICRA_COMPENDIUM_JUN2026",
            "page_number": "5",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "MEDIUM",
            "limitations": "Includes wiring harnesses, sensors, control units, and power electronics.",
        },
        {
            "metric_id": "ICRA_AUTO_EE_SHARE_FY30P_MID",
            "metric_name": "Projected E&E share of Indian auto component market (14-16% midpoint)",
            "value": 15.0,
            "unit": "Percent (%)",
            "geography": "India",
            "reference_period": "FY2030P",
            "market_definition": "Projected share of E&E components in overall Indian auto component market",
            "semiconductor_category": "Automotive electrics & electronics (broader than ICs)",
            "source_id": "ICRA_COMPENDIUM_JUN2026",
            "page_number": "5",
            "evidence_status": "SOURCE_BASED_ESTIMATE",
            "confidence": "LOW",
            "limitations": "Reported range is 14-16% (USD 17-18B); midpoint used for numeric tabulation.",
        },
    ]


def _build_production_csv() -> List[Dict[str, Any]]:
    # Verified verbatim from PIB Release ID 2224549 (Page 1 & Page 2), units in '000
    data = [
        ("2020-21", "Passenger Vehicles", 3062, None, 404),
        ("2021-22", "Passenger Vehicles", 3651, None, 578),
        ("2022-23", "Passenger Vehicles", 4587, None, 663),
        ("2023-24", "Passenger Vehicles", 4902, None, 672),
        ("2024-25", "Passenger Vehicles", 5061, None, 770),
        ("2020-21", "Commercial Vehicles", 625, None, 50),
        ("2021-22", "Commercial Vehicles", 806, None, 92),
        ("2022-23", "Commercial Vehicles", 1036, None, 79),
        ("2023-24", "Commercial Vehicles", 1068, None, 66),
        ("2024-25", "Commercial Vehicles", 1033, None, 80),
        ("2020-21", "Three Wheelers", 615, None, 393),
        ("2021-22", "Three Wheelers", 759, None, 500),
        ("2022-23", "Three Wheelers", 856, None, 366),
        ("2023-24", "Three Wheelers", 996, None, 300),
        ("2024-25", "Three Wheelers", 1050, None, 306),
        ("2020-21", "Two Wheelers", 18350, None, 3283),
        ("2021-22", "Two Wheelers", 17821, None, 4443),
        ("2022-23", "Two Wheelers", 19459, None, 3652),
        ("2023-24", "Two Wheelers", 21469, None, 3458),
        ("2024-25", "Two Wheelers", 23884, None, 4198),
    ]
    rows = []
    for fy, cat, prod, sales, exp in data:
        rows.append(
            {
                "period": fy,
                "vehicle_category": cat,
                "production_units": prod,
                "sales_units": sales,
                "exports_units": exp,
                "source_id": "PIB_MAKE_IN_INDIA_AUTO",
                "reference_period": f"FY {fy} (Nos. in '000)",
                "evidence_status": "OFFICIAL",
                "notes": "Production from SIAM via PIB PRID 2224549 (p.1); Exports from Ministry of Commerce Database (p.2). Domestic sales not reported in this release.",
            }
        )
    return rows


def _write_csv(path: Path, fieldnames: List[str], rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})


def main() -> None:
    AUTO_END_USE_DIR.mkdir(parents=True, exist_ok=True)
    AUTO_PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    AUTO_VALIDATION_DIR.mkdir(parents=True, exist_ok=True)

    # Phase 1: Source Inventory
    inventory = build_source_inventory()
    (AUTO_END_USE_DIR / "source_inventory.json").write_text(
        json.dumps(inventory, indent=2), encoding="utf-8"
    )

    # Phase 3: MoSPI SUT 2022-23 & 2023-24 extraction
    meta_22_23, sut_22_23 = _extract_sut_year(SUT_2022_23_XLSX, "2022-23")
    meta_23_24, sut_23_24 = _extract_sut_year(SUT_2023_24_XLSX, "2023-24")
    all_sut_rows = sut_22_23 + sut_23_24
    sut_meta = {"2022-23": meta_22_23, "2023-24": meta_23_24}

    _write_csv(
        AUTO_PROCESSED_DIR / "mospi_sut_industry_inputs.csv",
        [
            "financial_year",
            "sut_sheet_use",
            "sut_sheet_supply",
            "sut_sl_no",
            "sut_product_category",
            "automotive_industry_category",
            "mapping_tier",
            "automotive_consumption_inr_cr",
            "total_product_ic_inr_cr",
            "total_product_use_pp_inr_cr",
            "total_automotive_ic_inr_cr",
            "automotive_input_share_pct",
            "automotive_input_intensity_pct",
            "product_imports_inr_cr",
            "evidence_status",
            "calculation_status",
            "limitations",
        ],
        all_sut_rows,
    )

    sut_mapping_rows = [
        {
            "hs_code": "8542",
            "hs_description": "Electronic Integrated Circuits and Micro-Assemblies",
            "nearest_sut_product": "Other electrical machinery (Sl. No. 114) / Electronic equipment including T.V (Sl. No. 115)",
            "sut_industry": "Manufacture of Transport (Col AE)",
            "mapping_type": "BROAD_PROXY_ONLY",
            "limitations": "SUT NPCMS 2011 does not isolate HS 8542. Supply Table Col Y (Manufacture of electronic component...) supplies Sl. No. 114 and 115 alongside electrical machinery.",
        },
        {
            "hs_code": "8541",
            "hs_description": "Semiconductor Devices (Diodes, Transistors, Photosensitive/LED, Piezo)",
            "nearest_sut_product": "Other electrical machinery (Sl. No. 114) / Electrical appliances (Sl. No. 112)",
            "sut_industry": "Manufacture of Transport (Col AE)",
            "mapping_type": "BROAD_PROXY_ONLY",
            "limitations": "SUT NPCMS 2011 does not isolate HS 8541 discrete semiconductors or solar/LED devices.",
        },
        {
            "hs_code": "8112",
            "hs_description": "Broad Metal Heading (Gallium/Germanium not isolated)",
            "nearest_sut_product": "Non ferrous basic metals (including alloys) (Sl. No. 101)",
            "sut_industry": "Manufacture of Transport (Col AE)",
            "mapping_type": "UNAVAILABLE_BROAD_HEADING",
            "limitations": "GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE; neither TRADESTAT HS 8112 nor SUT Sl. No. 101 isolates Gallium/Germanium.",
        },
    ]
    _write_csv(
        AUTO_PROCESSED_DIR / "mospi_sut_product_industry_mapping.csv",
        [
            "hs_code",
            "hs_description",
            "nearest_sut_product",
            "sut_industry",
            "mapping_type",
            "limitations",
        ],
        sut_mapping_rows,
    )

    sut_analysis = {
        "layer": "automotive_end_use_intelligence",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "sut_dimensions": "155 products x 67 industries (2022-23 base)",
        "transport_industry_summary": sut_meta,
        "nearest_electronic_proxy_sl_114": {
            r["financial_year"]: {
                "product": r["sut_product_category"],
                "automotive_consumption_inr_cr": r["automotive_consumption_inr_cr"],
                "total_product_ic_inr_cr": r["total_product_ic_inr_cr"],
                "automotive_input_share_pct": r["automotive_input_share_pct"],
                "automotive_input_intensity_pct": r["automotive_input_intensity_pct"],
                "product_imports_inr_cr": r["product_imports_inr_cr"],
            }
            for r in all_sut_rows
            if r["sut_sl_no"] == 114
        },
        "classification_limitations": [
            "Manufacture of Transport combines Motor vehicles, Motor cycles & scooters, Bicycles, Rail, Ships, and Aircraft.",
            "SUT product classification (NPCMS 2011) does not isolate HS 8542, HS 8541, or Gallium/Germanium (HS 8112).",
            "Automotive Industry Intermediate Input Share (%) and Automotive Input Intensity (%) are distinct non-interchangeable ratios.",
        ],
    }
    (AUTO_PROCESSED_DIR / "mospi_sut_analysis.json").write_text(
        json.dumps(sut_analysis, indent=2), encoding="utf-8"
    )

    # Phase 2: Evidence Register
    register = build_source_register(all_sut_rows, sut_meta)
    (AUTO_END_USE_DIR / "source_register.json").write_text(
        json.dumps(register, indent=2), encoding="utf-8"
    )

    # Phase 4: Semiconductor Benchmarks
    benchmarks = _build_benchmarks_csv()
    _write_csv(
        AUTO_PROCESSED_DIR / "semiconductor_automotive_benchmarks.csv",
        [
            "metric_id",
            "metric_name",
            "value",
            "unit",
            "geography",
            "reference_period",
            "market_definition",
            "semiconductor_category",
            "source_id",
            "page_number",
            "evidence_status",
            "confidence",
            "limitations",
        ],
        benchmarks,
    )

    # Phase 5: Automotive Industry Production
    production = _build_production_csv()
    _write_csv(
        AUTO_PROCESSED_DIR / "automotive_industry_production.csv",
        [
            "period",
            "vehicle_category",
            "production_units",
            "sales_units",
            "exports_units",
            "source_id",
            "reference_period",
            "evidence_status",
            "notes",
        ],
        production,
    )

    # Phase 6 & 7: Connect with TRADESTAT
    with (TRADESTAT_PROCESSED_DIR / "annual_imports.csv").open("r", encoding="utf-8", newline="") as fh:
        annual_rows = {(str(r["hs_code"]), str(r["financial_year"])): r for r in csv.DictReader(fh)}
    with (TRADESTAT_PROCESSED_DIR / "annual_country_imports.csv").open("r", encoding="utf-8", newline="") as fh:
        country_rows = {(str(r["hs_code"]), str(r["financial_year"])): r for r in csv.DictReader(fh)}

    sut_114_by_fy = {r["financial_year"]: r for r in all_sut_rows if r["sut_sl_no"] == 114}
    pv_by_fy = {r["period"]: r["production_units"] for r in production if r["vehicle_category"] == "Passenger Vehicles"}

    feed_rows: List[Dict[str, Any]] = []
    reconciliation_rows: List[Dict[str, Any]] = []
    today_str = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

    for hs in VALID_HS_CODES:
        for fy in VALID_FINANCIAL_YEARS:
            a_row = annual_rows.get((hs, fy))
            c_row = country_rows.get((hs, fy))
            if not c_row:
                continue

            india_from_annual = float(a_row["import_value_inr_crore"]) if a_row else None
            india_from_country = float(c_row["india_commodity_total_inr_crore"])
            india_total = india_from_annual if india_from_annual is not None else india_from_country
            china_val = float(c_row["import_value_inr_crore"])
            china_share = float(c_row["china_share_pct"])

            if india_from_annual is None:
                rec_status = "KNOWN_SOURCE_SCOPE_DIFFERENCE"
                rec_note = "annual_imports.csv omits 8541 2025-26; India total sourced from annual_country_imports.csv."
            elif abs(india_from_annual - india_from_country) < 0.05:
                rec_status = "MATCH"
                rec_note = "Exact match between annual_imports.csv and annual_country_imports.csv."
            else:
                rec_status = "MISMATCH"
                rec_note = f"Diff: {india_from_annual - india_from_country}"

            reconciliation_rows.append(
                {
                    "financial_year": fy,
                    "hs_code": hs,
                    "annual_imports_india_inr_cr": india_from_annual,
                    "country_imports_india_inr_cr": india_from_country,
                    "china_imports_inr_cr": china_val,
                    "reconciliation_status": rec_status,
                    "notes": rec_note,
                }
            )

            sut_ref = sut_114_by_fy.get(fy)
            if hs == "8112":
                sut_cat = "Non ferrous basic metals (Sl. No. 101) — broad heading"
                reason_code = "HS8112_ELEMENT_SPECIFIC_VALUE_UNAVAILABLE;CHINA_ORIGIN_END_USE_UNAVAILABLE"
                mapping_method = "UNAVAILABLE_4_DIGIT_HS8112_HEADING"
                mapping_confidence = "NOT_ASSESSED"
                nat_bench_pct = None
                nat_proxy_pct = None
                limitations = (
                    "GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE; "
                    "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE; "
                    "HS 8112 is a broad metal heading and must not be treated as pure Gallium/Germanium."
                )
            elif hs == "8541":
                sut_cat = sut_ref["sut_product_category"] if sut_ref else "Other electrical machinery (Sl. No. 114, SUT 2022-24 only)"
                reason_code = "HS_TO_INDUSTRY_MAPPING_UNSUPPORTED;CHINA_ORIGIN_END_USE_UNAVAILABLE"
                mapping_method = "SUT_SL_114_CONTEXTUAL_PROXY_ONLY" if sut_ref else "UNAVAILABLE_NO_HS8541_END_USE_SURVEY"
                mapping_confidence = "LOW_PROXY_CONTEXT" if sut_ref else "NOT_ASSESSED"
                nat_bench_pct = None
                nat_proxy_pct = round(float(sut_ref["automotive_input_share_pct"]), 4) if sut_ref else None
                limitations = (
                    "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE; "
                    "Do not copy HS 8542 16% benchmark into HS 8541; "
                    "Imports != domestic consumption; SUT Sl. No. 114 is a broad electrical/electronic proxy."
                )
            else:
                sut_cat = sut_ref["sut_product_category"] if sut_ref else "Other electrical machinery (Sl. No. 114, SUT 2022-24 only)"
                reason_code = "CHINA_ORIGIN_END_USE_UNAVAILABLE"
                mapping_method = "NATIONAL_BENCHMARK_AND_SUT_PROXY_ONLY" if sut_ref else "NATIONAL_BENCHMARK_ONLY_NO_CHINA_ORIGIN"
                mapping_confidence = "LOW_PROXY_CONTEXT" if sut_ref else "NOT_ASSESSED"
                nat_bench_pct = 16.0
                nat_proxy_pct = round(float(sut_ref["automotive_input_share_pct"]), 4) if sut_ref else None
                limitations = (
                    "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE; "
                    "EY 16% Indian automotive semiconductor share (2025) is a general market benchmark, not an HS 8542 China-origin import allocation factor; "
                    "Imports != domestic consumption."
                )

            pv_val = pv_by_fy.get(fy)
            siam_ref = (
                f"SIAM FY {fy} PV Production: {pv_val:,}k units (PIB PRID 2224549); Historical 2021 backtest: -37.46% Sep 2021"
                if pv_val is not None
                else "SIAM 2021 backtest (-37.46% Sep 2021 PV drop); FY 2025-26 PV production not in PIB PRID 2224549"
            )
            src_ids_str = "TRADESTAT_COUNTRY_IMPORTS;MOSPI_SUT;EY_SEMICON_2_0;PIB_MAKE_IN_INDIA_AUTO;SIAM_2021_BACKTEST"

            feed_rows.append(
                {
                    "financial_year": fy,
                    "hs_code": hs,
                    "commodity_description": c_row["hs_description"],
                    "country_of_origin": "China",
                    "india_total_imports_inr_cr": round(india_total, 2),
                    "china_imports_inr_cr": round(china_val, 2),
                    "china_import_share_pct": round(china_share, 2),
                    "sut_product_category": sut_cat,
                    "automotive_industry_category": "Manufacture of Transport",
                    "automotive_end_use_share_pct": None,
                    "automotive_end_use_value_inr_cr": None,
                    "semiconductor_benchmark_pct": nat_bench_pct,
                    "national_auto_benchmark_pct": nat_bench_pct,
                    "national_auto_proxy_pct": nat_proxy_pct,
                    "siam_production_reference": siam_ref,
                    "evidence_status": "UNAVAILABLE",
                    "confidence_level": "NOT_ASSESSED",
                    "confidence": "NOT_ASSESSED",
                    "reason_code": reason_code,
                    "allocation_type": "UNAVAILABLE",
                    "mapping_method": mapping_method,
                    "mapping_confidence": mapping_confidence,
                    "evidence_period": f"FY {fy} (TRADESTAT); CY 2025 (EY-IESA); FY 2022-24 (MoSPI SUT)",
                    "classification_basis": "4-digit ITC-HS (TRADESTAT); NPCMS 2011 / NIC 2008 (MoSPI SUT proxy)",
                    "source_ids": src_ids_str,
                    "evidence_source_ids": src_ids_str,
                    "limitations": limitations,
                    "limitation": limitations,
                    "calculation_method": "Import exposure observed from TRADESTAT; automotive_end_use_share_pct left null because CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE.",
                    "last_validated": today_str,
                    "last_validated_at": today_str,
                }
            )

    feed_fields = [
        "financial_year",
        "hs_code",
        "commodity_description",
        "country_of_origin",
        "india_total_imports_inr_cr",
        "china_imports_inr_cr",
        "china_import_share_pct",
        "sut_product_category",
        "automotive_industry_category",
        "automotive_end_use_share_pct",
        "automotive_end_use_value_inr_cr",
        "semiconductor_benchmark_pct",
        "national_auto_benchmark_pct",
        "national_auto_proxy_pct",
        "siam_production_reference",
        "evidence_status",
        "confidence_level",
        "confidence",
        "reason_code",
        "allocation_type",
        "mapping_method",
        "mapping_confidence",
        "evidence_period",
        "classification_basis",
        "source_ids",
        "evidence_source_ids",
        "limitations",
        "limitation",
        "calculation_method",
        "last_validated",
        "last_validated_at",
    ]
    _write_csv(AUTO_PROCESSED_DIR / "automotive_end_use_feed.csv", feed_fields, feed_rows)

    _write_csv(
        AUTO_VALIDATION_DIR / "automotive_end_use_reconciliation.csv",
        [
            "financial_year",
            "hs_code",
            "annual_imports_india_inr_cr",
            "country_imports_india_inr_cr",
            "china_imports_inr_cr",
            "reconciliation_status",
            "notes",
        ],
        reconciliation_rows,
    )

    feed_json_payload = {
        "layer": "automotive_end_use_intelligence",
        "metadata": {
            "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
            "primary_country_focus": "China",
            "hs_codes": list(VALID_HS_CODES),
            "financial_years": list(VALID_FINANCIAL_YEARS),
            "explicit_restriction": "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE; GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE",
        },
        "records": feed_rows,
    }
    (AUTO_PROCESSED_DIR / "automotive_end_use_feed.json").write_text(
        json.dumps(feed_json_payload, indent=2), encoding="utf-8"
    )

    # Data dictionary
    (AUTO_VALIDATION_DIR / "automotive_end_use_data_dictionary.md").write_text(
        """# Automotive End-Use Intelligence — Data Dictionary

## Scope & Protection
Separate intelligence layer connecting TRADESTAT (HS 8542, 8541, 8112) with MoSPI SUT (2022-23, 2023-24), EY-IESA Semicon India 2.0, ICRA June 2026 Compendium, PIB/SIAM production, ACMA FY25 review, and the preserved SIAM 2021 backtest. Does not alter PCaR, Dependency Ratios, Monte Carlo, or grounding graph.

## Standardized Feed Schema (`processed/automotive_end_use_feed.csv`)
- `financial_year`: Indian Financial Year (`2021-22` to `2025-26`).
- `hs_code`: `8542`, `8541`, or `8112`.
- `india_total_imports_inr_cr`: Official TRADESTAT India total imports (INR Crore).
- `china_imports_inr_cr`: Official TRADESTAT China-origin imports (INR Crore).
- `china_import_share_pct`: China share of India imports (%).
- `sut_product_category`: Nearest MoSPI SUT product category (broad proxy; not 1:1 HS mapping).
- `automotive_industry_category`: Closest MoSPI SUT industry (`Manufacture of Transport`).
- `automotive_end_use_share_pct`: Null (`N/A — Evidence unavailable`) because China-origin automotive share is not established.
- `automotive_end_use_value_inr_cr`: Null (`N/A — Evidence unavailable`).
- `semiconductor_benchmark_pct`: Separate EY-IESA 2025 Indian automotive market share (`16.0%`) for HS 8542/8541 context only.
- `evidence_status` / `confidence_level`: Traceable evidence classification.
""",
        encoding="utf-8",
    )

    # Phase 8: Automated validation
    validation_report = run_automated_validation()
    (AUTO_VALIDATION_DIR / "automotive_end_use_validation.json").write_text(
        json.dumps(validation_report, indent=2), encoding="utf-8"
    )
    print(
        f"BUILD_COMPLETE: status={validation_report['overall_status']} "
        f"checks={validation_report['passed_checks']}/{validation_report['total_checks']} "
        f"warnings={validation_report['warning_count']} failures={validation_report['failed_checks']}"
    )


if __name__ == "__main__":
    main()
