"""Tests for TRADESTAT Official Indian Import Data Integration (Phases 1-8)."""

import os
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.main import app
from src.auth import create_access_token
from src.grounding_graph import EXPECTED_GRAPH_HASH, _compute_graph_hash, build_grounding_graph
from src.module_c_causal import calculate_deterministic_risk_score, simulate_causal_impact
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import DEFAULT_COMTRADE_HS8542_BASELINE_CRORE, calculate_pcar
from src.tradestat_service import (
    HS_CLASSIFICATION_META,
    METADATA_DIR,
    PROCESSED_DIR,
    RAW_DIR,
    VALIDATION_DIR,
    compute_tradestat_analytics,
    convert_raw_inr_to_crore,
    get_hs_breakdown,
    load_annual_country_imports,
    load_annual_imports,
    load_monthly_imports,
    load_reconciliation_report,
    load_tradestat_inventory,
    load_validation_summary,
    normalize_country_china,
    normalize_financial_year,
)

client = TestClient(app)


def test_1_workbook_inventory_and_raw_immutability():
    inv = load_tradestat_inventory()
    assert inv["workbook_count"] == 14
    assert len(inv["workbooks"]) == 14
    assert (RAW_DIR / "annual").exists()
    assert (RAW_DIR / "annual_country").exists()
    # Missing categories explicitly left empty (.gitkeep only) and reported
    for sub in ("monthly", "monthly_country", "port_state"):
        files = [p for p in (RAW_DIR / sub).iterdir() if p.name != ".gitkeep"]
        assert files == []
    assert any("monthly" in m for m in inv["missing_categories"])


def test_2_normalization_country_fy_and_unit_conversion():
    assert normalize_financial_year("2022 - 2023") == "2022-23"
    assert normalize_financial_year("2025-26") == "2025-26"
    assert normalize_financial_year("bad-fy") is None
    assert normalize_country_china("CHINA P RP") == "China"
    assert normalize_country_china("People's Republic of China") == "China"
    assert normalize_country_china("Japan") == "Japan"
    assert convert_raw_inr_to_crore(54798316486) == pytest.approx(5479.8316)


def test_3_hs_classification_and_8112_broad_warning():
    assert set(HS_CLASSIFICATION_META.keys()) == {"8542", "8541", "8112"}
    brk = get_hs_breakdown()
    assert brk["hs8112_subheadings_available"] is False
    assert "Gallium/Germanium-specific value not isolated" in brk["hs8112_warning"]


def test_4_deduplication_missing_months_and_reconciliation():
    val = load_validation_summary()
    assert val["counts"]["fail"] == 0
    assert val["counts"]["deduplicated_overlaps"] == 6
    assert val["overall_status"] == "PASS_WITH_WARNINGS"

    monthly = load_monthly_imports()
    assert monthly["available"] is False
    assert monthly["records"] == []

    rec = load_reconciliation_report()
    assert len(rec) > 0
    assert all(r["result"] == "PASS" for r in rec)


def test_5_china_import_share_and_separate_hs_datasets():
    summary = compute_tradestat_analytics()
    assert summary["hs_datasets_separate"] is True
    hs8542 = summary["by_hs"]["8542"]["annual_series"]
    fy24_25 = next(r for r in hs8542 if r["financial_year"] == "2024-25")
    assert fy24_25["china_import_inr_crore"] == pytest.approx(69420.77)
    assert fy24_25["india_total_import_inr_crore"] == pytest.approx(208611.71)
    assert fy24_25["china_share_pct"] == pytest.approx(33.28)
    assert fy24_25["yoy_growth_pct"] == pytest.approx(40.81)


def test_6_api_endpoints_auth_and_validation():
    token = create_access_token({"sub": "analyst_user", "roles": ["analyst"]})
    headers = {"Authorization": f"Bearer {token}"}

    for route in (
        "/api/v1/tradestat/summary",
        "/api/v1/tradestat/annual?hs_code=8542",
        "/api/v1/tradestat/monthly",
        "/api/v1/tradestat/country?hs_code=8112",
        "/api/v1/tradestat/validation",
        "/api/v1/tradestat/hs-breakdown",
    ):
        resp = client.get(route, headers=headers)
        assert resp.status_code == 200, f"Failed {route}: {resp.text}"

    bad = client.get("/api/v1/tradestat/summary?hs_code=9999", headers=headers)
    assert bad.status_code == 400

    # Auth enforcement check
    prev = os.environ.get("COUNTERVERSE_AUTH_ENFORCE")
    os.environ["COUNTERVERSE_AUTH_ENFORCE"] = "true"
    try:
        unauth = client.get("/api/v1/tradestat/summary")
        assert unauth.status_code == 401
    finally:
        if prev is None:
            os.environ.pop("COUNTERVERSE_AUTH_ENFORCE", None)
        else:
            os.environ["COUNTERVERSE_AUTH_ENFORCE"] = prev


def test_7_pdf_report_includes_tradestat_section_when_present():
    token = create_access_token({"sub": "analyst_user", "roles": ["analyst"]})
    resp = client.post(
        "/api/v1/generate-report",
        headers={"Authorization": f"Bearer {token}"},
        json={"headline": "China restricts gallium exports", "oem": "Maruti Suzuki", "engine": "fast"},
    )
    assert resp.status_code == 200
    pdf_path = _PROJECT_ROOT / resp.json()["report_url"].lstrip("/")
    raw = pdf_path.read_bytes().decode("ascii")
    chunks = re.findall(r"\(((?:\\.|[^\\()])*)\)\s*Tj", raw)
    extracted = " ".join(c.replace(r"\(", "(").replace(r"\)", ")") for c in chunks)
    assert "OFFICIAL TRADESTAT IMPORT EXPOSURE ANALYSIS" in extracted
    assert "Gallium/Germanium-specific value not isolated" in extracted


def test_8_protected_baselines_and_graph_hash_unchanged():
    assert DEFAULT_COMTRADE_HS8542_BASELINE_CRORE == pytest.approx(133814.34)
    assert _compute_graph_hash(build_grounding_graph()) == EXPECTED_GRAPH_HASH == "31f67108669b9208"
    r = calculate_deterministic_risk_score({
        "headline": "China restricts gallium exports",
        "component": "Gallium",
        "region": "China",
        "severity": 3,
        "is_disruption": True,
    })
    assert r["risk_level"] == "HIGH"
    probs = simulate_causal_impact({"is_disruption": True, "severity": 3, "duration_days": 90})
    mc = run_monte_carlo(probs, n_samples=10000, random_seed=42)
    default_pcar = calculate_pcar(mc, company_name="Maruti Suzuki", random_seed=42)
    assert default_pcar["pcar_mode"] == "UNAVAILABLE"
    assert default_pcar["allocation_status"] == "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
    assert default_pcar["pcar_95_crore"] is None
    pcar = calculate_pcar(mc, company_name="Maruti Suzuki", random_seed=42, calculation_mode="SCENARIO")
    assert pcar["effective_base_crore"] == pytest.approx(3392.68)
