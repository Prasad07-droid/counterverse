# -*- coding: utf-8 -*-
"""
Probabilistic OEM-Level Financial Exposure & PCaR Estimator (Public Trade Data + Proxy Model)
=============================================================================================
Estimates commodity-level (HS 8112, HS 8541, HS 8542) and OEM-level (Maruti Suzuki,
Tata Motors, Hyundai India, Mahindra) financial exposure and Procurement Cost at Risk (PCaR)
without requiring confidential OEM Bill of Materials (BOM) data.

Design & Governance Principles:
1. Independent HS-code analysis: HS 8112, HS 8541, and HS 8542 are analyzed separately
   and never naively summed (to prevent upstream/downstream economic double-counting).
2. Reconciled TradeStat + UN Comtrade sourcing: TradeStat official Indian DGCI&S INR Crore
   series (FY 2021-22 to FY 2025-26) is primary for India import exposure; UN Comtrade CY 2022
   provides partner-country concentration cross-reference. Overlapping CY/FY records are never added.
3. Multi-factor OEM allocation: Combines SIAM PV market share, production volume weight,
   vehicle-segment semiconductor intensity, and electronic dependency ratio — never relying
   on vehicle market share alone.
4. Probabilistic 10,000-draw Monte Carlo (seed=42) sampling uncertainty in automotive end-use
   share, OEM allocation share, affected supply share, disruption duration, and Uniform[1.3, 2.8]
   spot-market financial impact factor.
5. Transparent provenance: Clearly distinguishes public trade data, public OEM operational data,
   and proxy assumptions; never represents probabilistic estimates as verified OEM procurement spend.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
import numpy as np

from src.tradestat_service import (
    HS_CLASSIFICATION_META,
    TARGET_HS_CODES,
    compute_tradestat_analytics,
)
from src.data_sources import load_comtrade_data

logger = logging.getLogger(__name__)

MC_N_SAMPLES = 10000
MC_RANDOM_SEED = 42
SPOT_PREMIUM_LOW = 1.3
SPOT_PREMIUM_HIGH = 2.8

# Automotive end-use share assumptions (low, mode, high) for Triangular uncertainty sampling
AUTO_END_USE_PRIORS: Dict[str, Dict[str, Any]] = {
    "8542": {
        "low": 0.10,
        "mode": 0.16,
        "high": 0.25,
        "source": "EY-IESA, 'Semicon India 2.0' (Automotive = 16% of India semiconductor demand; sensitivity 10%-25%)",
        "basis_type": "industry_benchmark",
        "confidence": "MODERATE",
    },
    "8541": {
        "low": 0.06,
        "mode": 0.11,
        "high": 0.18,
        "source": "Proxy estimate for HS 8541 (excludes solar PV cell/module majority of India HS 8541 imports)",
        "basis_type": "documented_proxy",
        "confidence": "LOW_TO_MODERATE",
    },
    "8112": {
        "low": 0.08,
        "mode": 0.15,
        "high": 0.25,
        "source": "Proxy estimate for HS 8112 broad minor-metals basket (Ga/Ge not isolated in 4-digit tariff)",
        "basis_type": "documented_proxy",
        "confidence": "LOW",
    },
}

# Public OEM operational profiles & documented semiconductor intensity proxies
# Sources: SIAM FY2023-24 PV market share & production disclosures; OEM annual reports.
OEM_PUBLIC_PROFILES: Dict[str, Dict[str, Any]] = {
    "Maruti Suzuki": {
        "canonical_name": "Maruti Suzuki",
        "aliases": ["maruti", "maruti suzuki"],
        "siam_pv_market_share": 0.417,       # Public SIAM FY24: 41.7%
        "production_volume_weight": 0.417,   # ~2.05M PV units FY24
        "dependency_ratio": 0.38,            # Proxy: ICE/CNG mass-market ECU share
        "semiconductor_intensity": 0.88,     # Relative intensity (mass-market PV blend)
        "china_corridor_sensitivity": 0.95,  # High-volume standard MCU sourcing
        "segment_profile": "Mass-market Passenger Vehicles (ICE/CNG/Hybrid)",
        "public_source": "SIAM FY2023-24 Domestic PV Sales & Production Disclosures; Maruti Suzuki FY24 Annual Report",
        "seed_offset": 1,
    },
    "Tata Motors": {
        "canonical_name": "Tata Motors",
        "aliases": ["tata", "tata motors"],
        "siam_pv_market_share": 0.139,       # Public SIAM FY24: 13.9% PV
        "production_volume_weight": 0.125,   # PV + EV volume share
        "dependency_ratio": 0.45,            # Proxy: EV BMS/inverter + connected telematics
        "semiconductor_intensity": 1.18,     # Higher intensity (~70% EV market share)
        "china_corridor_sensitivity": 1.08,  # Power electronics + EV MCU exposure
        "segment_profile": "Passenger Vehicles & Electric Vehicle Leader (~70% India EV share)",
        "public_source": "SIAM FY2023-24 PV Disclosures; Tata Motors FY24 Annual Report",
        "seed_offset": 2,
    },
    "Hyundai India": {
        "canonical_name": "Hyundai India",
        "aliases": ["hyundai", "hyundai india", "hyundai motor india"],
        "siam_pv_market_share": 0.146,       # Public SIAM FY24: 14.6% PV
        "production_volume_weight": 0.155,   # ~0.76M units incl. exports
        "dependency_ratio": 0.42,            # Proxy: ADAS, digital cockpit, dual displays
        "semiconductor_intensity": 1.05,     # Mid-to-premium PV electronics density
        "china_corridor_sensitivity": 0.92,  # Diversified Korean/ASEAN + China sub-tier
        "segment_profile": "Mid-Market & Connected SUVs/Sedans (ADAS & Digital Cockpit)",
        "public_source": "SIAM FY2023-24 PV Disclosures; Hyundai Motor India DRHP/Annual Disclosures",
        "seed_offset": 3,
    },
    "Mahindra": {
        "canonical_name": "Mahindra",
        "aliases": ["mahindra", "mahindra & mahindra", "m&m"],
        "siam_pv_market_share": 0.112,       # Public SIAM FY24: 11.2% PV
        "production_volume_weight": 0.105,   # SUV-focused PV production share
        "dependency_ratio": 0.44,            # Proxy: Modern SUV electronic architecture
        "semiconductor_intensity": 1.12,     # High electronics per SUV
        "china_corridor_sensitivity": 1.02,  # Global Tier-1 + China upstream exposure
        "segment_profile": "Utility Vehicles / SUVs & Emerging EV Portfolio",
        "public_source": "SIAM FY2023-24 PV Disclosures; Mahindra & Mahindra FY24 Annual Report",
        "seed_offset": 4,
    },
}


def resolve_canonical_oem(company_name: str) -> str:
    """Resolve user/API OEM name variants to canonical profile key."""
    norm = (company_name or "").strip().lower()
    for canon, cfg in OEM_PUBLIC_PROFILES.items():
        if norm == canon.lower() or any(alias in norm for alias in cfg["aliases"]):
            return canon
    return "Maruti Suzuki"


def compute_oem_composite_weights() -> Dict[str, Dict[str, Any]]:
    """
    Compute multi-factor OEM allocation weights within the Indian automotive sector.
    Combines PV market share (40%), production volume weight (30%), semiconductor
    intensity (20% scaling), and electronic dependency + China sensitivity (10% scaling).
    Never uses vehicle market share alone.
    """
    raw_scores: Dict[str, float] = {}
    for oem, cfg in OEM_PUBLIC_PROFILES.items():
        volume_blend = 0.55 * cfg["siam_pv_market_share"] + 0.45 * cfg["production_volume_weight"]
        tech_multiplier = (
            0.50 * cfg["semiconductor_intensity"]
            + 0.30 * (cfg["dependency_ratio"] / 0.42)
            + 0.20 * cfg["china_corridor_sensitivity"]
        )
        raw_scores[oem] = volume_blend * tech_multiplier

    # Top-4 OEMs represent ~81.4% of SIAM FY24 PV market; reserve ~18.6% for rest-of-industry
    top4_total_raw = sum(raw_scores.values())
    top4_sector_cap = 0.814
    weights: Dict[str, Dict[str, Any]] = {}
    for oem, raw in raw_scores.items():
        cfg = OEM_PUBLIC_PROFILES[oem]
        alloc_share = (raw / top4_total_raw) * top4_sector_cap if top4_total_raw > 0 else 0.0
        weights[oem] = {
            "oem_allocation_share": round(alloc_share, 4),
            "oem_allocation_pct": round(alloc_share * 100.0, 2),
            "siam_pv_market_share_pct": round(cfg["siam_pv_market_share"] * 100.0, 1),
            "production_volume_weight_pct": round(cfg["production_volume_weight"] * 100.0, 1),
            "semiconductor_intensity": cfg["semiconductor_intensity"],
            "dependency_ratio_pct": round(cfg["dependency_ratio"] * 100.0, 1),
            "china_corridor_sensitivity": cfg["china_corridor_sensitivity"],
            "segment_profile": cfg["segment_profile"],
            "public_source": cfg["public_source"],
        }
    return weights


def get_reconciled_hs_trade_exposure(
    hs_code: str = "8542",
    financial_year: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Retrieve and reconcile TradeStat (primary India INR Crore FY) and UN Comtrade
    (secondary CY multi-partner cross-reference) for HS 8112, HS 8541, or HS 8542.
    Never sums overlapping TradeStat and Comtrade records.
    """
    code = str(hs_code).strip()
    if code not in TARGET_HS_CODES:
        code = "8542"

    ts_analytics = compute_tradestat_analytics(hs_code=code, financial_year=financial_year)
    hs_data = ts_analytics.get("by_hs", {}).get(code, {})
    series: List[Dict[str, Any]] = hs_data.get("annual_series", [])
    latest = series[-1] if series else None

    # Fallback to UN Comtrade if TradeStat has no record for this HS code
    comtrade = load_comtrade_data()
    comtrade_hs = comtrade.get("yearly_totals", {}).get(code, {})
    comtrade_2022 = comtrade_hs.get("2022", {})

    if latest and latest.get("india_total_import_inr_crore") is not None:
        primary_source = "TRADESTAT_EIDB"
        period_label = f"FY {latest['financial_year']}"
        india_annual_crore = float(latest["india_total_import_inr_crore"])
        china_annual_crore = float(latest["china_import_inr_crore"]) if latest.get("china_import_inr_crore") is not None else 0.0
        china_share_pct = float(latest["china_share_pct"]) if latest.get("china_share_pct") is not None else (
            round((china_annual_crore / india_annual_crore) * 100.0, 2) if india_annual_crore > 0 else 0.0
        )
        yoy_growth_pct = latest.get("yoy_growth_pct")
        provider_status = {
            "tradestat": "available_primary",
            "un_comtrade": "available_cross_reference" if comtrade_hs else "unavailable_for_hs_code",
        }
    elif comtrade_2022 and comtrade_2022.get("inr_crore") is not None:
        primary_source = "UN_COMTRADE_CACHED_FALLBACK"
        period_label = "CY 2022"
        india_annual_crore = float(comtrade_2022["inr_crore"])
        partners = comtrade_2022.get("partners_inr_crore", {})
        china_annual_crore = float(partners.get("China", 0.0))
        china_share_pct = round((china_annual_crore / india_annual_crore) * 100.0, 2) if india_annual_crore > 0 else 0.0
        yoy_growth_pct = None
        provider_status = {
            "tradestat": "unavailable_fallback_used",
            "un_comtrade": "available_primary_fallback",
        }
    else:
        return {
            "hs_code": code,
            "available": False,
            "reason": f"No TradeStat or UN Comtrade records available for HS {code}.",
        }

    daily_india_crore = india_annual_crore / 365.0
    daily_china_crore = china_annual_crore / 365.0

    # Partner concentration from UN Comtrade CY 2022 if available
    partners_inr = comtrade_2022.get("partners_inr_crore", {}) if isinstance(comtrade_2022, dict) else {}
    partner_concentration = []
    comtrade_total = float(comtrade_2022.get("inr_crore") or 0.0) if isinstance(comtrade_2022, dict) else 0.0
    if partners_inr and comtrade_total > 0:
        for p_name, p_val in sorted(partners_inr.items(), key=lambda kv: kv[1], reverse=True):
            partner_concentration.append({
                "partner": p_name,
                "inr_crore_cy2022": round(float(p_val), 2),
                "share_pct_cy2022": round((float(p_val) / comtrade_total) * 100.0, 2),
            })

    return {
        "hs_code": code,
        "available": True,
        "classification": HS_CLASSIFICATION_META.get(code, {}),
        "primary_source": primary_source,
        "period": period_label,
        "annual_india_import_crore": round(india_annual_crore, 2),
        "annual_china_import_crore": round(china_annual_crore, 2),
        "daily_india_import_crore": round(daily_india_crore, 4),
        "daily_china_import_crore": round(daily_china_crore, 4),
        "china_share_pct": round(china_share_pct, 2),
        "yoy_growth_pct": yoy_growth_pct,
        "historical_series": series,
        "comtrade_cy2022_inr_crore": comtrade_2022.get("inr_crore") if isinstance(comtrade_2022, dict) else None,
        "partner_concentration_cy2022": partner_concentration,
        "provider_status": provider_status,
        "reconciliation_note": (
            "TradeStat (Indian FY, INR Crore) is primary for India import exposure; "
            "UN Comtrade (CY 2022, USD*83.0) provides multi-partner cross-reference. "
            "Overlapping CY/FY records are never summed."
        ),
        "national_import_label": "INDIA_WIDE_IMPORT_EXPOSURE",
        "double_counting_guard": "HS 8112, HS 8541, and HS 8542 are evaluated independently and never summed.",
    }


def estimate_oem_probabilistic_pcar(
    company_name: str = "Maruti Suzuki",
    hs_code: str = "8542",
    disruption_duration_days: int = 14,
    severity_score: float = 0.65,
    n_samples: int = MC_N_SAMPLES,
    random_seed: int = MC_RANDOM_SEED,
) -> Dict[str, Any]:
    """
    Compute probabilistic OEM-level financial exposure, Mean Loss, and 95% PCaR
    without requiring confidential BOM data.
    Uses 10,000-iteration Monte Carlo (seed=42) over documented uncertainty ranges.
    """
    code = str(hs_code).strip()
    if code not in TARGET_HS_CODES:
        code = "8542"

    trade = get_reconciled_hs_trade_exposure(hs_code=code)
    if not trade.get("available"):
        return {
            "company_name": company_name,
            "hs_code": code,
            "pcar_mode": "UNAVAILABLE",
            "reason": trade.get("reason", "Underlying trade data unavailable."),
        }

    canon_oem = resolve_canonical_oem(company_name)
    oem_weights = compute_oem_composite_weights()
    oem_info = oem_weights[canon_oem]
    oem_cfg = OEM_PUBLIC_PROFILES[canon_oem]

    prior = AUTO_END_USE_PRIORS[code]
    daily_india = float(trade["daily_india_import_crore"])
    china_share = max(0.05, min(0.95, float(trade["china_share_pct"]) / 100.0))

    # Deterministic seeded RNG per OEM (preserving seed=42 base)
    rng = np.random.default_rng(int(random_seed) + int(oem_cfg["seed_offset"]) * 100)

    # 1. Automotive end-use share uncertainty (Triangular)
    auto_share_samples = rng.triangular(
        prior["low"], prior["mode"], prior["high"], size=n_samples
    )

    # 2. OEM composite allocation share uncertainty (+/- 18% relative CV around composite weight)
    oem_mean = oem_info["oem_allocation_share"]
    oem_alloc_samples = np.clip(
        rng.normal(loc=oem_mean, scale=oem_mean * 0.18, size=n_samples),
        oem_mean * 0.50,
        min(0.65, oem_mean * 1.50),
    )

    # 3. Disruption duration uncertainty around scenario duration (Triangular)
    dur = max(1, min(90, int(disruption_duration_days)))
    dur_samples = rng.triangular(
        max(1.0, dur * 0.70), float(dur), min(90.0, dur * 1.40), size=n_samples
    )

    # 4. Affected supply share (anchored to China import share & risk severity, Beta-like spread)
    sev = max(0.15, min(1.0, float(severity_score)))
    affected_mode = max(0.08, min(0.85, china_share * (0.45 + 0.55 * sev) * oem_cfg["china_corridor_sensitivity"]))
    affected_samples = np.clip(
        rng.triangular(
            max(0.03, affected_mode * 0.50),
            affected_mode,
            min(0.95, affected_mode * 1.45),
            size=n_samples,
        ),
        0.01,
        0.95,
    )

    # 5. Financial impact / spot-surge factor Uniform[1.3, 2.8] (mean 2.05)
    impact_factor_samples = rng.uniform(SPOT_PREMIUM_LOW, SPOT_PREMIUM_HIGH, size=n_samples)

    # Step A-C: Scenario Loss = Estimated OEM Daily Exposure * Duration * Affected Share * Financial Impact Factor
    oem_daily_exposure_samples = daily_india * auto_share_samples * oem_alloc_samples
    oem_horizon_exposure_samples = oem_daily_exposure_samples * dur_samples
    simulated_losses = oem_horizon_exposure_samples * affected_samples * impact_factor_samples

    mean_loss = float(np.mean(simulated_losses))
    p5_loss = float(np.percentile(simulated_losses, 5))
    p50_loss = float(np.percentile(simulated_losses, 50))
    pcar_95 = float(np.percentile(simulated_losses, 95))
    pcar_99 = float(np.percentile(simulated_losses, 99))

    est_daily_exposure = float(np.mean(oem_daily_exposure_samples))
    est_horizon_exposure = float(np.mean(oem_horizon_exposure_samples))
    est_annual_auto_exposure = float(trade["annual_india_import_crore"]) * prior["mode"] * oem_mean

    return {
        "company_name": canon_oem,
        "hs_code": code,
        "hs_description": trade["classification"].get("label", f"HS {code}"),
        "pcar_mode": "PROBABILISTIC_PUBLIC_ESTIMATE",
        "evidence_status": "PROBABILISTIC_ESTIMATE",
        "is_verified_procurement": False,
        "bom_required": False,
        "allocation_status": "PROBABILISTIC_MULTI_FACTOR_ALLOCATION",
        "confidence_classification": f"PROBABILISTIC_{prior['confidence']}_UNCERTAINTY",
        "data_source": trade["primary_source"],
        "trade_period": trade["period"],
        "annual_india_import_crore": trade["annual_india_import_crore"],
        "annual_china_import_crore": trade["annual_china_import_crore"],
        "china_share_pct": trade["china_share_pct"],
        "daily_india_import_crore": trade["daily_india_import_crore"],
        "auto_end_use_share_mode_pct": round(prior["mode"] * 100.0, 1),
        "auto_end_use_share_range_pct": [round(prior["low"] * 100.0, 1), round(prior["high"] * 100.0, 1)],
        "auto_end_use_source": prior["source"],
        "oem_allocation_share_pct": oem_info["oem_allocation_pct"],
        "oem_allocation_details": oem_info,
        "disruption_duration_days": dur,
        "affected_supply_share_pct": round(affected_mode * 100.0, 1),
        "estimated_daily_exposure_crore": round(est_daily_exposure, 2),
        "estimated_horizon_exposure_crore": round(est_horizon_exposure, 2),
        "estimated_annual_exposure_crore": round(est_annual_auto_exposure, 2),
        "mean_loss_crore": round(mean_loss, 2),
        "p50_loss_crore": round(p50_loss, 2),
        "pcar_95_crore": round(pcar_95, 2),
        "pcar_99_crore": round(pcar_99, 2),
        "uncertainty_range_crore": {
            "p5": round(p5_loss, 2),
            "p50": round(p50_loss, 2),
            "p95": round(pcar_95, 2),
        },
        "mc_n_samples": n_samples,
        "mc_random_seed": random_seed,
        "spot_premium_range": [SPOT_PREMIUM_LOW, SPOT_PREMIUM_HIGH],
        "estimation_basis": (
            f"Probabilistic OEM estimate using {trade['primary_source']} ({trade['period']}) HS {code} "
            f"daily India imports (Rs {trade['daily_india_import_crore']:.2f} Cr/day), automotive end-use "
            f"Triangular[{prior['low']*100:.0f}%, {prior['mode']*100:.0f}%, {prior['high']*100:.0f}%], "
            f"multi-factor OEM share ({oem_info['oem_allocation_pct']:.2f}% from SIAM PV share, production "
            f"volume, semiconductor intensity & dependency), {dur}d horizon, and {n_samples:,}-draw MC (seed={random_seed}). "
            f"Not verified OEM procurement spend."
        ),
        "assumptions": {
            "public_data": [
                f"{trade['primary_source']} {trade['period']} HS {code}: Rs {trade['annual_india_import_crore']:,.2f} Cr/yr",
                oem_info["public_source"],
            ],
            "model_proxies": [
                prior["source"],
                f"OEM semiconductor intensity={oem_cfg['semiconductor_intensity']}, dependency={oem_cfg['dependency_ratio']*100:.0f}%",
                f"Spot-market financial impact factor Uniform[{SPOT_PREMIUM_LOW}, {SPOT_PREMIUM_HIGH}]",
            ],
        },
        "currency": "INR Crore",
    }


def estimate_all_oems_probabilistic_pcar(
    hs_code: str = "8542",
    disruption_duration_days: int = 14,
    severity_score: float = 0.65,
) -> Dict[str, Any]:
    """Return probabilistic exposure, Mean Loss, and 95% PCaR for all 4 target OEMs."""
    code = str(hs_code).strip()
    if code not in TARGET_HS_CODES:
        code = "8542"
    trade = get_reconciled_hs_trade_exposure(hs_code=code)
    oems = {}
    for canon_oem in OEM_PUBLIC_PROFILES:
        oems[canon_oem] = estimate_oem_probabilistic_pcar(
            company_name=canon_oem,
            hs_code=code,
            disruption_duration_days=disruption_duration_days,
            severity_score=severity_score,
        )
    return {
        "hs_code": code,
        "trade_exposure": trade,
        "oems": oems,
        "aggregation_disclosure": (
            "Each HS code (8112, 8541, 8542) is modeled independently. Upstream raw materials (8112), "
            "discrete devices (8541), and integrated circuits (8542) represent overlapping value-chain stages "
            "and must not be summed."
        ),
    }
