"""
Module E: Procurement Cost-at-Risk Engine (Dummy Implementation for Phase 1)

This module calculates the Procurement Cost-at-Risk (PCaR) in financial terms
based on the Monte Carlo production drop distribution and calibration constants.
"""

import time
from typing import Optional, Dict, Any
import numpy as np
import logging

try:
    from src.config import settings as _settings
    AUTO_SECTOR_SHARE: float = float(getattr(_settings, "auto_sector_share", 0.16))
    AUTO_SECTOR_SHARE_SOURCE: str = str(
        getattr(
            _settings,
            "auto_sector_share_source",
            "EY-IESA, 'Semicon India 2.0: From capacity creation to ecosystem leadership' (Automotive = 16% of India semiconductor demand)",
        )
    )
except Exception:
    AUTO_SECTOR_SHARE = 0.16
    AUTO_SECTOR_SHARE_SOURCE = "EY-IESA, 'Semicon India 2.0: From capacity creation to ecosystem leadership' (Automotive = 16% of India semiconductor demand)"

logger = logging.getLogger(__name__)

# Sourced from UN Comtrade (India Imports HS 8542, 2022 Full Year: $16.12B USD @ 83.0 INR/USD = ₹1,33,814.34 Crore)
DEFAULT_COMTRADE_HS8542_BASELINE_CRORE = 133814.34

METRIC_VERSION = "2.0.0"

# UN Comtrade Sourced Data Provenance Metadata
COMTRADE_DATA_PROVENANCE = {
    "reporter": "India (699)",
    "flow": "Imports",
    "hs_code": "8542",
    "period_vintage": "2022 Full Year",
    "retrieval_date": "2026-09-05",
    "storage_type": "static_cache",
    "disclaimer": "Comtrade values are trade-data proxies, not OEM procurement spend. HS 8112 is a broad basket (gallium, germanium, hafnium, indium, niobium, rhenium, thallium), not pure gallium/germanium.",
}

# Standard PCaR Calculation & Scenario Modeling Assumptions
PCAR_ASSUMPTIONS = {
    "metric_version": METRIC_VERSION,
    "pcar_definition": "PCaR(q) = q-th percentile of total stressed procurement exposure",
    "formula": "drop_pct * effective_base_crore * spot_premium_multiplier U[1.3, 2.8]",
    "effective_base_formula": "HS8542_baseline * auto_sector_share * market_share * dependency_ratio",
    "auto_sector_share": AUTO_SECTOR_SHARE,
    "auto_sector_share_source": AUTO_SECTOR_SHARE_SOURCE,
    "spot_premium_distribution": "Uniform[1.3, 2.8] (spot market surge premium included)",
    "extra_procurement_cost_definition": "Premium-only component: drop_pct * effective_base_crore * (spot_premium_multiplier - 1.0)",
    "industry_baseline_crore": DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
    "usd_inr_rate": 83.0,
    "risk_score_interpretation": "Ordinal prioritization index [0.0, 1.0], not an empirical probability",
    "mc_distribution_type": "Beta distribution parameterized by shock severity & duration (calibrated scenario assumptions, not econometrically fitted)",
    "four_state_probabilities": "Model-assigned heuristic posteriors, not calibrated frequentist probabilities",
    "data_vintage": "UN Comtrade 2022 Full Year (India Imports HS 8542)",
}

# Sourced OEM Profiles: SIAM FY2023-24 Passenger Vehicle Market Shares & Component Chain Dependencies
# Formula: Company Base Spend = Industry Baseline × Market Share (%) × Chain Dependency Ratio (%)
OEM_PROFILES = {
    "Maruti Suzuki": {
        "market_share": 0.417,         # SIAM FY24: 41.7% Passenger Vehicle market share
        "dependency_ratio": 0.38,      # Estimated BOM share of microcontrollers / ECU ICs in powertrain & cabin
        "description": "India's largest automaker; high-volume mass-market PV"
    },
    "Hyundai India": {
        "market_share": 0.146,         # SIAM FY24: 14.6% PV market share
        "dependency_ratio": 0.42,      # High electronics penetration (ADAS, digital cockpit, dual displays)
        "description": "Second largest PV maker; higher electronic component density"
    },
    "Tata Motors": {
        "market_share": 0.139,         # SIAM FY24: 13.9% PV market share (plus EV leadership ~70% EV share)
        "dependency_ratio": 0.45,      # High EV inverter/BMS and connected telematics exposure
        "description": "EV market leader (~70% EV share); high semiconductor intensity"
    },
    "Mahindra": {
        "market_share": 0.112,         # SIAM FY24: 11.2% PV (SUV market leader)
        "dependency_ratio": 0.44,      # Advanced electronic architecture in modern SUV platforms
        "description": "SUV market leader; heavily impacted in 2021 chip crisis"
    },
    "Entire Indian Automotive Industry": {
        "market_share": 1.000,
        "dependency_ratio": 1.00,
        "description": "Macro-level aggregate Indian automotive semiconductor import exposure"
    }
}

# OEM Revenue Realization Assumptions (FY2023-24 Baseline)
# NOTE: These values are assumed industry-average realizations based on 
# publicly reported FY23-24 revenue and vehicle volume data from annual reports.
# They are modeled estimates for academic demonstration, not certified audited figures.
OEM_REALIZATION_LAKH_PER_UNIT = {
    "Maruti Suzuki": 6.2,    # Mass-market PV segment blend
    "Tata Motors": 8.8,      # Commercial vehicle + PV blend
    "Mahindra": 11.4,        # SUV / higher ASP vehicle blend
    "Hyundai India": 7.9,    # Mid-market PV segment blend
    "Industry Average": 7.5  # Weighted industry average (default)
}

def calculate_pcar(
    mc_samples: np.ndarray,
    baseline_revenue_crore: float = DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
    company_name: str = "Maruti Suzuki",
    baseline_output_value_crore: float = None,
    random_seed: Optional[int] = None,
    auto_sector_share: Optional[float] = None,
    calculation_mode: Optional[str] = None,
    hs_code: str = "8542",
    disruption_duration_days: int = 14,
    severity_score: float = 0.65,
) -> dict:
    """
    Calculates Procurement Cost-at-Risk (PCaR) metrics based on simulated production drop samples.

    Methodology Governance:
      - When called with the default India-wide baseline and without an explicit override,
        computes a probabilistic OEM-level financial estimate (``PROBABILISTIC_PUBLIC_ESTIMATE``)
        using reconciled TradeStat + UN Comtrade data, multi-factor OEM allocation (SIAM share,
        production volume, semiconductor intensity, dependency ratio), and 10,000-draw Monte Carlo
        (seed=42) without requiring confidential BOM data.
      - When ``calculation_mode="CUSTOM_BOM"`` or ``"SCENARIO"`` is passed, computes the
        corresponding BOM-backed or explicit scenario metrics.
    """
    logger.info(f"Calculating PCaR metrics for enterprise: {company_name}...")
    
    # Handle dict or MonteCarloResult input gracefully
    if isinstance(mc_samples, dict) and "samples" in mc_samples:
        samples_array = np.asarray(mc_samples["samples"])
    else:
        samples_array = np.asarray(mc_samples)
    
    # Resolve company allocation factors
    profile = OEM_PROFILES.get(company_name, OEM_PROFILES["Maruti Suzuki"])
    market_share = profile["market_share"]
    dependency_ratio = profile["dependency_ratio"]
    is_comtrade_default = abs(float(baseline_revenue_crore) - DEFAULT_COMTRADE_HS8542_BASELINE_CRORE) < 1.0
    if calculation_mode is None:
        effective_mode = "PROBABILISTIC_PUBLIC_ESTIMATE" if is_comtrade_default else "SCENARIO"
    else:
        effective_mode = str(calculation_mode).strip().upper()
        if effective_mode not in {"UNAVAILABLE", "SCENARIO", "CUSTOM_BOM", "PROBABILISTIC_PUBLIC_ESTIMATE"}:
            raise ValueError(f"Unsupported calculation_mode '{calculation_mode}'")

    if effective_mode == "PROBABILISTIC_PUBLIC_ESTIMATE":
        from src.oem_probabilistic_pcar import estimate_oem_probabilistic_pcar
        prob = estimate_oem_probabilistic_pcar(
            company_name=company_name,
            hs_code=hs_code,
            disruption_duration_days=disruption_duration_days,
            severity_score=severity_score,
            n_samples=max(1000, len(samples_array)) if len(samples_array) > 0 else 10000,
            random_seed=random_seed if random_seed is not None else 42,
        )
        if prob.get("pcar_mode") != "UNAVAILABLE":
            return {
                "company_name": prob["company_name"],
                "hs_code": prob["hs_code"],
                "hs_description": prob["hs_description"],
                "pcar_mode": "PROBABILISTIC_PUBLIC_ESTIMATE",
                "evidence_status": "PROBABILISTIC_ESTIMATE",
                "is_verified_procurement": False,
                "allocation_status": prob["allocation_status"],
                "automotive_end_use_status": "PROBABILISTIC_BENCHMARK_DISTRIBUTION",
                "national_import_label": "INDIA_WIDE_IMPORT_EXPOSURE",
                "scenario_label": "PROBABILISTIC ESTIMATE (PUBLIC DATA & PROXIES — NOT VERIFIED BOM)",
                "confidence_classification": prob["confidence_classification"],
                "auto_sector_share": prob["auto_end_use_share_mode_pct"] / 100.0,
                "auto_sector_share_pct": prob["auto_end_use_share_mode_pct"],
                "auto_sector_share_source": prob["auto_end_use_source"],
                "market_share_pct": round(market_share * 100, 1),
                "dependency_ratio_pct": round(dependency_ratio * 100, 1),
                "oem_allocation_share_pct": prob["oem_allocation_share_pct"],
                "oem_allocation_details": prob["oem_allocation_details"],
                "effective_base_crore": prob["estimated_horizon_exposure_crore"],
                "estimated_daily_exposure_crore": prob["estimated_daily_exposure_crore"],
                "estimated_horizon_exposure_crore": prob["estimated_horizon_exposure_crore"],
                "estimated_annual_exposure_crore": prob["estimated_annual_exposure_crore"],
                "industry_baseline_crore": prob["annual_india_import_crore"],
                "mean_loss_crore": prob["mean_loss_crore"],
                "median_loss_crore": prob["p50_loss_crore"],
                "pcar_95_crore": prob["pcar_95_crore"],
                "pcar_99_crore": prob["pcar_99_crore"],
                "worst_case_loss_crore": prob["pcar_99_crore"],
                "uncertainty_range_crore": prob["uncertainty_range_crore"],
                "extra_procurement_cost_mean_crore": round(prob["mean_loss_crore"] * (1.05 / 2.05), 2),
                "extra_procurement_cost_median_crore": round(prob["p50_loss_crore"] * (1.05 / 2.05), 2),
                "extra_procurement_cost_p95_crore": round(prob["pcar_95_crore"] * (1.05 / 2.05), 2),
                "extra_procurement_cost_p99_crore": round(prob["pcar_99_crore"] * (1.05 / 2.05), 2),
                "extra_procurement_cost_worst_case_crore": round(prob["pcar_99_crore"] * (1.05 / 2.05), 2),
                "lost_output_value_mean_crore": None,
                "lost_output_value_median_crore": None,
                "lost_output_value_p95_crore": None,
                "lost_output_value_p99_crore": None,
                "lost_output_value_worst_case_crore": None,
                "lost_output_value_status": "not_calculated_missing_output_value_baseline",
                "estimation_basis": prob["estimation_basis"],
                "assumptions": {**PCAR_ASSUMPTIONS, **prob["assumptions"]},
                "data_source": prob["data_source"],
                "trade_period": prob["trade_period"],
                "currency": "INR Crore",
                "spot_premium_range": prob["spot_premium_range"],
                "metric_version": METRIC_VERSION,
                "data_provenance": dict(COMTRADE_DATA_PROVENANCE),
                "_loss_samples": None,
                "_extra_procurement_cost_samples": None,
                "_lost_output_value_samples": None,
            }

    is_maruti = "maruti" in str(company_name).lower()
    if effective_mode == "UNAVAILABLE":
        allocation_status = (
            "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
            if is_maruti
            else "OEM_SPECIFIC_ALLOCATION_UNAVAILABLE"
        )
        return {
            "company_name": company_name,
            "pcar_mode": "UNAVAILABLE",
            "evidence_status": "UNAVAILABLE",
            "allocation_status": allocation_status,
            "automotive_end_use_status": "AUTOMOTIVE_END_USE_SHARE_UNAVAILABLE",
            "national_import_label": "INDIA_WIDE_IMPORT_EXPOSURE",
            "scenario_label": None,
            "allocation_unavailable_reason": (
                "India-wide HS 8542 imports (Rs 1,33,814.34 Cr) represent multi-industry national import "
                "exposure, not verified OEM procurement. Provide Custom BOM data or explicitly enable "
                "Scenario mode for unverified what-if modelling."
            ),
            "auto_sector_share": None,
            "auto_sector_share_pct": None,
            "auto_sector_share_source": AUTO_SECTOR_SHARE_SOURCE,
            "market_share_pct": round(market_share * 100, 1),
            "dependency_ratio_pct": round(dependency_ratio * 100, 1),
            "effective_base_crore": None,
            "industry_baseline_crore": float(round(baseline_revenue_crore, 2)),
            "mean_loss_crore": None,
            "median_loss_crore": None,
            "pcar_95_crore": None,
            "pcar_99_crore": None,
            "worst_case_loss_crore": None,
            "extra_procurement_cost_mean_crore": None,
            "extra_procurement_cost_median_crore": None,
            "extra_procurement_cost_p95_crore": None,
            "extra_procurement_cost_p99_crore": None,
            "extra_procurement_cost_worst_case_crore": None,
            "lost_output_value_mean_crore": None,
            "lost_output_value_median_crore": None,
            "lost_output_value_p95_crore": None,
            "lost_output_value_p99_crore": None,
            "lost_output_value_worst_case_crore": None,
            "mean_loss_pct": None,
            "pcar_95_pct": None,
            "worst_case_pct": None,
            "output_value_baseline_crore": (
                float(round(baseline_output_value_crore, 2))
                if baseline_output_value_crore is not None else None
            ),
            "output_value_status": (
                "unavailable_without_output_baseline"
                if baseline_output_value_crore is None
                else "unavailable_missing_oem_allocation"
            ),
            "currency": "INR Crore",
            "spot_premium_range": [1.3, 2.8],
            "metric_version": METRIC_VERSION,
            "assumptions": PCAR_ASSUMPTIONS,
            "data_provenance": COMTRADE_DATA_PROVENANCE,
            "_loss_samples": None,
            "_extra_procurement_cost_samples": None,
            "_lost_output_value_samples": None,
        }

    if auto_sector_share is None:
        effective_auto_share = AUTO_SECTOR_SHARE if is_comtrade_default else 1.0
    else:
        effective_auto_share = float(auto_sector_share)
    effective_base_crore = baseline_revenue_crore * effective_auto_share * market_share * dependency_ratio
    
    # Convert percentage drop to fraction
    drop_fractions = samples_array / 100.0
    
    # Resolve seed isolation via local RandomState
    if random_seed is not None:
        rng = np.random.RandomState(random_seed)
    elif isinstance(mc_samples, dict) and mc_samples.get("random_seed") is not None:
        rng = np.random.RandomState(mc_samples["random_seed"])
    else:
        rng = np.random.RandomState()

    # Generate stochastic Spot Premium Multiplier (between 1.3 and 2.8)
    premium_multiplier_samples = rng.uniform(low=1.3, high=2.8, size=len(samples_array))
    
    # Existing protected metric: total stressed procurement exposure.
    loss_samples = drop_fractions * effective_base_crore * premium_multiplier_samples

    # Additive decomposition: only the premium above the baseline price is an
    # extra procurement cost. This reuses the exact existing random draws.
    extra_procurement_cost_samples = (
        drop_fractions * effective_base_crore * (premium_multiplier_samples - 1.0)
    )

    # Procurement spend is not an output/revenue baseline. Do not relabel it as
    # lost output. Compute this metric only when a caller supplies that baseline.
    lost_output_value_samples = None
    if baseline_output_value_crore is not None:
        if baseline_output_value_crore < 0:
            raise ValueError("baseline_output_value_crore must be non-negative")
        output_scope_factor = market_share if company_name != "Entire Indian Automotive Industry" else 1.0
        effective_output_value_crore = baseline_output_value_crore * output_scope_factor
        lost_output_value_samples = drop_fractions * effective_output_value_crore

    metrics = {
        "company_name": company_name,
        "pcar_mode": effective_mode,
        "evidence_status": "SCENARIO" if effective_mode == "SCENARIO" else "SOURCE_BASED_ESTIMATE",
        "allocation_status": (
            "SCENARIO_ASSUMPTION_ONLY" if effective_mode == "SCENARIO" else "CUSTOM_BOM_VERIFIED_INPUTS"
        ),
        "automotive_end_use_status": (
            "SCENARIO_BENCHMARK_ONLY" if effective_mode == "SCENARIO" else "CUSTOM_BOM_BASELINE"
        ),
        "national_import_label": "INDIA_WIDE_IMPORT_EXPOSURE",
        "scenario_label": "SCENARIO — NOT VERIFIED PROCUREMENT" if effective_mode == "SCENARIO" else None,
        "auto_sector_share": float(effective_auto_share),
        "auto_sector_share_pct": round(effective_auto_share * 100, 1),
        "auto_sector_share_source": AUTO_SECTOR_SHARE_SOURCE,
        "market_share_pct": round(market_share * 100, 1),
        "dependency_ratio_pct": round(dependency_ratio * 100, 1),
        "effective_base_crore": float(round(effective_base_crore, 2)),
        "industry_baseline_crore": float(round(baseline_revenue_crore, 2)),
        "mean_loss_crore": float(np.mean(loss_samples)),
        "median_loss_crore": float(np.median(loss_samples)),
        "pcar_95_crore": float(np.percentile(loss_samples, 95)),
        "pcar_99_crore": float(np.percentile(loss_samples, 99)),
        "worst_case_loss_crore": float(np.max(loss_samples)),
        "extra_procurement_cost_mean_crore": float(np.mean(extra_procurement_cost_samples)),
        "extra_procurement_cost_median_crore": float(np.median(extra_procurement_cost_samples)),
        "extra_procurement_cost_p95_crore": float(np.percentile(extra_procurement_cost_samples, 95)),
        "extra_procurement_cost_p99_crore": float(np.percentile(extra_procurement_cost_samples, 99)),
        "extra_procurement_cost_worst_case_crore": float(np.max(extra_procurement_cost_samples)),
        "lost_output_value_mean_crore": (
            float(np.mean(lost_output_value_samples)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_median_crore": (
            float(np.median(lost_output_value_samples)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_p95_crore": (
            float(np.percentile(lost_output_value_samples, 95)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_p99_crore": (
            float(np.percentile(lost_output_value_samples, 99)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_worst_case_crore": (
            float(np.max(lost_output_value_samples)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_status": (
            "calculated_from_caller_supplied_output_baseline"
            if lost_output_value_samples is not None
            else "not_calculated_missing_output_value_baseline"
        ),
        "allocation_formula": "Comtrade x Auto Share x Market Share x DR",
        "data_provenance": dict(COMTRADE_DATA_PROVENANCE),
        "metric_version": METRIC_VERSION,
        "assumptions": dict(PCAR_ASSUMPTIONS),
        "_loss_samples": loss_samples,
        "_extra_procurement_cost_samples": extra_procurement_cost_samples,
        "_lost_output_value_samples": lost_output_value_samples,
    }
    
    logger.info(f"Calculated PCaR 95% for {company_name}: ₹{metrics['pcar_95_crore']:,.0f} Crore (Base: ₹{effective_base_crore:,.0f} Cr)")
    return metrics


SUPPORTED_OEM_COMPANIES = ["Maruti Suzuki", "Tata Motors", "Mahindra", "Hyundai India"]

COMPANY_SYNONYMS = {
    "maruti suzuki": "Maruti Suzuki",
    "maruti": "Maruti Suzuki",
    "msil": "Maruti Suzuki",
    "tata motors": "Tata Motors",
    "tata": "Tata Motors",
    "tml": "Tata Motors",
    "mahindra": "Mahindra",
    "m&m": "Mahindra",
    "mahindra & mahindra": "Mahindra",
    "hyundai india": "Hyundai India",
    "hyundai": "Hyundai India",
    "hmil": "Hyundai India",
}


def calculate_pcar_by_company(
    company_name: str,
    macro_pcar_result: dict
) -> dict:
    """
    Calculates company-specific Procurement Cost-at-Risk (PCaR) from macro/aggregate industry PCaR.
    
    Formula (identical to macro formulation scaled by company allocation factors):
      Company Base Spend = Industry Baseline × Market Share (%) × Dependency Ratio (%)
      Company Loss = Macro Loss × Market Share (%) × Dependency Ratio (%)
    
    Args:
        company_name: Target automaker. Must be one of:
                      ['Maruti Suzuki', 'Tata Motors', 'Mahindra', 'Hyundai India'].
        macro_pcar_result: Return dictionary from macro-level calculate_pcar()
                           (e.g., company_name='Entire Indian Automotive Industry').
    
    Returns:
        A dictionary containing company-specific PCaR metrics, market share, dependency ratio,
        and VaR percentiles (95% and 99%).
    """
    # 1. Normalize and validate company name
    norm_key = str(company_name).strip().lower()
    canonical_name = COMPANY_SYNONYMS.get(norm_key)
    if not canonical_name:
        for sup in SUPPORTED_OEM_COMPANIES:
            if sup.lower() == norm_key:
                canonical_name = sup
                break
    if not canonical_name:
        raise ValueError(
            f"Unsupported company '{company_name}'. "
            f"Must be one of {SUPPORTED_OEM_COMPANIES}."
        )

    if macro_pcar_result.get("pcar_mode") == "PROBABILISTIC_PUBLIC_ESTIMATE":
        return calculate_pcar(
            mc_samples=np.zeros(int(macro_pcar_result.get("mc_n_samples", 10000))),
            company_name=canonical_name,
            calculation_mode="PROBABILISTIC_PUBLIC_ESTIMATE",
            hs_code=str(macro_pcar_result.get("hs_code", "8542")),
            random_seed=int(macro_pcar_result.get("mc_random_seed", 42)),
        )

    # 2. Retrieve OEM profile allocation parameters
    profile = OEM_PROFILES[canonical_name]
    market_share = profile["market_share"]
    dependency_ratio = profile["dependency_ratio"]
    allocation_factor = market_share * dependency_ratio

    # 3. Retrieve baseline turnover and auto sector share
    industry_baseline = float(
        macro_pcar_result.get(
            "industry_baseline_crore",
            macro_pcar_result.get("effective_base_crore") or DEFAULT_COMTRADE_HS8542_BASELINE_CRORE
        )
    )
    is_maruti = "maruti" in canonical_name.lower()
    if (
        macro_pcar_result.get("pcar_mode") == "UNAVAILABLE"
        or macro_pcar_result.get("pcar_95_crore") is None
    ):
        allocation_status = (
            "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
            if is_maruti
            else "OEM_SPECIFIC_ALLOCATION_UNAVAILABLE"
        )
        return {
            "company_name": canonical_name,
            "pcar_mode": "UNAVAILABLE",
            "evidence_status": "UNAVAILABLE",
            "allocation_status": allocation_status,
            "automotive_end_use_status": macro_pcar_result.get(
                "automotive_end_use_status", "AUTOMOTIVE_END_USE_SHARE_UNAVAILABLE"
            ),
            "national_import_label": "INDIA_WIDE_IMPORT_EXPOSURE",
            "scenario_label": None,
            "allocation_unavailable_reason": macro_pcar_result.get(
                "allocation_unavailable_reason",
                "OEM-specific rupee PCaR UNAVAILABLE — procurement/BOM evidence required.",
            ),
            "auto_sector_share": None,
            "auto_sector_share_pct": None,
            "auto_sector_share_source": macro_pcar_result.get("auto_sector_share_source", AUTO_SECTOR_SHARE_SOURCE),
            "market_share_pct": round(market_share * 100, 1),
            "dependency_ratio_pct": round(dependency_ratio * 100, 1),
            "allocation_factor": round(allocation_factor, 4),
            "effective_base_crore": None,
            "industry_baseline_crore": float(round(industry_baseline, 2)),
            "mean_loss_crore": None,
            "median_loss_crore": None,
            "pcar_95_crore": None,
            "pcar_99_crore": None,
            "worst_case_loss_crore": None,
            "extra_procurement_cost_mean_crore": None,
            "extra_procurement_cost_median_crore": None,
            "extra_procurement_cost_p95_crore": None,
            "extra_procurement_cost_p99_crore": None,
            "extra_procurement_cost_worst_case_crore": None,
            "lost_output_value_mean_crore": None,
            "lost_output_value_median_crore": None,
            "lost_output_value_p95_crore": None,
            "lost_output_value_p99_crore": None,
            "lost_output_value_worst_case_crore": None,
            "lost_output_value_status": "unavailable_missing_oem_allocation",
            "allocation_formula": "UNAVAILABLE — procurement/BOM evidence required",
            "data_provenance": macro_pcar_result.get("data_provenance", dict(COMTRADE_DATA_PROVENANCE)),
            "metric_version": METRIC_VERSION,
            "assumptions": macro_pcar_result.get("assumptions", dict(PCAR_ASSUMPTIONS)),
            "macro_reference": {
                "macro_mean_loss_crore": None,
                "macro_pcar_95_crore": None,
                "macro_pcar_99_crore": None,
            },
        }

    raw_auto_share = macro_pcar_result.get("auto_sector_share")
    auto_sector_share = float(AUTO_SECTOR_SHARE if raw_auto_share is None else raw_auto_share)
    effective_company_base = industry_baseline * auto_sector_share * allocation_factor

    # 4. Calculate company PCaR using the SAME formula as macro PCaR
    # If raw macro loss samples are available, derive empirical percentiles directly:
    if "_loss_samples" in macro_pcar_result and macro_pcar_result["_loss_samples"] is not None:
        macro_samples = np.asarray(macro_pcar_result["_loss_samples"])
        company_samples = macro_samples * allocation_factor
        mean_loss = float(np.mean(company_samples))
        median_loss = float(np.median(company_samples))
        pcar_95 = float(np.percentile(company_samples, 95))
        pcar_99 = float(np.percentile(company_samples, 99))
        worst_case = float(np.max(company_samples))
    else:
        # Scale scalar macro percentiles by the exact linear factor (market_share * dependency_ratio)
        macro_mean = float(macro_pcar_result.get("mean_loss_crore", 0.0))
        macro_median = float(macro_pcar_result.get("median_loss_crore", macro_mean))
        macro_p95 = float(macro_pcar_result.get("pcar_95_crore", 0.0))
        macro_p99 = float(macro_pcar_result.get("pcar_99_crore", 0.0))
        macro_worst = float(macro_pcar_result.get("worst_case_loss_crore", macro_p99))

        mean_loss = macro_mean * allocation_factor
        median_loss = macro_median * allocation_factor
        pcar_95 = macro_p95 * allocation_factor
        pcar_99 = macro_p99 * allocation_factor
        worst_case = macro_worst * allocation_factor
        company_samples = None

    # Additive procurement-premium decomposition, scaled with the same company
    # procurement allocation factor as the protected PCaR metrics.
    macro_extra_samples = macro_pcar_result.get("_extra_procurement_cost_samples")
    if macro_extra_samples is not None:
        company_extra_samples = np.asarray(macro_extra_samples) * allocation_factor
        extra_metrics = {
            "extra_procurement_cost_mean_crore": float(round(np.mean(company_extra_samples), 2)),
            "extra_procurement_cost_median_crore": float(round(np.median(company_extra_samples), 2)),
            "extra_procurement_cost_p95_crore": float(round(np.percentile(company_extra_samples, 95), 2)),
            "extra_procurement_cost_p99_crore": float(round(np.percentile(company_extra_samples, 99), 2)),
            "extra_procurement_cost_worst_case_crore": float(round(np.max(company_extra_samples), 2)),
        }
    else:
        company_extra_samples = None
        extra_metrics = {
            key: (
                float(round(macro_pcar_result.get(key, 0.0) * allocation_factor, 2))
                if macro_pcar_result.get(key) is not None else None
            )
            for key in (
                "extra_procurement_cost_mean_crore",
                "extra_procurement_cost_median_crore",
                "extra_procurement_cost_p95_crore",
                "extra_procurement_cost_p99_crore",
                "extra_procurement_cost_worst_case_crore",
            )
        }

    # Lost output is separate from procurement exposure and scales by company
    # market share only. It remains unavailable unless the macro call received
    # an explicit output-value baseline.
    macro_output_samples = macro_pcar_result.get("_lost_output_value_samples")
    if macro_output_samples is not None:
        company_output_samples = np.asarray(macro_output_samples) * market_share
        output_metrics = {
            "lost_output_value_mean_crore": float(round(np.mean(company_output_samples), 2)),
            "lost_output_value_median_crore": float(round(np.median(company_output_samples), 2)),
            "lost_output_value_p95_crore": float(round(np.percentile(company_output_samples, 95), 2)),
            "lost_output_value_p99_crore": float(round(np.percentile(company_output_samples, 99), 2)),
            "lost_output_value_worst_case_crore": float(round(np.max(company_output_samples), 2)),
            "lost_output_value_status": "calculated_from_caller_supplied_output_baseline",
        }
    else:
        company_output_samples = None
        output_metrics = {
            "lost_output_value_mean_crore": None,
            "lost_output_value_median_crore": None,
            "lost_output_value_p95_crore": None,
            "lost_output_value_p99_crore": None,
            "lost_output_value_worst_case_crore": None,
            "lost_output_value_status": "not_calculated_missing_output_value_baseline",
        }

    metrics = {
        "company_name": canonical_name,
        "pcar_mode": macro_pcar_result.get("pcar_mode", "SCENARIO"),
        "evidence_status": macro_pcar_result.get("evidence_status", "SCENARIO"),
        "allocation_status": macro_pcar_result.get("allocation_status", "SCENARIO_ASSUMPTION_ONLY"),
        "automotive_end_use_status": macro_pcar_result.get("automotive_end_use_status", "SCENARIO_BENCHMARK_ONLY"),
        "national_import_label": macro_pcar_result.get("national_import_label", "INDIA_WIDE_IMPORT_EXPOSURE"),
        "scenario_label": macro_pcar_result.get("scenario_label", "SCENARIO — NOT VERIFIED PROCUREMENT"),
        "auto_sector_share": float(auto_sector_share),
        "auto_sector_share_pct": round(auto_sector_share * 100, 1),
        "auto_sector_share_source": macro_pcar_result.get("auto_sector_share_source", AUTO_SECTOR_SHARE_SOURCE),
        "market_share_pct": round(market_share * 100, 1),
        "dependency_ratio_pct": round(dependency_ratio * 100, 1),
        "allocation_factor": round(allocation_factor, 4),
        "effective_base_crore": float(round(effective_company_base, 2)),
        "industry_baseline_crore": float(round(industry_baseline, 2)),
        "mean_loss_crore": float(round(mean_loss, 2)),
        "median_loss_crore": float(round(median_loss, 2)),
        "pcar_95_crore": float(round(pcar_95, 2)),
        "pcar_99_crore": float(round(pcar_99, 2)),
        "worst_case_loss_crore": float(round(worst_case, 2)),
        "allocation_formula": "Comtrade x Auto Share x Market Share x DR",
        "data_provenance": macro_pcar_result.get("data_provenance", dict(COMTRADE_DATA_PROVENANCE)),
        "metric_version": METRIC_VERSION,
        "assumptions": macro_pcar_result.get("assumptions", dict(PCAR_ASSUMPTIONS)),
        "macro_reference": {
            "macro_mean_loss_crore": float(round(macro_pcar_result.get("mean_loss_crore", 0.0), 2)),
            "macro_pcar_95_crore": float(round(macro_pcar_result.get("pcar_95_crore", 0.0), 2)),
            "macro_pcar_99_crore": float(round(macro_pcar_result.get("pcar_99_crore", 0.0), 2)),
        }
    }
    metrics.update(extra_metrics)
    metrics.update(output_metrics)
    if company_samples is not None:
        metrics["_loss_samples"] = company_samples
    if company_extra_samples is not None:
        metrics["_extra_procurement_cost_samples"] = company_extra_samples
    if company_output_samples is not None:
        metrics["_lost_output_value_samples"] = company_output_samples

    logger.info(
        f"Calculated Company PCaR for {canonical_name}: "
        f"95% VaR = ₹{metrics['pcar_95_crore']:,.0f} Cr (Base: ₹{effective_company_base:,.0f} Cr)"
    )
    return metrics


# ════════════════════════════════════════════════════════════════
# PHASE 4: CUSTOM BOM UPLOAD — PCaR for Any Company
# ════════════════════════════════════════════════════════════════

import csv
import io
import json as _json


def parse_bom_csv(csv_content: str) -> list:
    """
    Parses CSV BOM content into a list of component dicts.
    Expected CSV columns: component_name, hs_code, annual_spend_crore
    
    Returns:
        List of dicts with keys: component_name, hs_code, annual_spend_crore
    """
    reader = csv.DictReader(io.StringIO(csv_content))
    components = []
    for row in reader:
        try:
            components.append({
                "component_name": row.get("component_name", row.get("name", "")).strip(),
                "hs_code": row.get("hs_code", row.get("hs", "")).strip(),
                "annual_spend_crore": float(row.get("annual_spend_crore", row.get("spend_crore", row.get("spend", 0)))),
            })
        except (ValueError, TypeError) as e:
            logger.warning(f"Skipping invalid BOM row: {row} — {e}")
            continue
    return components


def parse_bom_json(json_content: str) -> list:
    """
    Parses JSON BOM content into a list of component dicts.
    Expected JSON: [{"component_name": ..., "hs_code": ..., "annual_spend_crore": ...}, ...]

    Returns:
        List of dicts with keys: component_name, hs_code, annual_spend_crore
    """
    try:
        data = _json.loads(json_content)
    except _json.JSONDecodeError as e:
        logger.error(f"Invalid BOM JSON: {e}")
        return []

    if isinstance(data, dict):
        data = data.get("components", data.get("bom", [data]))
    if not isinstance(data, list):
        return []

    components = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            components.append({
                "component_name": item.get("component_name", item.get("name", "")).strip(),
                "hs_code": str(item.get("hs_code", item.get("hs", ""))).strip(),
                "annual_spend_crore": float(item.get("annual_spend_crore", item.get("spend_crore", item.get("spend", 0)))),
            })
        except (ValueError, TypeError) as e:
            logger.warning(f"Skipping invalid BOM item: {item} — {e}")
            continue
    return components


def calculate_pcar_custom_bom(
    mc_samples: np.ndarray,
    bom_components: list,
    company_name: str = "Custom Enterprise",
    ground_against_graph: bool = True,
    baseline_output_value_crore: float = None,
    random_seed: Optional[int] = None,
) -> dict:
    """
    Calculates Procurement Cost-at-Risk using a custom Bill of Materials.
    
    Each BOM component specifies its annual procurement spend in Crore INR.
    The total BOM baseline replaces the default UN Comtrade macro baseline,
    enabling PCaR calculation for ANY company with known procurement data.
    
    If ground_against_graph is True, each component is verified against the
    GraphRAG grounding graph for entity validation.
    
    Args:
        mc_samples: Monte Carlo production drop samples (np.ndarray or MonteCarloResult).
        bom_components: List of dicts with keys:
            - component_name: str
            - hs_code: str (e.g. "8542")
            - annual_spend_crore: float
        company_name: Label for the custom enterprise.
        ground_against_graph: Whether to verify components against the graph.
        baseline_output_value_crore: Optional output-value baseline. Lost-output
                                     metrics remain None when it is omitted.
        random_seed: Optional integer seed for reproducible spot premium draws.
                     If None, uses mc_samples['random_seed'] if available.

    Returns:
        dict with PCaR metrics plus component-level grounding results.
    """
    logger.info(f"Calculating Custom BOM PCaR for '{company_name}' ({len(bom_components)} components)...")

    if not bom_components:
        raise ValueError("BOM component list is empty. Provide at least one component.")

    # Handle dict or MonteCarloResult input
    if isinstance(mc_samples, dict) and "samples" in mc_samples:
        samples_array = np.asarray(mc_samples["samples"])
    else:
        samples_array = np.asarray(mc_samples)

    # Calculate total BOM baseline
    total_baseline_crore = sum(c.get("annual_spend_crore", 0) for c in bom_components)
    if total_baseline_crore <= 0:
        raise ValueError(f"Total BOM baseline is ₹{total_baseline_crore} Cr — must be positive.")

    # GraphRAG grounding (optional)
    grounding_results = []
    if ground_against_graph:
        try:
            from src.grounding_graph import resolve_entity, get_grounding_graph
            G = get_grounding_graph()
            for comp in bom_components:
                canonical = resolve_entity(comp["component_name"])
                grounding_results.append({
                    "component": comp["component_name"],
                    "hs_code": comp["hs_code"],
                    "spend_crore": comp["annual_spend_crore"],
                    "canonical_name": canonical,
                    "graph_verified": canonical is not None and G.has_node(canonical),
                })
        except ImportError:
            logger.warning("GraphRAG grounding unavailable — skipping BOM verification.")

    # Monte Carlo loss calculation (same formula as calculate_pcar)
    drop_fractions = samples_array / 100.0

    # Resolve seed isolation via local RandomState
    if random_seed is not None:
        rng = np.random.RandomState(random_seed)
    elif isinstance(mc_samples, dict) and mc_samples.get("random_seed") is not None:
        rng = np.random.RandomState(mc_samples["random_seed"])
    else:
        rng = np.random.RandomState()

    premium_multiplier_samples = rng.uniform(low=1.3, high=2.8, size=len(samples_array))
    loss_samples = drop_fractions * total_baseline_crore * premium_multiplier_samples
    extra_procurement_cost_samples = (
        drop_fractions * total_baseline_crore * (premium_multiplier_samples - 1.0)
    )
    lost_output_value_samples = None
    if baseline_output_value_crore is not None:
        if baseline_output_value_crore < 0:
            raise ValueError("baseline_output_value_crore must be non-negative")
        lost_output_value_samples = drop_fractions * baseline_output_value_crore

    # Component-level loss allocation
    component_pcars = []
    for comp in bom_components:
        comp_share = comp["annual_spend_crore"] / total_baseline_crore if total_baseline_crore > 0 else 0
        comp_losses = loss_samples * comp_share
        component_pcars.append({
            "component_name": comp["component_name"],
            "hs_code": comp["hs_code"],
            "annual_spend_crore": comp["annual_spend_crore"],
            "share_pct": round(comp_share * 100, 2),
            "mean_loss_crore": float(round(np.mean(comp_losses), 2)),
            "pcar_95_crore": float(round(np.percentile(comp_losses, 95), 2)),
            "pcar_99_crore": float(round(np.percentile(comp_losses, 99), 2)),
        })

    metrics = {
        "company_name": company_name,
        "bom_type": "custom",
        "pcar_mode": "CUSTOM_BOM",
        "evidence_status": "SOURCE_BASED_ESTIMATE",
        "allocation_status": "CUSTOM_BOM_VERIFIED_INPUTS",
        "automotive_end_use_status": "CUSTOM_BOM_BASELINE",
        "national_import_label": "CUSTOM_BOM_BASELINE",
        "input_source": "user_supplied_bom",
        "scenario_label": None,
        "total_baseline_crore": float(round(total_baseline_crore, 2)),
        "effective_base_crore": float(round(total_baseline_crore, 2)),
        "num_components": len(bom_components),
        "component_count": len(bom_components),
        "mean_loss_crore": float(round(np.mean(loss_samples), 2)),
        "mean_loss_pct": float(round((np.mean(loss_samples) / total_baseline_crore) * 100, 2)) if total_baseline_crore > 0 else 0.0,
        "median_loss_crore": float(round(np.median(loss_samples), 2)),
        "pcar_95_crore": float(round(np.percentile(loss_samples, 95), 2)),
        "pcar_95_pct": float(round((np.percentile(loss_samples, 95) / total_baseline_crore) * 100, 2)) if total_baseline_crore > 0 else 0.0,
        "pcar_99_crore": float(round(np.percentile(loss_samples, 99), 2)),
        "worst_case_loss_crore": float(round(np.max(loss_samples), 2)),
        "worst_case_pct": float(round((np.max(loss_samples) / total_baseline_crore) * 100, 2)) if total_baseline_crore > 0 else 0.0,
        "extra_procurement_cost_mean_crore": float(round(np.mean(extra_procurement_cost_samples), 2)),
        "extra_procurement_cost_median_crore": float(round(np.median(extra_procurement_cost_samples), 2)),
        "extra_procurement_cost_p95_crore": float(round(np.percentile(extra_procurement_cost_samples, 95), 2)),
        "extra_procurement_cost_p99_crore": float(round(np.percentile(extra_procurement_cost_samples, 99), 2)),
        "extra_procurement_cost_worst_case_crore": float(round(np.max(extra_procurement_cost_samples), 2)),
        "lost_output_value_mean_crore": (
            float(round(np.mean(lost_output_value_samples), 2)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_median_crore": (
            float(round(np.median(lost_output_value_samples), 2)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_p95_crore": (
            float(round(np.percentile(lost_output_value_samples, 95), 2)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_p99_crore": (
            float(round(np.percentile(lost_output_value_samples, 99), 2)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_worst_case_crore": (
            float(round(np.max(lost_output_value_samples), 2)) if lost_output_value_samples is not None else None
        ),
        "lost_output_value_status": (
            "calculated_from_caller_supplied_output_baseline"
            if lost_output_value_samples is not None
            else "not_calculated_missing_output_value_baseline"
        ),
        "component_pcars": component_pcars,
        "grounding_results": grounding_results,
        "component_grounding": grounding_results,
        "allocation_formula": "BOM_Baseline × Production_Drop% × Premium_Multiplier U[1.3, 2.8]",
        "data_provenance": dict(COMTRADE_DATA_PROVENANCE),
        "metric_version": METRIC_VERSION,
        "assumptions": dict(PCAR_ASSUMPTIONS),
        "_loss_samples": loss_samples,
        "_extra_procurement_cost_samples": extra_procurement_cost_samples,
        "_lost_output_value_samples": lost_output_value_samples,
    }

    logger.info(
        f"Custom BOM PCaR for {company_name}: "
        f"95% VaR = ₹{metrics['pcar_95_crore']:,.0f} Cr (Base: ₹{total_baseline_crore:,.0f} Cr)"
    )
    return metrics


def compute_pcar_attribution(
    scenario_pcar: Dict[str, Any],
    baseline_pcar: Dict[str, Any],
    risk_state: str = "confirmed_observed_disruption",
) -> Dict[str, Any]:
    """
    Separate Baseline PCaR (LOW-state model floor), Scenario PCaR,
    Incremental PCaR relative to baseline, and Event-Attributable PCaR eligibility.

    Preserves all Module D/E distributions and formulas; does not force PCaR to zero
    on suppressed signals, but prevents baseline model floor from being attributed
    as event-caused financial loss.
    """
    if (
        baseline_pcar.get("pcar_mode") == "UNAVAILABLE"
        or scenario_pcar.get("pcar_mode") == "UNAVAILABLE"
        or baseline_pcar.get("pcar_95_crore") is None
        or scenario_pcar.get("pcar_95_crore") is None
    ):
        return {
            "risk_state": risk_state,
            "pcar_mode": "UNAVAILABLE",
            "baseline_mean_loss_crore": None,
            "baseline_pcar_95_crore": None,
            "baseline_pcar_99_crore": None,
            "scenario_mean_loss_crore": None,
            "scenario_pcar_95_crore": None,
            "scenario_pcar_99_crore": None,
            "incremental_mean_loss_crore": None,
            "incremental_pcar_95_crore": None,
            "incremental_pcar_99_crore": None,
            "event_attributable_pcar_eligible": False,
            "event_attributable_mean_loss_crore": None,
            "event_attributable_pcar_95_crore": None,
            "pcar_attribution_status": "unavailable_missing_oem_allocation",
            "pcar_attribution_label": "OEM-specific rupee PCaR UNAVAILABLE — procurement/BOM evidence required",
        }

    base_mean = round(float(baseline_pcar.get("mean_loss_crore", 0.0)), 2)
    base_p95 = round(float(baseline_pcar.get("pcar_95_crore", 0.0)), 2)
    base_p99 = round(float(baseline_pcar.get("pcar_99_crore", 0.0)), 2)

    scen_mean = round(float(scenario_pcar.get("mean_loss_crore", 0.0)), 2)
    scen_p95 = round(float(scenario_pcar.get("pcar_95_crore", 0.0)), 2)
    scen_p99 = round(float(scenario_pcar.get("pcar_99_crore", 0.0)), 2)

    inc_mean = round(max(0.0, scen_mean - base_mean), 2)
    inc_p95 = round(max(0.0, scen_p95 - base_p95), 2)
    inc_p99 = round(max(0.0, scen_p99 - base_p99), 2)

    if risk_state == "confirmed_observed_disruption":
        eligible = True
        attr_mean = inc_mean
        attr_p95 = inc_p95
        status = "confirmed_incremental_exposure"
        label = "Event-Attributable Incremental Exposure (Confirmed Observed Disruption)"
    elif risk_state == "potential_scenario":
        eligible = False
        attr_mean = None
        attr_p95 = None
        status = "conditional_potential_scenario"
        label = "Conditional Scenario Exposure (Unconfirmed — Not Realized Loss)"
    elif risk_state == "unconfirmed_standalone_scenario":
        eligible = False
        attr_mean = None
        attr_p95 = None
        status = "standalone_conditional_scenario"
        label = "Standalone Conditional Scenario Exposure (Not a Verified Observed News Event)"
    else:
        eligible = False
        attr_mean = None
        attr_p95 = None
        status = "not_established_suppressed_signal"
        label = "Not Established (Suppressed Signal — Baseline Model Output Only)"

    return {
        "risk_state": risk_state,
        "baseline_mean_loss_crore": base_mean,
        "baseline_pcar_95_crore": base_p95,
        "baseline_pcar_99_crore": base_p99,
        "scenario_mean_loss_crore": scen_mean,
        "scenario_pcar_95_crore": scen_p95,
        "scenario_pcar_99_crore": scen_p99,
        "incremental_mean_loss_crore": inc_mean,
        "incremental_pcar_95_crore": inc_p95,
        "incremental_pcar_99_crore": inc_p99,
        "event_attributable_pcar_eligible": eligible,
        "event_attributable_mean_loss_crore": attr_mean,
        "event_attributable_pcar_95_crore": attr_p95,
        "pcar_attribution_status": status,
        "pcar_attribution_label": label,
    }



