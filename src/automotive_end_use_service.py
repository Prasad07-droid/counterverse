"""
CounterVerse v2.0.0 — Automotive End-Use Intelligence Service
==============================================================
Separately validated intelligence and evidence layer connecting official
TRADESTAT India import records (HS 8542, HS 8541, HS 8112) with MoSPI Supply
and Use Tables (2022-23 and 2023-24), EY-IESA Semicon India 2.0 benchmarks,
ICRA / ACMA / PIB industry research, and the preserved SIAM 2021 backtest.

HARDENING & PROTECTION RULES:
  - Does NOT modify risk scoring, Dependency Ratios, PCaR, Monte Carlo, or graph hash.
  - Does NOT treat general automotive semiconductor market share (EY 16%) as
    China-origin HS 8542 import share (CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE).
  - Does NOT treat HS 8112 as pure Gallium/Germanium (GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE).
  - Does NOT substitute 0 for unavailable values (uses None / N/A).
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent.parent
TRADESTAT_PROCESSED_DIR = BASE_DIR / "data" / "tradestat" / "processed"
AUTO_END_USE_DIR = BASE_DIR / "data" / "tradestat" / "automotive_end_use"
AUTO_PROCESSED_DIR = AUTO_END_USE_DIR / "processed"
AUTO_VALIDATION_DIR = AUTO_END_USE_DIR / "validation"
SIAM_BACKTEST_PATH = BASE_DIR / "data" / "siam_backtest_results.json"

VALID_HS_CODES = ("8542", "8541", "8112")
VALID_FINANCIAL_YEARS = ("2021-22", "2022-23", "2023-24", "2024-25", "2025-26")
VALID_EVIDENCE_STATUSES = (
    "OFFICIAL",
    "SOURCE_BASED_ESTIMATE",
    "PROXY",
    "SCENARIO",
    "UNAVAILABLE",
    "REQUIRES_VERIFICATION",
)


def _read_json(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"Required Automotive End-Use artifact missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _read_csv(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Required Automotive End-Use CSV missing: {path}")
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None or val == "" or str(val).strip().lower() in ("null", "none", "na", "n/a"):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def get_automotive_end_use_sources() -> Dict[str, Any]:
    """Return source inventory and detailed evidence register."""
    inventory = _read_json(AUTO_END_USE_DIR / "source_inventory.json")
    register = _read_json(AUTO_END_USE_DIR / "source_register.json")
    return {
        "layer": "automotive_end_use_intelligence",
        "inventory": inventory,
        "register": register,
    }


def get_automotive_end_use_benchmarks() -> Dict[str, Any]:
    """Return MoSPI SUT analysis, semiconductor benchmarks, and automotive industry context."""
    sut_analysis = _read_json(AUTO_PROCESSED_DIR / "mospi_sut_analysis.json")
    sut_inputs = _read_csv(AUTO_PROCESSED_DIR / "mospi_sut_industry_inputs.csv")
    sut_mapping = _read_csv(AUTO_PROCESSED_DIR / "mospi_sut_product_industry_mapping.csv")
    benchmarks = _read_csv(AUTO_PROCESSED_DIR / "semiconductor_automotive_benchmarks.csv")
    production = _read_csv(AUTO_PROCESSED_DIR / "automotive_industry_production.csv")
    siam_backtest = _read_json(SIAM_BACKTEST_PATH) if SIAM_BACKTEST_PATH.exists() else None

    for row in benchmarks:
        row["value"] = _to_float_or_none(row.get("value"))
    for row in sut_inputs:
        for k in (
            "automotive_consumption_inr_cr",
            "total_product_ic_inr_cr",
            "total_product_use_pp_inr_cr",
            "total_automotive_ic_inr_cr",
            "automotive_input_share_pct",
            "automotive_input_intensity_pct",
            "product_imports_inr_cr",
        ):
            row[k] = _to_float_or_none(row.get(k))
    for row in production:
        for k in ("production_units", "sales_units", "exports_units"):
            row[k] = _to_float_or_none(row.get(k))

    return {
        "layer": "automotive_end_use_intelligence",
        "mospi_sut_analysis": sut_analysis,
        "mospi_sut_industry_inputs": sut_inputs,
        "mospi_sut_product_mapping": sut_mapping,
        "semiconductor_automotive_benchmarks": benchmarks,
        "automotive_industry_production": production,
        "siam_2021_backtest_reference": siam_backtest,
    }


def get_automotive_end_use_annual(
    hs_code: Optional[str] = None,
    financial_year: Optional[str] = None,
) -> Dict[str, Any]:
    """Return standardized automotive end-use feed records with optional filtering."""
    if hs_code is not None and hs_code not in VALID_HS_CODES:
        raise ValueError(f"Unsupported hs_code '{hs_code}'. Allowed: {VALID_HS_CODES}")
    if financial_year is not None and financial_year not in VALID_FINANCIAL_YEARS:
        raise ValueError(
            f"Unsupported financial_year '{financial_year}'. Allowed: {VALID_FINANCIAL_YEARS}"
        )

    feed_json = _read_json(AUTO_PROCESSED_DIR / "automotive_end_use_feed.json")
    records = feed_json.get("records", [])
    if hs_code:
        records = [r for r in records if str(r.get("hs_code")) == hs_code]
    if financial_year:
        records = [r for r in records if str(r.get("financial_year")) == financial_year]

    return {
        "layer": "automotive_end_use_intelligence",
        "metadata": feed_json.get("metadata", {}),
        "filters": {"hs_code": hs_code, "financial_year": financial_year},
        "record_count": len(records),
        "records": records,
    }


def get_automotive_end_use_validation() -> Dict[str, Any]:
    """Return automated validation results and TRADESTAT reconciliation table."""
    validation = _read_json(AUTO_VALIDATION_DIR / "automotive_end_use_validation.json")
    reconciliation = _read_csv(AUTO_VALIDATION_DIR / "automotive_end_use_reconciliation.csv")
    return {
        "layer": "automotive_end_use_intelligence",
        "validation": validation,
        "reconciliation": reconciliation,
    }


def get_automotive_end_use_summary() -> Dict[str, Any]:
    """Return unified summary payload for the React dashboard and Analyst PDF."""
    feed_json = _read_json(AUTO_PROCESSED_DIR / "automotive_end_use_feed.json")
    benchmarks_payload = get_automotive_end_use_benchmarks()
    validation = _read_json(AUTO_VALIDATION_DIR / "automotive_end_use_validation.json")
    inventory = _read_json(AUTO_END_USE_DIR / "source_inventory.json")

    records = feed_json.get("records", [])
    latest_by_hs: Dict[str, Dict[str, Any]] = {}
    for hs in VALID_HS_CODES:
        hs_rows = sorted(
            [r for r in records if str(r.get("hs_code")) == hs],
            key=lambda x: str(x.get("financial_year", "")),
        )
        if hs_rows:
            latest_by_hs[hs] = hs_rows[-1]

    total_rows = len(records)
    import_covered = sum(
        1
        for r in records
        if r.get("india_total_imports_inr_cr") is not None and r.get("china_imports_inr_cr") is not None
    )
    nat_bench_covered = sum(1 for r in records if r.get("national_auto_benchmark_pct") is not None)
    nat_proxy_covered = sum(1 for r in records if r.get("national_auto_proxy_pct") is not None)
    china_auto_covered = sum(1 for r in records if r.get("automotive_end_use_share_pct") is not None)
    hs8112_rows = [r for r in records if str(r.get("hs_code")) == "8112"]
    coverage_report = {
        "total_records": total_rows,
        "import_data_coverage": {"covered": import_covered, "total": total_rows, "pct": round((import_covered / total_rows) * 100, 1) if total_rows else 0.0},
        "national_auto_benchmark_coverage": {"covered": nat_bench_covered, "total": total_rows, "pct": round((nat_bench_covered / total_rows) * 100, 1) if total_rows else 0.0},
        "national_auto_proxy_coverage": {"covered": nat_proxy_covered, "total": total_rows, "pct": round((nat_proxy_covered / total_rows) * 100, 1) if total_rows else 0.0},
        "china_origin_auto_end_use_coverage": {"covered": china_auto_covered, "total": total_rows, "pct": round((china_auto_covered / total_rows) * 100, 1) if total_rows else 0.0},
        "element_specific_ga_ge_coverage": {"covered": 0, "total": len(hs8112_rows), "pct": 0.0},
        "per_record_coverage": [
            {
                "hs_code": r.get("hs_code"),
                "financial_year": r.get("financial_year"),
                "import_data": "AVAILABLE" if r.get("india_total_imports_inr_cr") is not None else "UNAVAILABLE",
                "national_auto_evidence": (
                    "BENCHMARK_ONLY (16%)"
                    if r.get("national_auto_benchmark_pct") is not None
                    else ("INDUSTRY_PROXY (SUT Sl.114)" if r.get("national_auto_proxy_pct") is not None else "UNAVAILABLE")
                ),
                "china_auto_evidence": "AVAILABLE" if r.get("automotive_end_use_share_pct") is not None else "UNAVAILABLE",
                "status": r.get("evidence_status"),
                "reason_code": r.get("reason_code"),
            }
            for r in records
        ],
    }

    return {
        "layer": "automotive_end_use_intelligence",
        "generated_at": feed_json.get("metadata", {}).get("generated_at"),
        "validation_status": validation.get("overall_status"),
        "latest_import_exposure_by_hs": latest_by_hs,
        "annual_records": records,
        "coverage_report": coverage_report,
        "mospi_sut_analysis": benchmarks_payload["mospi_sut_analysis"],
        "mospi_sut_industry_inputs": benchmarks_payload["mospi_sut_industry_inputs"],
        "semiconductor_automotive_benchmarks": benchmarks_payload[
            "semiconductor_automotive_benchmarks"
        ],
        "automotive_industry_production": benchmarks_payload["automotive_industry_production"],
        "siam_2021_backtest_reference": benchmarks_payload["siam_2021_backtest_reference"],
        "source_inventory_summary": {
            "total_sources": len(inventory.get("sources", [])),
            "available_count": sum(
                1 for s in inventory.get("sources", []) if s.get("availability_status") == "AVAILABLE"
            ),
            "missing_count": sum(
                1
                for s in inventory.get("sources", [])
                if s.get("availability_status") == "NOT_AVAILABLE"
            ),
        },
        "explicit_disclosures": [
            "National imports do not automatically equal domestic consumption.",
            "MoSPI SUT product categories (NPCMS 2011) do not map 1:1 to customs ITC-HS codes 8542, 8541, or 8112.",
            "EY-IESA 16% Indian automotive semiconductor market share (2025) is not a China-origin HS 8542 import allocation factor.",
            "HS 8112 is a broad metal heading; Gallium and Germanium cannot be isolated from aggregate HS 8112 imports.",
            "China-specific automotive end-use allocation is unavailable (CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE).",
            "SIAM 2021 backtest (-37.46% Sep 2021 PV drop) is preserved separately as historical validation, not current-year production.",
            "This Automotive End-Use Intelligence layer does not modify CounterVerse risk scores, Dependency Ratios, PCaR, or Monte Carlo outputs.",
        ],
    }


def export_automotive_end_use_dataset(
    fmt: str = "json",
    dataset: str = "feed",
) -> Dict[str, Any]:
    """Export validated Automotive End-Use datasets as JSON or CSV text."""
    fmt_norm = fmt.lower().strip()
    if fmt_norm not in ("json", "csv"):
        raise ValueError("Unsupported export format. Allowed: 'json', 'csv'.")

    dataset_map = {
        "feed": AUTO_PROCESSED_DIR / "automotive_end_use_feed.csv",
        "sut_inputs": AUTO_PROCESSED_DIR / "mospi_sut_industry_inputs.csv",
        "sut_mapping": AUTO_PROCESSED_DIR / "mospi_sut_product_industry_mapping.csv",
        "benchmarks": AUTO_PROCESSED_DIR / "semiconductor_automotive_benchmarks.csv",
        "production": AUTO_PROCESSED_DIR / "automotive_industry_production.csv",
        "reconciliation": AUTO_VALIDATION_DIR / "automotive_end_use_reconciliation.csv",
    }
    if dataset not in dataset_map:
        raise ValueError(f"Unsupported dataset '{dataset}'. Allowed: {tuple(dataset_map.keys())}")

    validation = _read_json(AUTO_VALIDATION_DIR / "automotive_end_use_validation.json")
    if validation.get("overall_status") == "FAIL":
        raise ValueError("Export blocked: Automotive End-Use dataset validation status is FAIL.")

    csv_path = dataset_map[dataset]
    if fmt_norm == "csv":
        return {
            "content_type": "text/csv",
            "filename": csv_path.name,
            "content": csv_path.read_text(encoding="utf-8"),
        }

    rows = _read_csv(csv_path)
    return {
        "content_type": "application/json",
        "filename": csv_path.with_suffix(".json").name,
        "content": json.dumps(
            {
                "dataset": dataset,
                "validation_status": validation.get("overall_status"),
                "exported_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "record_count": len(rows),
                "records": rows,
            },
            indent=2,
        ),
    }


def run_automated_validation() -> Dict[str, Any]:
    """Execute all 15 automated validation checks across the generated artifacts."""
    checks: List[Dict[str, Any]] = []
    warnings: List[str] = []
    failures: List[str] = []

    inventory = _read_json(AUTO_END_USE_DIR / "source_inventory.json")
    register = _read_json(AUTO_END_USE_DIR / "source_register.json")
    feed_json = _read_json(AUTO_PROCESSED_DIR / "automotive_end_use_feed.json")
    feed_csv = _read_csv(AUTO_PROCESSED_DIR / "automotive_end_use_feed.csv")
    sut_inputs = _read_csv(AUTO_PROCESSED_DIR / "mospi_sut_industry_inputs.csv")
    sut_mapping = _read_csv(AUTO_PROCESSED_DIR / "mospi_sut_product_industry_mapping.csv")
    reconciliation = _read_csv(AUTO_VALIDATION_DIR / "automotive_end_use_reconciliation.csv")
    tradestat_annual = _read_csv(TRADESTAT_PROCESSED_DIR / "annual_imports.csv")
    tradestat_country = _read_csv(TRADESTAT_PROCESSED_DIR / "annual_country_imports.csv")

    def add_check(check_id: str, name: str, passed: bool, severity: str, detail: str) -> None:
        status = "PASS" if passed else ("WARNING" if severity == "WARNING" else "FAIL")
        checks.append(
            {
                "check_id": check_id,
                "name": name,
                "status": status,
                "detail": detail,
            }
        )
        if not passed:
            if severity == "WARNING":
                warnings.append(f"{check_id}: {detail}")
            else:
                failures.append(f"{check_id}: {detail}")

    # 1. Duplicate source records
    reg_keys = [
        (r.get("source_id"), r.get("page_number_or_sheet"), r.get("table_name"), r.get("metric_name"))
        for r in register.get("records", [])
    ]
    add_check(
        "VAL-01",
        "Duplicate source records",
        len(reg_keys) == len(set(reg_keys)),
        "FAIL",
        f"{len(reg_keys)} records, {len(set(reg_keys))} unique",
    )

    # 2. Missing financial years
    fy_set = {r.get("financial_year") for r in feed_csv}
    add_check(
        "VAL-02",
        "Financial years coverage",
        all(fy in fy_set for fy in VALID_FINANCIAL_YEARS),
        "FAIL",
        f"Present FYs: {sorted(fy_set)}",
    )

    # 3. Missing HS codes
    hs_set = {str(r.get("hs_code")) for r in feed_csv}
    add_check(
        "VAL-03",
        "HS codes coverage",
        all(hs in hs_set for hs in VALID_HS_CODES),
        "FAIL",
        f"Present HS codes: {sorted(hs_set)}",
    )

    # 4. Invalid units
    valid_units = {"INR Crore", "USD Billion", "USD Million", "Percent (%)", "Thousand Units", "Ratio"}
    bad_units = [
        r.get("normalized_unit")
        for r in register.get("records", [])
        if r.get("normalized_unit") not in valid_units
    ]
    add_check(
        "VAL-04",
        "Valid normalized units",
        len(bad_units) == 0,
        "FAIL",
        "All units valid" if not bad_units else f"Invalid units: {bad_units}",
    )

    # 5. Negative import values
    neg_vals = [
        r
        for r in feed_csv
        if (_to_float_or_none(r.get("india_total_imports_inr_cr")) or 0.0) < 0
        or (_to_float_or_none(r.get("china_imports_inr_cr")) or 0.0) < 0
    ]
    add_check(
        "VAL-05",
        "No negative import values",
        len(neg_vals) == 0,
        "FAIL",
        "0 negative import values",
    )

    # 6. Percentage values outside 0-100
    bad_pcts = []
    for r in feed_csv:
        for col in (
            "china_import_share_pct",
            "automotive_end_use_share_pct",
            "semiconductor_benchmark_pct",
        ):
            v = _to_float_or_none(r.get(col))
            if v is not None and not (0.0 <= v <= 100.0):
                bad_pcts.append((r.get("hs_code"), r.get("financial_year"), col, v))
    add_check(
        "VAL-06",
        "Percentages within 0-100",
        len(bad_pcts) == 0,
        "FAIL",
        "All percentages within [0, 100]" if not bad_pcts else f"Out-of-range: {bad_pcts}",
    )

    # 7. Missing source references
    missing_src = [r for r in feed_csv if not str(r.get("source_ids", "")).strip()]
    add_check(
        "VAL-07",
        "Source references present",
        len(missing_src) == 0,
        "FAIL",
        "Every feed record cites source_ids",
    )

    # 8. Missing page or sheet references
    missing_page = [
        r for r in register.get("records", []) if not str(r.get("page_number_or_sheet", "")).strip()
    ]
    add_check(
        "VAL-08",
        "Page/sheet references present",
        len(missing_page) == 0,
        "FAIL",
        "Every evidence register item has page_number_or_sheet",
    )

    # 9. Consistent SUT classifications
    sut_industries = {r.get("automotive_industry_category") for r in sut_inputs}
    add_check(
        "VAL-09",
        "Consistent SUT industry classification",
        sut_industries == {"Manufacture of Transport"},
        "FAIL",
        f"SUT industries: {sorted(sut_industries)}",
    )

    # 10. Invalid HS-to-SUT mappings (no 1:1 official claim for 8542/8541/8112)
    invalid_mapping = [
        m
        for m in sut_mapping
        if m.get("mapping_type") == "DIRECT_OFFICIAL_1_TO_1"
    ]
    add_check(
        "VAL-10",
        "Transparent HS-to-SUT proxy mapping",
        len(invalid_mapping) == 0,
        "FAIL",
        "No HS code falsely claimed as 1:1 official SUT product",
    )

    # 11. Unavailable values not represented as zero
    zero_unavail = [
        r
        for r in feed_csv
        if r.get("evidence_status") == "UNAVAILABLE"
        and (
            _to_float_or_none(r.get("automotive_end_use_share_pct")) == 0.0
            or _to_float_or_none(r.get("automotive_end_use_value_inr_cr")) == 0.0
        )
    ]
    add_check(
        "VAL-11",
        "Unavailable values not encoded as zero",
        len(zero_unavail) == 0,
        "FAIL",
        "All unavailable allocations are null/empty, never 0",
    )

    # 12. Scenario/Estimate values not classified as OFFICIAL
    bad_status = [
        r
        for r in register.get("records", [])
        if r.get("source_id") in ("EY_SEMICON_2_0", "ICRA_COMPENDIUM_JUN2026")
        and r.get("verification_status") == "OFFICIAL"
    ]
    add_check(
        "VAL-12",
        "Private research not classified as OFFICIAL",
        len(bad_status) == 0,
        "FAIL",
        "EY and ICRA benchmarks are SOURCE_BASED_ESTIMATE, not OFFICIAL",
    )

    # 13. Duplicate SIAM backtest records
    siam_dup_ok = True
    if SIAM_BACKTEST_PATH.exists():
        siam = _read_json(SIAM_BACKTEST_PATH)
        metrics = [x.get("metric") for x in siam.get("results", [])]
        siam_dup_ok = len(metrics) == len(set(metrics))
    add_check(
        "VAL-13",
        "No duplicate SIAM backtest records",
        siam_dup_ok,
        "FAIL",
        "SIAM 2021 backtest preserved without duplicate metrics",
    )

    # 14. Consistent financial-year definitions
    bad_fy_fmt = [
        r.get("financial_year")
        for r in feed_csv
        if str(r.get("financial_year")) not in VALID_FINANCIAL_YEARS
    ]
    add_check(
        "VAL-14",
        "Consistent financial-year format (YYYY-YY)",
        len(bad_fy_fmt) == 0,
        "FAIL",
        "All FY labels match Indian FY YYYY-YY format",
    )

    # 15. TRADESTAT reconciliation
    unexplained_diffs = [
        r
        for r in reconciliation
        if r.get("reconciliation_status") not in ("MATCH", "KNOWN_SOURCE_SCOPE_DIFFERENCE")
    ]
    add_check(
        "VAL-15",
        "TRADESTAT baseline reconciliation",
        len(unexplained_diffs) == 0 and len(reconciliation) == len(feed_csv),
        "FAIL",
        f"Reconciled {len(reconciliation)} feed rows against {len(tradestat_annual)} annual + {len(tradestat_country)} country TRADESTAT rows",
    )

    # Structural source availability warnings (expected when HS-to-auto or Ga/Ge split is unavailable)
    missing_sources = [
        s.get("source_id")
        for s in inventory.get("sources", [])
        if s.get("availability_status") == "NOT_AVAILABLE"
    ]
    if missing_sources:
        warnings.append(f"SRC-WARN: Missing optional sources: {missing_sources}")
    warnings.append(
        "DATA-GAP-01: CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE — "
        "Official customs/SUT data does not report China-origin automotive share of HS 8542/8541."
    )
    warnings.append(
        "DATA-GAP-02: GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE — "
        "HS 8112 is a broad metal heading; Gallium/Germanium cannot be isolated."
    )
    warnings.append(
        "DATA-GAP-03: MoSPI SUT 2022-23 & 2023-24 aggregates Motor Vehicles, Two-Wheelers, "
        "Rail, Ships, and Aircraft into 'Manufacture of Transport', and does not isolate HS 8542/8541."
    )
    warnings.append(
        "DATA-GAP-04: TRADESTAT annual_imports.csv omits HS 8541 for 2025-26; "
        "India total (54,543.0 INR Cr) is sourced from annual_country_imports.csv."
    )

    overall_status = "FAIL" if failures else ("PASS_WITH_WARNINGS" if warnings else "PASS")
    return {
        "overall_status": overall_status,
        "validated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_checks": len(checks),
        "passed_checks": sum(1 for c in checks if c["status"] == "PASS"),
        "failed_checks": len(failures),
        "warning_count": len(warnings),
        "checks": checks,
        "warnings": warnings,
        "failures": failures,
        "feed_json_record_count": len(feed_json.get("records", [])),
    }
