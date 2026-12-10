# -*- coding: utf-8 -*-
"""Backend parity and error-handling tests for TRADESTAT, Automotive End-Use, and cloud CORS."""

from fastapi.testclient import TestClient

from api.main import ALLOWED_ORIGINS, app


def test_cloud_cors_origins_include_streamlit_and_github_pages():
    assert "https://prasad07-droid.github.io" in ALLOWED_ORIGINS
    assert "https://counterverse.streamlit.app" in ALLOWED_ORIGINS


def test_health_and_tradestat_parity_endpoints():
    client = TestClient(app)

    h = client.get("/api/v1/health")
    assert h.status_code == 200

    s = client.get("/api/v1/tradestat/summary")
    assert s.status_code == 200
    body = s.json()
    assert body["validation_summary"]["overall_status"] == "PASS_WITH_WARNINGS"

    # HS 8542 FY 2025-26 parity
    hs8542_latest = body["by_hs"]["8542"]["latest_fy"]
    assert hs8542_latest["financial_year"] == "2025-26"
    assert hs8542_latest["india_total_import_inr_crore"] == 268234.92
    assert hs8542_latest["china_import_inr_crore"] == 78983.51
    assert hs8542_latest["china_share_pct"] == 29.45

    # HS 8541 FY 2025-26 parity
    hs8541_latest = body["by_hs"]["8541"]["latest_fy"]
    assert hs8541_latest["financial_year"] == "2025-26"
    assert hs8541_latest["india_total_import_inr_crore"] == 54543.0
    assert hs8541_latest["china_import_inr_crore"] == 26566.02
    assert hs8541_latest["china_share_pct"] == 48.71

    # HS 8112 FY 2025-26 parity
    hs8112_latest = body["by_hs"]["8112"]["latest_fy"]
    assert hs8112_latest["financial_year"] == "2025-26"
    assert hs8112_latest["india_total_import_inr_crore"] == 774.26
    assert hs8112_latest["china_import_inr_crore"] == 257.16
    assert hs8112_latest["china_share_pct"] == 33.21


def test_automotive_end_use_15_records_7_benchmarks_and_exports():
    client = TestClient(app)

    aeu = client.get("/api/v1/tradestat/automotive-end-use/summary")
    assert aeu.status_code == 200
    data = aeu.json()
    assert data["validation_status"] == "PASS_WITH_WARNINGS"
    assert len(data["annual_records"]) == 15
    assert len(data["semiconductor_automotive_benchmarks"]) == 7

    val = client.get("/api/v1/tradestat/automotive-end-use/validation")
    assert val.status_code == 200
    assert val.json()["validation"]["overall_status"] == "PASS_WITH_WARNINGS"

    exp_csv = client.get("/api/v1/tradestat/automotive-end-use/export?format=csv&dataset=feed")
    assert exp_csv.status_code == 200
    assert "hs_code" in exp_csv.text

    exp_json = client.get("/api/v1/tradestat/automotive-end-use/export?format=json&dataset=feed")
    assert exp_json.status_code == 200
    assert "CHINA_ORIGIN_END_USE_UNAVAILABLE" in exp_json.text
