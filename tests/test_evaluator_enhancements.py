"""Tests for Disruption Duration Impact Analysis (7/14/30/60/90d), Temporal Freshness, and Reporting."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.main import app
from src.module_f_ops_sim import DurationImpactRequest, analyze_duration_impact
from src.module_i_report import generate_report
from src.news_verification import classify_news_freshness, normalize_and_validate_article

client = TestClient(app)


def test_duration_impact_7_14_30_60_90_days_and_non_additivity():
    req = DurationImpactRequest(
        target_oem="Maruti Suzuki",
        durations=[7, 14, 30, 60, 90],
        evaluation_horizon_days=90,
        supply_reduction_pct=60,
        opening_inventory_units=2400,
        daily_demand_units=400,
        baseline_daily_supply_units=400,
        alternative_spare_daily_capacity_units=150,
        alternative_lead_time_days=5,
        mc_samples=10000,
        random_seed=42,
    )
    res1 = analyze_duration_impact(req)
    res2 = analyze_duration_impact(req)

    # Reproducible
    assert res1 == res2
    assert res1["metrics_are_non_additive"] is True
    assert res1["forecast_label"] == "Scenario-Based Financial Forecast — Not a Guaranteed Prediction."

    scenarios = res1["scenarios"]
    assert [s["duration_days"] for s in scenarios] == [7, 14, 30, 60, 90]

    # 7-day disruption is absorbed by 2400 opening inventory (240/day net draw -> 10d buffer)
    assert scenarios[0]["unmitigated_unmet_units"] == 0.0
    assert scenarios[0]["estimated_procurement_exposure_crore"] == 0.0

    # Longer durations (14..90) increase exposure monotonically and alternative sourcing reduces exposure
    exposures = [s["estimated_procurement_exposure_crore"] for s in scenarios]
    assert exposures == sorted(exposures)
    assert exposures[-1] > exposures[1] > 0.0

    for s in scenarios[1:]:
        assert s["mitigated_procurement_exposure_crore"] < s["estimated_procurement_exposure_crore"]
        assert s["alternative_sourcing_units_recovered"] > 0.0
        # Portfolio PCaR stays fixed and independent of duration
        assert s["portfolio_pcar_95_crore"] == res1["portfolio_pcar_95_crore"]


def test_duration_impact_api_endpoint():
    resp = client.post(
        "/api/v1/duration-impact",
        json={"target_oem": "Maruti Suzuki", "durations": [7, 14, 30, 60, 90]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["scenarios"]) == 5
    assert data["metrics_are_non_additive"] is True


def test_news_freshness_classification_and_missing_dates():
    now = datetime(2026, 12, 9, 12, 0, 0, tzinfo=timezone.utc)

    fresh = classify_news_freshness((now - timedelta(days=3)).isoformat(), now_utc=now)
    assert fresh["freshness_classification"] == "Fresh Signal"
    assert fresh["news_age_days"] == 3
    assert fresh["is_historical_signal"] is False

    aging = classify_news_freshness((now - timedelta(days=15)).isoformat(), now_utc=now)
    assert aging["freshness_classification"] == "Aging Signal"
    assert aging["news_age_days"] == 15
    assert aging["is_historical_signal"] is False

    hist = classify_news_freshness((now - timedelta(days=60)).isoformat(), now_utc=now)
    assert hist["freshness_classification"] == "Historical Signal"
    assert hist["news_age_days"] == 60
    assert hist["is_historical_signal"] is True

    # Configurable threshold = 2 days turns 3-day-old article into Aging Signal
    custom = classify_news_freshness((now - timedelta(days=3)).isoformat(), now_utc=now, freshness_threshold_days=2)
    assert custom["freshness_classification"] == "Aging Signal"

    # Missing / invalid / future dates -> Unverified Date
    assert classify_news_freshness(None, now_utc=now)["freshness_classification"] == "Unverified Date"
    assert classify_news_freshness("Live Wire", now_utc=now)["freshness_classification"] == "Unverified Date"
    assert classify_news_freshness((now + timedelta(days=2)).isoformat(), now_utc=now)["freshness_classification"] == "Unverified Date"

    art = normalize_and_validate_article(
        {
            "title": "China restricts gallium exports affecting Indian auto chips",
            "publisher": "Reuters",
            "url": "https://www.reuters.com/world/china-gallium-2026-12-05/",
            "published_at": (now - timedelta(days=4)).isoformat(),
        },
        provider="Google News RSS",
        now_utc=now,
    )
    assert art["freshness_classification"] == "Fresh Signal"
    assert art["news_age_days"] == 4
    assert art["is_historical_signal"] is False


def test_report_includes_temporal_and_duration_metadata():
    rep = generate_report({
        "headline": "China restricts gallium exports affecting Indian auto chips",
        "target_oem": "Maruti Suzuki",
        "risk_score": 0.65,
        "selected_duration_days": 30,
        "scenario_date_utc": "2026-12-09",
        "freshness_classification": "Fresh Signal",
    })
    meta = rep["data"]["metadata"]
    assert meta["selected_duration_days"] == 30
    assert meta["scenario_date_utc"] == "2026-12-09"
    assert meta["freshness_classification"] == "Fresh Signal"
    assert "2022" in meta["data_vintage"]
