"""Tests for automotive sector share factor (EY-IESA Semicon India 2.0: 16%)."""

import re
import sys
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from scripts.sensitivity_auto_share import run_auto_share_sensitivity
from src.config import settings
from src.grounding_graph import EXPECTED_GRAPH_HASH, _compute_graph_hash, build_grounding_graph
from src.module_c_causal import calculate_deterministic_risk_score, simulate_causal_impact
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import (
    AUTO_SECTOR_SHARE,
    DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
    OEM_PROFILES,
    SUPPORTED_OEM_COMPANIES,
    calculate_pcar,
    calculate_pcar_by_company,
)


def test_auto_sector_share_configured_with_source():
    assert settings.auto_sector_share == pytest.approx(0.16)
    assert settings.auto_sector_share_low == pytest.approx(0.10)
    assert settings.auto_sector_share_high == pytest.approx(0.25)
    assert "EY-IESA" in settings.auto_sector_share_source
    assert "Semicon India 2.0" in settings.auto_sector_share_source
    assert AUTO_SECTOR_SHARE == pytest.approx(0.16)


def test_base_spend_equals_formula_with_auto_share():
    probs = simulate_causal_impact({"is_disruption": True, "severity": 3, "duration_days": 90})
    mc = run_monte_carlo(probs, n_samples=10000, random_seed=42)
    # Default mode is UNAVAILABLE for top-down Comtrade allocation
    default_maruti = calculate_pcar(mc, company_name="Maruti Suzuki", random_seed=42)
    assert default_maruti["pcar_mode"] == "UNAVAILABLE"
    assert default_maruti["allocation_status"] == "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
    assert default_maruti["pcar_95_crore"] is None

    macro = calculate_pcar(
        mc,
        company_name="Entire Indian Automotive Industry",
        random_seed=42,
        calculation_mode="SCENARIO",
    )
    assert macro["effective_base_crore"] == pytest.approx(
        round(DEFAULT_COMTRADE_HS8542_BASELINE_CRORE * 0.16, 2)
    )

    for oem in SUPPORTED_OEM_COMPANIES:
        prof = OEM_PROFILES[oem]
        expected_base = round(
            DEFAULT_COMTRADE_HS8542_BASELINE_CRORE * 0.16 * prof["market_share"] * prof["dependency_ratio"],
            2,
        )
        direct = calculate_pcar(mc, company_name=oem, random_seed=42, calculation_mode="SCENARIO")
        scaled = calculate_pcar_by_company(oem, macro)
        assert direct["effective_base_crore"] == pytest.approx(expected_base)
        assert scaled["effective_base_crore"] == pytest.approx(expected_base)


def test_frontend_and_backend_base_spend_match_for_all_4_oems():
    mock_ts = (_PROJECT_ROOT / "src" / "data" / "mockData.ts").read_text(encoding="utf-8")
    pcar_math_ts = (_PROJECT_ROOT / "src" / "utils" / "pcarMath.ts").read_text(encoding="utf-8")
    assert "AUTO_SECTOR_SHARE = 0.16" in mock_ts
    assert "AUTO_SECTOR_SHARE = 0.16" in pcar_math_ts
    assert "macroBaseline * autoSectorShare * share" in pcar_math_ts
    assert "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE" in mock_ts

    key_map = {
        "Maruti Suzuki": "maruti",
        "Hyundai India": "hyundai",
        "Tata Motors": "tata",
        "Mahindra": "mahindra",
    }
    probs = simulate_causal_impact({"is_disruption": True, "severity": 2, "duration_days": 45})
    mc = run_monte_carlo(probs, n_samples=1000, random_seed=42)

    for oem, ts_key in key_map.items():
        backend = calculate_pcar(mc, company_name=oem, random_seed=42, calculation_mode="SCENARIO")
        m_null = re.search(
            rf"{ts_key}:\s*\{{[^}}]*allocatedBaselineCr:\s*null",
            mock_ts,
            re.DOTALL,
        )
        assert m_null is not None, f"Expected allocatedBaselineCr: null for {ts_key} in mockData.ts"
        m = re.search(
            rf"{ts_key}:\s*\{{[^}}]*scenarioBaselineCr:\s*(\d+)",
            mock_ts,
            re.DOTALL,
        )
        assert m is not None, f"Could not find scenarioBaselineCr for {ts_key} in mockData.ts"
        fe_base = int(m.group(1))
        assert fe_base == round(backend["effective_base_crore"])


def test_sensitivity_ordering_low_lt_default_lt_high():
    res = run_auto_share_sensitivity()
    for oem in SUPPORTED_OEM_COMPANIES:
        row = res["oems"][oem]
        assert row["low"]["effective_base_crore"] < row["default"]["effective_base_crore"] < row["high"]["effective_base_crore"]
        assert row["low"]["mean_loss_crore"] < row["default"]["mean_loss_crore"] < row["high"]["mean_loss_crore"]
        assert row["low"]["pcar_95_crore"] < row["default"]["pcar_95_crore"] < row["high"]["pcar_95_crore"]


def test_risk_score_and_graph_hash_unchanged():
    assert _compute_graph_hash(build_grounding_graph()) == EXPECTED_GRAPH_HASH == "31f67108669b9208"
    r = calculate_deterministic_risk_score({
        "headline": "China restricts gallium exports",
        "component": "Gallium",
        "region": "China",
        "severity": 3,
        "is_disruption": True,
    })
    assert r["risk_level"] == "HIGH"
    assert r["risk_score"] >= 0.60
