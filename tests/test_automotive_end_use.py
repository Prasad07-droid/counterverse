"""Tests for Automotive End-Use Intelligence Layer (Phases 1-12)."""

import json
import os
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.main import app
from src.auth import create_access_token
from src.automotive_end_use_service import (
    export_automotive_end_use_dataset,
    get_automotive_end_use_annual,
    get_automotive_end_use_benchmarks,
    get_automotive_end_use_sources,
    get_automotive_end_use_summary,
    get_automotive_end_use_validation,
    run_automated_validation,
)
from src.grounding_graph import EXPECTED_GRAPH_HASH, _compute_graph_hash, build_grounding_graph
from src.module_c_causal import simulate_causal_impact
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import DEFAULT_COMTRADE_HS8542_BASELINE_CRORE, calculate_pcar
from src.module_i_report import _render_analyst_pdf_bytes, build_report_data

client = TestClient(app)


def _auth_header(role: str = "analyst") -> dict:
    token = create_access_token({"sub": f"test_{role}", "roles": [role]})
    return {"Authorization": f"Bearer {token}"}


def test_source_inventory_and_register():
    payload = get_automotive_end_use_sources()
    sources = payload["inventory"]["sources"]
    assert len(sources) == 10
    assert all(s["availability_status"] == "AVAILABLE" for s in sources)
    reg = payload["register"]["records"]
    assert len(reg) >= 15
    for item in reg:
        assert item["page_number_or_sheet"]
        if item["source_id"] in ("EY_SEMICON_2_0", "ICRA_COMPENDIUM_JUN2026"):
            assert item["verification_status"] != "OFFICIAL"


def test_mospi_sut_metrics_and_mapping_boundaries():
    bm = get_automotive_end_use_benchmarks()
    sut = bm["mospi_sut_analysis"]
    sl114 = sut["nearest_electronic_proxy_sl_114"]
    assert sl114["2022-23"]["automotive_input_share_pct"] == pytest.approx(14.3484, abs=0.01)
    assert sl114["2022-23"]["automotive_input_intensity_pct"] == pytest.approx(2.4261, abs=0.01)
    assert sl114["2023-24"]["automotive_input_share_pct"] == pytest.approx(7.5051, abs=0.01)
    assert sl114["2023-24"]["automotive_input_intensity_pct"] == pytest.approx(1.3723, abs=0.01)
    assert sl114["2022-23"]["automotive_input_share_pct"] != sl114["2022-23"]["automotive_input_intensity_pct"]

    for m in bm["mospi_sut_product_mapping"]:
        assert m["mapping_type"] != "DIRECT_OFFICIAL_1_TO_1"


def test_feed_restrictions_no_fabricated_allocations():
    annual = get_automotive_end_use_annual()
    records = annual["records"]
    assert len(records) == 15  # 3 HS codes x 5 FYs
    for r in records:
        assert r["automotive_end_use_share_pct"] is None
        assert r["automotive_end_use_value_inr_cr"] is None
        assert r["evidence_status"] == "UNAVAILABLE"
        if r["hs_code"] == "8112":
            assert "GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE" in r["limitations"]
        else:
            assert "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE" in r["limitations"]


def test_automated_validation_passes_with_warnings():
    val = run_automated_validation()
    assert val["overall_status"] == "PASS_WITH_WARNINGS"
    assert val["failed_checks"] == 0
    assert val["passed_checks"] == 15


def test_api_endpoints_auth_and_filtering():
    prev = os.environ.get("COUNTERVERSE_AUTH_ENFORCE")
    os.environ["COUNTERVERSE_AUTH_ENFORCE"] = "true"
    try:
        r_unauth = client.get("/api/v1/tradestat/automotive-end-use/summary")
        assert r_unauth.status_code == 401
    finally:
        if prev is None:
            os.environ.pop("COUNTERVERSE_AUTH_ENFORCE", None)
        else:
            os.environ["COUNTERVERSE_AUTH_ENFORCE"] = prev

    headers = _auth_header("analyst")
    assert client.get("/api/v1/tradestat/automotive-end-use/summary", headers=headers).status_code == 200
    assert client.get("/api/v1/tradestat/automotive-end-use/benchmarks", headers=headers).status_code == 200
    assert client.get("/api/v1/tradestat/automotive-end-use/sources", headers=headers).status_code == 200
    assert client.get("/api/v1/tradestat/automotive-end-use/validation", headers=headers).status_code == 200

    r_hs = client.get("/api/v1/tradestat/automotive-end-use/annual?hs_code=8542", headers=headers)
    assert r_hs.status_code == 200
    assert r_hs.json()["record_count"] == 5

    r_bad = client.get("/api/v1/tradestat/automotive-end-use/annual?hs_code=9999", headers=headers)
    assert r_bad.status_code == 400

    r_csv = client.get("/api/v1/tradestat/automotive-end-use/export?format=csv&dataset=feed", headers=headers)
    assert r_csv.status_code == 200
    assert "CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE" in r_csv.text


def test_analyst_pdf_contains_automotive_end_use_section():
    summary = get_automotive_end_use_summary()
    probs = simulate_causal_impact({"is_disruption": True, "severity": 3, "duration_days": 45})
    mc = run_monte_carlo(probs, n_samples=10000, random_seed=42)
    pcar = calculate_pcar(mc, company_name="Maruti Suzuki", random_seed=42)
    report_data = build_report_data(
        {
            "headline": "China restricts gallium exports",
            "target_oem": "Maruti Suzuki",
            "risk_score": 0.75,
            "risk_band": "HIGH",
            "mc_result": mc,
            "pcar_metrics": pcar,
            "automotive_end_use_summary": summary,
        }
    )
    pdf_bytes = _render_analyst_pdf_bytes(report_data)
    text = pdf_bytes.decode("latin-1", errors="ignore")
    assert "AUTOMOTIVE END-USE EVIDENCE AND IMPORT EXPOSURE" in text
    assert "National imports do not automatically equal domestic consumption." in text
    assert "CounterVerse" not in text


def test_protected_invariants_unchanged():
    g = build_grounding_graph()
    assert _compute_graph_hash(g) == EXPECTED_GRAPH_HASH == "31f67108669b9208"
    assert DEFAULT_COMTRADE_HS8542_BASELINE_CRORE == pytest.approx(133814.34)
    siam = json.loads(Path("data/siam_backtest_results.json").read_text(encoding="utf-8"))
    assert siam["benchmark_config"]["target_actual_pct"] == 37.46
