# -*- coding: utf-8 -*-
"""
Comprehensive tests for Module F (Operational Inventory Simulation),
BOM Bottleneck Intelligence, Financial Null Safety, API Integration,
PDF Reporting extension, and Optional Alerting.
"""

from decimal import Decimal
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient

from api.main import app, _SENT_ALERT_KEYS
from src.module_f_ops_sim import (
    OperationalSimulationRequest,
    simulate_operations,
)
from src.module_i_report import generate_report


@pytest.fixture
def client():
    return TestClient(app)


def _base_component(**overrides):
    data = {
        "component_id": "IC-1",
        "component_name": "Automotive MCU",
        "opening_inventory_units": 500,
        "daily_demand_units": 100,
        "baseline_daily_supply_units": 100,
        "affected_supply_share": 1.0,
        "initial_in_transit_shipments": [],
        "unit_cost_inr": None,
        "unit_cost_verified": False,
    }
    data.update(overrides)
    return data


# ── 16.1 Inventory & Conservation Tests ──

def test_inventory_conservation_and_transit_arrival_day():
    req = OperationalSimulationRequest(
        horizon_days=5,
        disruption_duration_days=5,
        supply_reduction_pct=100,
        components=[
            _base_component(
                opening_inventory_units=150,
                daily_demand_units=100,
                baseline_daily_supply_units=100,
                initial_in_transit_shipments=[
                    {"shipment_id": "S1", "quantity_units": 80, "arrival_day": 3},
                    {"shipment_id": "S_BEYOND", "quantity_units": 999, "arrival_day": 10},
                ],
            )
        ],
    )
    res = simulate_operations(req)
    assert res["validation_checks"]["unmitigated_conservation_verified"] is True

    traj = res["unmitigated"]["components"]["IC-1"]["trajectory"]
    # Day 1: open=150, arr=0, cons=100, close=50, unmet=0
    assert traj[0]["opening_inventory"] == 150.0
    assert traj[0]["closing_inventory"] == 50.0
    assert traj[0]["unmet_demand"] == 0.0
    # Day 2: open=50, arr=0, cons=50, close=0, unmet=50 -> first stockout day = 2
    assert traj[1]["consumed_units"] == 50.0
    assert traj[1]["unmet_demand"] == 50.0
    assert traj[1]["closing_inventory"] == 0.0
    # Day 3: open=0, transit=80, cons=80, close=0, unmet=20
    assert traj[2]["initial_transit_arrivals"] == 80.0
    assert traj[2]["consumed_units"] == 80.0
    assert traj[2]["unmet_demand"] == 20.0

    summary = res["unmitigated"]["components"]["IC-1"]["summary"]
    assert summary["first_stockout_day"] == 2
    assert summary["shortage_days"] == 4
    assert summary["total_unmet_units"] == 270.0
    assert len(res["unmitigated"]["components"]["IC-1"]["transit_beyond_horizon"]) == 1


def test_preexisting_inventory_insufficiency_preserved():
    """Zero disruption must still preserve pre-existing demand > supply + stock shortage."""
    req = OperationalSimulationRequest(
        horizon_days=3,
        disruption_duration_days=0,
        supply_reduction_pct=0,
        components=[
            _base_component(
                opening_inventory_units=0,
                daily_demand_units=100,
                baseline_daily_supply_units=40,
            )
        ],
    )
    res = simulate_operations(req)
    assert res["baseline"]["aggregate"]["total_unmet_units"] == 180.0
    assert res["unmitigated"]["aggregate"]["total_unmet_units"] == 180.0
    assert res["baseline"]["components"]["IC-1"]["summary"]["first_stockout_day"] == 1


# ── 16.2 Scenario Equivalence Tests ──

def test_zero_duration_and_zero_reduction_match_baseline():
    req_zero_dur = OperationalSimulationRequest(
        horizon_days=5,
        disruption_duration_days=0,
        supply_reduction_pct=80,
        components=[_base_component(opening_inventory_units=200)],
    )
    res1 = simulate_operations(req_zero_dur)
    assert res1["baseline"]["aggregate"] == res1["unmitigated"]["aggregate"]

    req_zero_red = OperationalSimulationRequest(
        horizon_days=5,
        disruption_duration_days=4,
        supply_reduction_pct=0,
        components=[_base_component(opening_inventory_units=200)],
    )
    res2 = simulate_operations(req_zero_red)
    assert res2["baseline"]["aggregate"] == res2["unmitigated"]["aggregate"]


# ── 16.3 Shared Capacity & No Phantom Supply Tests ──

def test_shared_supplier_capacity_scaling_and_determinism():
    req = OperationalSimulationRequest(
        horizon_days=3,
        disruption_duration_days=3,
        supply_reduction_pct=100,
        components=[
            _base_component(component_id="C1", opening_inventory_units=0, daily_demand_units=100, baseline_daily_supply_units=100),
            _base_component(component_id="C2", opening_inventory_units=0, daily_demand_units=100, baseline_daily_supply_units=100),
        ],
        alternative_suppliers=[
            {"supplier_id": "SUP-A", "spare_daily_capacity_units": 90, "capacity_verified": True}
        ],
        alternative_allocations=[
            {"supplier_id": "SUP-A", "component_id": "C1", "requested_daily_units": 120, "lead_time_days": 0},
            {"supplier_id": "SUP-A", "component_id": "C2", "requested_daily_units": 60, "lead_time_days": 0},
        ],
    )
    res1 = simulate_operations(req)
    res2 = simulate_operations(req)
    assert res1["mitigated"]["aggregate"] == res2["mitigated"]["aggregate"]

    # Total requested = 180/day, spare cap = 90/day -> C1 gets 60/day, C2 gets 30/day
    c1_day1 = res1["mitigated"]["components"]["C1"]["trajectory"][0]["alternative_arrivals"]
    c2_day1 = res1["mitigated"]["components"]["C2"]["trajectory"][0]["alternative_arrivals"]
    assert c1_day1 == 60.0
    assert c2_day1 == 30.0
    assert c1_day1 + c2_day1 <= 90.0


def test_missing_or_unverified_capacity_produces_zero_alternative_supply():
    req = OperationalSimulationRequest(
        horizon_days=4,
        disruption_duration_days=4,
        supply_reduction_pct=100,
        components=[_base_component(opening_inventory_units=0)],
        alternative_suppliers=[
            {"supplier_id": "SUP-UNVERIFIED", "spare_daily_capacity_units": 500, "capacity_verified": False},
            {"supplier_id": "SUP-NONE", "spare_daily_capacity_units": None, "capacity_verified": True},
        ],
        alternative_allocations=[
            {"supplier_id": "SUP-UNVERIFIED", "component_id": "IC-1", "requested_daily_units": 100, "lead_time_days": 0},
            {"supplier_id": "SUP-NONE", "component_id": "IC-1", "requested_daily_units": 100, "lead_time_days": 0},
        ],
    )
    res = simulate_operations(req)
    assert res["mitigated"]["aggregate"]["total_unmet_units"] == res["unmitigated"]["aggregate"]["total_unmet_units"]


# ── 16.4 Lead-Time Scheduling Tests ──

def test_lead_time_arrival_conventions():
    # Lead time = 3: Day 1 dispatch arrives on Day 4
    req = OperationalSimulationRequest(
        horizon_days=5,
        disruption_duration_days=5,
        supply_reduction_pct=100,
        components=[_base_component(opening_inventory_units=0)],
        alternative_suppliers=[
            {"supplier_id": "SUP-LT", "spare_daily_capacity_units": 50, "capacity_verified": True}
        ],
        alternative_allocations=[
            {"supplier_id": "SUP-LT", "component_id": "IC-1", "requested_daily_units": 50, "lead_time_days": 3, "start_day": 1, "end_day": 1}
        ],
    )
    res = simulate_operations(req)
    traj = res["mitigated"]["components"]["IC-1"]["trajectory"]
    assert traj[0]["alternative_arrivals"] == 0.0
    assert traj[1]["alternative_arrivals"] == 0.0
    assert traj[2]["alternative_arrivals"] == 0.0
    assert traj[3]["alternative_arrivals"] == 50.0  # Day 4
    assert traj[4]["alternative_arrivals"] == 0.0


# ── 16.5 BOM Bottleneck & Double-Counting Prevention Tests ──

def test_bom_bottleneck_prevents_same_day_double_counting_and_preserves_distinct_days():
    # Planned: 100 vehicles/day.
    # Comp A: 1/vehicle -> 100/day demand, opening=0, supply=0 on day 1-2? Let's use opening to stagger shortages!
    # Comp A opening = 0, supply=0 on days 1..4 (short Days 1-4)
    # Comp B opening = 200, supply=0 (short Days 3-4)
    # Days 1-2: A short 100 veh, B short 0 veh -> lost = 100/day
    # Days 3-4: A short 100 veh, B short 100 veh -> lost = 100/day (NOT 200/day!)
    req = OperationalSimulationRequest(
        horizon_days=4,
        disruption_duration_days=4,
        supply_reduction_pct=100,
        components=[
            _base_component(component_id="A", opening_inventory_units=0, daily_demand_units=100, baseline_daily_supply_units=100),
            _base_component(component_id="B", opening_inventory_units=200, daily_demand_units=200, baseline_daily_supply_units=200),
        ],
        vehicle_program_bom={
            "vehicle_program_id": "PV-1",
            "vehicle_program_name": "Compact SUV",
            "planned_daily_vehicle_units": 100,
            "daily_oem_revenue_crore": 10.0,
            "daily_oem_revenue_verified": True,
            "bom_items": [
                {"component_id": "A", "units_per_vehicle": 1},
                {"component_id": "B", "units_per_vehicle": 2},
            ],
        },
    )
    res = simulate_operations(req)
    bom_unmit = res["bom_bottleneck"]["unmitigated"]
    assert bom_unmit["planned_production_units"] == 400.0
    assert bom_unmit["total_affected_vehicle_units"] == 400.0  # Never 600!
    assert bom_unmit["affected_production_days"] == 4
    assert res["oem_revenue_at_risk"]["unmitigated"]["oem_revenue_at_risk_crore"] == 40.0


def test_bom_inconsistent_demand_rejected():
    with pytest.raises(ValueError, match="inconsistent with BOM requirement"):
        OperationalSimulationRequest(
            horizon_days=3,
            disruption_duration_days=1,
            supply_reduction_pct=50,
            components=[_base_component(component_id="A", daily_demand_units=999)],
            vehicle_program_bom={
                "vehicle_program_id": "PV-1",
                "vehicle_program_name": "SUV",
                "planned_daily_vehicle_units": 100,
                "bom_items": [{"component_id": "A", "units_per_vehicle": 2}],
            },
        )


# ── 16.6 Financial Null Safety Tests ──

def test_financial_null_safety_for_unverified_cost_and_revenue():
    req = OperationalSimulationRequest(
        horizon_days=2,
        disruption_duration_days=2,
        supply_reduction_pct=100,
        components=[
            _base_component(
                component_id="A",
                opening_inventory_units=0,
                daily_demand_units=100,
                baseline_daily_supply_units=100,
                unit_cost_inr=1000,
                unit_cost_verified=False,  # unverified!
            )
        ],
        vehicle_program_bom={
            "vehicle_program_id": "PV-1",
            "vehicle_program_name": "Hatchback",
            "planned_daily_vehicle_units": 100,
            "daily_oem_revenue_crore": 15.0,
            "daily_oem_revenue_verified": False,  # unverified!
            "bom_items": [{"component_id": "A", "units_per_vehicle": 1}],
        },
    )
    res = simulate_operations(req)
    assert res["component_value_exposure"]["unmitigated"]["total_exposed_crore"] is None
    assert res["oem_revenue_at_risk"]["unmitigated"]["oem_revenue_at_risk_crore"] is None


def test_verified_unit_cost_inr_to_crore_conversion():
    req = OperationalSimulationRequest(
        horizon_days=2,
        disruption_duration_days=2,
        supply_reduction_pct=100,
        components=[
            _base_component(
                component_id="A",
                opening_inventory_units=0,
                daily_demand_units=100,
                baseline_daily_supply_units=100,
                unit_cost_inr=50000,  # 200 unmet * 50,000 = 10,000,000 INR = 1.0 Crore
                unit_cost_verified=True,
            )
        ],
    )
    res = simulate_operations(req)
    assert res["component_value_exposure"]["unmitigated"]["total_exposed_inr"] == 10000000.0
    assert res["component_value_exposure"]["unmitigated"]["total_exposed_crore"] == 1.0


# ── 16.7 API, PDF, & Optional Alert Tests ──

def test_api_simulate_operations_endpoint_and_validation(client):
    payload = {
        "horizon_days": 5,
        "disruption_duration_days": 3,
        "supply_reduction_pct": 50,
        "components": [_base_component()],
    }
    resp = client.post("/api/v1/simulate-operations", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["simulation_type"] == "deterministic_what_if"
    assert "baseline" in data and "unmitigated" in data and "mitigated" in data
    assert "pipeline_time_ms" in data

    # Oversized horizon rejected
    bad_payload = dict(payload, horizon_days=999)
    bad_resp = client.post("/api/v1/simulate-operations", json=bad_payload)
    assert bad_resp.status_code == 422


def test_pdf_report_with_operational_simulation_extension():
    req = OperationalSimulationRequest(
        horizon_days=3,
        disruption_duration_days=2,
        supply_reduction_pct=50,
        components=[_base_component(opening_inventory_units=50)],
    )
    ops_res = simulate_operations(req)
    report = generate_report({
        "headline": "Semiconductor plant outage in Taiwan",
        "target_oem": "Maruti Suzuki",
        "risk_score": 0.65,
        "operational_simulation": ops_res,
    })
    assert report["report_url"].startswith("/static/reports/")
    assert report["data"]["operational_simulation"] is not None


def test_optional_high_risk_alert_trigger_non_blocking(client, monkeypatch):
    from api.main import _SENT_ALERT_KEYS, register_trusted_article_record

    _SENT_ALERT_KEYS.clear()
    monkeypatch.setenv("COUNTERVERSE_ALERTS_ENABLED", "true")
    hl = "China bans gallium and germanium exports halting chip production"
    prov_id = register_trusted_article_record(
        title=hl,
        source_type="human_officer_confirmed",
        independently_corroborated=True,
        confirmed_by="officer",
    )
    with patch("api.main.alert_slack", return_value=True) as mock_slack, \
         patch("api.main.alert_teams", side_effect=RuntimeError("webhook down")) as mock_teams:
        resp = client.post(
            "/api/v1/analyze-headline",
            json={"headline": hl, "engine": "fast", "trusted_provenance_id": prov_id},
        )
        assert resp.status_code == 200
        assert mock_slack.called
        assert mock_teams.called
