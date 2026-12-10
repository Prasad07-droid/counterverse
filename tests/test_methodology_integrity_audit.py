"""Regression tests for CounterVerse Methodology, Financial Integrity, Event Verification & Automotive End-Use Audit."""

from fastapi.testclient import TestClient

from api.main import app
from src.automotive_end_use_service import get_automotive_end_use_summary
from src.module_c_causal import compute_cost_adjusted_recommendation
from src.module_i_report import FOOTER_TEXT, REPORT_TITLE, generate_report


def test_mitigation_not_calculable_when_pcar_or_risk_reduction_unavailable():
    res_unavail = compute_cost_adjusted_recommendation(
        risk_score=0.878,
        pcar_mean_crore=None,
        event_verification_status="UNVERIFIED",
        use_scenario_assumptions=False,
    )
    assert res_unavail["mitigation_benefit_status"] == "NOT_CALCULABLE"
    assert res_unavail["recommendation"] == "Monitor & Verify Sources (Human Review Required)"
    for opt in res_unavail["options_ranked"]:
        assert opt["avoided_loss_crore"] is None
        assert opt["net_benefit_crore"] is None
        assert opt["benefit_status"] == "NOT_CALCULABLE"

    res_no_rr = compute_cost_adjusted_recommendation(
        risk_score=0.878,
        pcar_mean_crore=500.0,
        event_verification_status="CONFIRMED",
        has_verified_exposure=True,
        use_scenario_assumptions=False,
    )
    assert res_no_rr["mitigation_benefit_status"] == "NOT_CALCULABLE"
    buf = next(o for o in res_no_rr["options_ranked"] if o["action"] == "Buffer Inventory")
    assert buf["risk_reduction"] is None
    assert buf["avoided_loss_crore"] is None
    assert buf["net_benefit_crore"] is None
    assert buf["reason"] == "RISK_REDUCTION_NOT_MODELLED"


def test_mitigation_scenario_assumptions_and_dynamic_flip_boundaries():
    res = compute_cost_adjusted_recommendation(
        risk_score=0.878,
        pcar_mean_crore=200.0,
        event_verification_status="POTENTIAL",
        use_scenario_assumptions=True,
    )
    assert res["mitigation_benefit_status"] == "SCENARIO_ILLUSTRATIVE"
    assert res["recommendation"] == "Preparedness & Supplier Assessment (Contingency Only)"
    assert any("37.50" in b and "SCENARIO ASSUMPTION" in b for b in res["flip_boundaries"])
    assert any("100.00" in b and "SCENARIO ASSUMPTION" in b for b in res["flip_boundaries"])
    buf = next(o for o in res["options_ranked"] if o["action"] == "Buffer Inventory")
    assert buf["risk_reduction"] == 0.40
    assert buf["risk_reduction_status"] == "SCENARIO_ASSUMPTION"
    assert buf["avoided_loss_crore"] == 80.0
    assert buf["net_benefit_crore"] == 65.0


def test_confirmed_event_without_verified_exposure_does_not_auto_replace_supplier():
    res = compute_cost_adjusted_recommendation(
        risk_score=0.878,
        pcar_mean_crore=None,
        event_verification_status="CONFIRMED",
        has_verified_exposure=False,
        use_scenario_assumptions=False,
    )
    assert "Qualify Dual Source" not in res["recommendation"]
    assert "Pending Verified OEM Procurement" in res["recommendation"]


def test_analyze_headline_separates_verification_and_evidence_confidence():
    client = TestClient(app)
    resp = client.post(
        "/api/v1/analyze-headline",
        json={
            "headline": "China restricts gallium and germanium exports citing national security, sparking chip shortage fears in India.",
            "company": "Maruti Suzuki",
            "mc_samples": 1000,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["risk_score"] >= 0.60
    assert body["event_verification_status"] == "UNVERIFIED"
    assert body["evidence_confidence"] in ("LOW", "LOW_TO_MODERATE")
    assert body["data_completeness"] == "PARTIAL_MACRO_ONLY"
    assert body["assumption_dependency"] == "HIGH_TIER_LOOKUP_AND_HEURISTIC_DR"
    assert body["csco_directive"] == "Monitor & Verify Sources (Human Review Required)"
    assert body["pcar_metrics"]["pcar_mode"] == "PROBABILISTIC_PUBLIC_ESTIMATE"


def test_automotive_end_use_15_records_and_4_dimension_coverage():
    summary = get_automotive_end_use_summary()
    records = summary["annual_records"]
    assert len(records) == 15

    for r in records:
        assert r["india_total_imports_inr_cr"] > 0
        assert r["china_imports_inr_cr"] >= 0
        assert r["automotive_end_use_share_pct"] is None
        assert r["automotive_end_use_value_inr_cr"] is None
        assert r["evidence_status"] == "UNAVAILABLE"
        assert r["reason_code"]
        assert r["allocation_type"] == "UNAVAILABLE"
        assert r["mapping_method"]
        assert r["evidence_period"]
        if r["hs_code"] == "8541":
            assert r["semiconductor_benchmark_pct"] is None
        if r["hs_code"] == "8112":
            assert "HS8112_ELEMENT_SPECIFIC_VALUE_UNAVAILABLE" in r["reason_code"]

    cov = summary["coverage_report"]
    assert cov["import_data_coverage"]["covered"] == 15
    assert cov["national_auto_benchmark_coverage"]["covered"] == 5
    assert cov["national_auto_proxy_coverage"]["covered"] == 4
    assert cov["china_origin_auto_end_use_coverage"]["covered"] == 0
    assert cov["element_specific_ga_ge_coverage"]["covered"] == 0


def test_project_identity_and_report_titles_corrected():
    expected = "Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions"
    assert expected in app.title
    assert "Forecasting" not in app.title
    assert expected in REPORT_TITLE
    assert "Forecasting" not in REPORT_TITLE
    assert "Forecasting" not in FOOTER_TEXT
    assert "CounterVerse" not in FOOTER_TEXT

    rpt = generate_report(
        {
            "headline": "China restricts gallium exports",
            "target_oem": "Maruti Suzuki",
            "risk_score": 0.878,
        }
    )
    assert rpt["data"]["risk"]["event_verification_status"] == "UNVERIFIED"
    assert rpt["data"]["risk"]["evidence_confidence"] in ("LOW", "LOW_TO_MODERATE")
