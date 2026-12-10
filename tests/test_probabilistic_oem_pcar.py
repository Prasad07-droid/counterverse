# -*- coding: utf-8 -*-
"""Tests for independent HS 8112/8541/8542 trade exposure and probabilistic OEM-level PCaR without BOM."""

import numpy as np
from fastapi.testclient import TestClient

from api.main import app, _compute_graph_hash
from src.grounding_graph import get_grounding_graph
from src.module_e_pcar import calculate_pcar
from src.oem_probabilistic_pcar import (
    estimate_all_oems_probabilistic_pcar,
    get_reconciled_hs_trade_exposure,
)


def test_independent_hs_trade_exposure_without_bom():
    for code in ("8112", "8541", "8542"):
        res = get_reconciled_hs_trade_exposure(hs_code=code)
        assert res["available"] is True
        assert res["hs_code"] == code
        assert res["annual_india_import_crore"] > 0
        assert res["daily_india_import_crore"] > 0
        assert res["national_import_label"] == "INDIA_WIDE_IMPORT_EXPOSURE"


def test_probabilistic_oem_estimation_all_four_oems_without_bom():
    res = estimate_all_oems_probabilistic_pcar(hs_code="8542", disruption_duration_days=14, severity_score=0.65)
    oems = res["oems"]
    assert set(oems.keys()) == {"Maruti Suzuki", "Tata Motors", "Hyundai India", "Mahindra"}
    for name, item in oems.items():
        assert item["pcar_mode"] == "PROBABILISTIC_PUBLIC_ESTIMATE"
        assert item["bom_required"] is False
        assert item["is_verified_procurement"] is False
        assert item["mc_n_samples"] == 10000
        assert item["mc_random_seed"] == 42
        assert item["estimated_horizon_exposure_crore"] > 0
        assert item["mean_loss_crore"] > 0
        assert item["pcar_95_crore"] >= item["mean_loss_crore"]
        # Multi-factor allocation differs from raw PV market share (41.7% for Maruti, 13.9% for Tata)
        if name == "Maruti Suzuki":
            assert item["oem_allocation_share_pct"] != 41.7
        if name == "Tata Motors":
            assert item["oem_allocation_share_pct"] != 13.9


def test_calculate_pcar_defaults_to_probabilistic_without_bom():
    samples = np.full(10000, 15.0)
    res = calculate_pcar(samples, company_name="Maruti Suzuki")
    assert res["pcar_mode"] == "PROBABILISTIC_PUBLIC_ESTIMATE"
    assert res["mean_loss_crore"] is not None and res["mean_loss_crore"] > 0
    assert res["pcar_95_crore"] is not None and res["pcar_95_crore"] >= res["mean_loss_crore"]


def test_trade_exposure_and_oem_estimates_api_endpoints():
    client = TestClient(app)
    r_trade = client.get("/api/v1/trade/exposure?hs_code=8541")
    assert r_trade.status_code == 200
    assert r_trade.json()["hs_code"] == "8541"
    assert r_trade.json()["annual_india_import_crore"] > 0

    r_oem = client.get("/api/v1/pcar/oem-estimates?hs_code=8112&duration_days=14")
    assert r_oem.status_code == 200
    data = r_oem.json()
    assert data["hs_code"] == "8112"
    assert len(data["oems"]) == 4


def test_grounding_graph_hash_preserved():
    G = get_grounding_graph()
    assert _compute_graph_hash(G) == "31f67108669b9208"


def test_module_f_boundary_validation_regression():
    client = TestClient(app)

    def _post(overrides):
        base = {
            "horizon_days": 30,
            "disruption_duration_days": 14,
            "supply_reduction_pct": 60,
            "components": [
                {
                    "component_id": "IC-8542",
                    "component_name": "MCU",
                    "opening_inventory_units": 2400,
                    "daily_demand_units": 400,
                    "baseline_daily_supply_units": 400,
                    "affected_supply_share": 0.80,
                    "initial_in_transit_shipments": [],
                    "unit_cost_inr": 1850,
                    "unit_cost_verified": True,
                }
            ],
            "alternative_suppliers": [],
            "alternative_allocations": [],
        }
        base.update(overrides)
        return client.post("/api/v1/simulate-operations", json=base)

    assert _post({"horizon_days": 1, "disruption_duration_days": 0}).status_code == 200
    assert _post({"horizon_days": 60, "disruption_duration_days": 60}).status_code == 200
    assert _post({"horizon_days": 0, "disruption_duration_days": 0}).status_code == 422
    assert _post({"horizon_days": 10, "disruption_duration_days": 15}).status_code == 422
    assert _post({"supply_reduction_pct": 100.1}).status_code == 422
    assert _post({"components": [{"component_id": "IC-8542", "component_name": "MCU", "opening_inventory_units": 100, "daily_demand_units": 10, "baseline_daily_supply_units": 10, "affected_supply_share": 80}]}).status_code == 422
    assert _post({"components": [{"component_id": "IC-8542", "component_name": "MCU", "opening_inventory_units": -5, "daily_demand_units": 10, "baseline_daily_supply_units": 10, "affected_supply_share": 0.5}]}).status_code == 422


def test_empty_headline_rejected_by_signal_endpoint():
    client = TestClient(app)
    r = client.post("/api/v1/signal", json={"headline": "   ", "engine": "fast"})
    assert r.status_code in (400, 422)
