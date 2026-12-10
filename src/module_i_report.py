# src/module_i_report.py
"""Management Decision Support Report generation.

Provides:
1. Pure function `build_report_data(result: dict) -> dict` (no I/O).
2. Pure PDF renderer formatting an A4 3-page executive report in raw PDF 1.4.
3. `generate_report(result: dict) -> dict` integrating data building and PDF export.
"""

from typing import Dict, Any, List, Optional, Tuple
import os
import time
from datetime import datetime, timezone
from pathlib import Path

def _utc_now() -> datetime:
    try:
        return datetime.now(timezone.utc)
    except Exception:
        return datetime.utcnow()

# Project pipeline helpers
from src.module_c_causal import (
    calculate_deterministic_risk_score,
    classify_risk_state,
    simulate_causal_impact,
    compute_cost_adjusted_recommendation,
    RISK_THRESHOLD_HIGH,
    RISK_THRESHOLD_MEDIUM,
    classify_risk_band,
)
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import (
    calculate_pcar,
    calculate_pcar_by_company,
    compute_pcar_attribution,
    METRIC_VERSION,
    PCAR_ASSUMPTIONS,
)


# ════════════════════════════════════════════════════════════════
# FIXED ENGLISH TEMPLATES & MODEL ASSUMPTION CONSTANTS
# ════════════════════════════════════════════════════════════════

REPORT_TITLE = "Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions Decision Support Report"
PIPELINE_VERSION = "2.0.0"

GENERIC_DISRUPTION_NOTE = "Event type is generic; classification may be incomplete. Review the headline."

DISAGREEMENT_TEMPLATE = (
    "The risk band indicates {band_directive}. "
    "The cost-adjusted comparison selects {action} because its net benefit "
    "is {n_benefit} Cr versus {m_benefit} Cr for {other}. "
    "Costs and reductions are illustrative model assumptions."
)

OPTIONS_ASSUMPTION_NOTE = "Costs and reductions are illustrative assumptions in the model, not market quotes."

FRONTEND_ESTIMATE_NOTE = "Computed by the backend PCaR engine; the dashboard card is a quick frontend estimate and can differ."

CONFIDENCE_LIMITS_TEXT = (
    "Scenario estimate, not a forecast; graph and formula are asserted domain lookups, no causal inference; "
    "auto share (16%, EY-IESA Semicon India 2.0) is a sourced sector-level assumption, not OEM-level BOM data; "
    "DR (0.38-0.45) and auto share are both assumptions and compound; trade data is 2022 vintage; "
    "Monte Carlo distributions are calibrated assumptions, not fitted to loss data; "
    "spot premium range is an unfitted assumption; event duration is not an active driver of the risk score; "
    "benchmark is small (N = 15, single annotator); not company accounting."
)

FOOTER_TEXT = "Academic Decision-Support Output | Scenario-Based Analysis | Not Audited OEM Procurement or Accounting Data | Human Verification Required"

FACTOR_METADATA = [
    {
        "key": "exposure_breadth",
        "name": "Exposure Breadth (EB)",
        "weight": 0.35,
        "basis": "Fixed constant",
    },
    {
        "key": "dependency_ratio",
        "name": "Dependency Ratio (DR)",
        "weight": 0.25,
        "basis": "Real Comtrade share",
    },
    {
        "key": "downstream_criticality",
        "name": "Downstream Criticality (DC)",
        "weight": 0.20,
        "basis": "Fixed constant",
    },
    {
        "key": "tier1_centrality",
        "name": "Tier-1 Centrality (TC)",
        "weight": 0.10,
        "basis": "Fixed constant",
    },
    {
        "key": "exposure_depth",
        "name": "Exposure Depth (ED)",
        "weight": 0.10,
        "basis": "Fixed constant",
    },
]

CONFIDENCE_THRESHOLDS = {
    "high_min_extraction_conf": 0.80,
    "medium_min_extraction_conf": 0.55,
    "fresh_signal_label": "Fresh Signal",
    "aging_signal_label": "Aging Signal",
}

ROLE_TEXT = {
    "officer": {
        "banner_title": "OFFICER DECISION REPORT",
        "section_a": "A. CURRENT STATUS",
        "section_b": "B. WHAT HAPPENED",
        "section_c": "C. WHY IT MATTERS TO {oem}",
        "section_d": "D. MONEY AT STAKE (IF THIS SCENARIO HAPPENS)",
        "section_e": "E. WHAT TO DO NOW",
        "section_f": "F. HOW SURE ARE WE",
        "section_g": "G. NEXT STEPS & WHO CONFIRMS",
        "what_if_notice": "This is a what-if estimate, NOT a loss that has happened.",
        "unconfirmed_action_explainer": (
            "Status vs Action: The event is not yet confirmed, so this directive is a "
            "PREPARATION step to reduce lead-time risk while analysts verify the source."
        ),
        "confirmed_action_explainer": (
            "Status vs Action: This event is confirmed under server-side review; execute "
            "the directive to protect component supply."
        ),
        "suppressed_action_explainer": (
            "Status vs Action: No active disruption is attributed to this headline; "
            "maintain standard monitoring."
        ),
        "next_steps_unconfirmed": "Analyst to verify the news source, then officer to approve or reject.",
        "next_steps_confirmed": "Officer sign-off recorded; procurement team to execute approved mitigation.",
        "next_steps_suppressed": "No escalation needed; analyst logs headline as non-disruptive or out-of-scope.",
        "see_analyst_note": "See analyst report for full formulas, assumptions, and audit trail.",
    },
    "analyst": {
        "glossary_title": "READING GUIDE / GLOSSARY (TECHNICAL TERMS EXPLAINED)",
        "glossary_items": [
            "PCaR (Procurement Cost at Risk): Stressed procurement spend = Base Spend x Drop% x Spot Premium.",
            "P95 / P99: 95th / 99th percentile scenario tail outcomes (not absolute worst-case bounds).",
            "Monte Carlo: 10,000 seeded draws (seed=42); PCaR uses joint Drop% x Base x Uniform[1.3, 2.8].",
            "DAG / Grounding: Static 30-node supply-chain graph (hash 31f67108669b9208) checking entity links.",
            "Deterministic Score: Weighted sum 0.35*EB + 0.25*DR + 0.20*DC + 0.10*TC + 0.10*ED in [0, 1].",
            "5 Factors: EB=Exposure Breadth, DR=Dependency Ratio, DC=Downstream Criticality, TC=Tier-1 Centrality, ED=Exposure Depth.",
            "Band Thresholds: HIGH >= 0.60 | MEDIUM 0.45-0.60 | LOW < 0.45.",
            "Spot Premium: Uniform[1.3, 2.8] surge price multiplier; Net Benefit = Avoided Loss - Impl Cost.",
            "Event-Attributable vs Scenario: Incremental loss over LOW baseline (requires confirmed observed event).",
        ],
        "factor_warning": "Warning: Only DR is partly UN Comtrade data-informed. EB, DC, TC, ED are fixed tier-lookup constants.",
        "factor_table_note": "What this means: The score prioritizes scenarios deterministically; 4 of 5 weights rely on domain lookups.",
        "fin_table_note": "What this means: Scenario PCaR is conditional spend at risk, not company accounting or realized loss.",
        "mit_table_note": "What this means: Avoided Loss = Mean PCaR x Risk Reduction; Net Benefit = Avoided Loss - Impl Cost. Where Risk Red is 'not modelled', reduction is not estimated.",
        "limitations_trust_para": (
            "What this means for how much to trust the numbers: Treat outputs as structured scenario benchmarks "
            "for comparing mitigation options rather than audited financial forecasts. Trade shares reflect 2022 "
            "data and dependency ratios (0.38-0.45) are heuristic proxies."
        ),
    },
}


def resolve_report_role(role: Optional[str] = None) -> str:
    """Normalize report role strictly to 'officer' or 'analyst'. Unknown/missing defaults to 'officer'."""
    if not role or not isinstance(role, str):
        return "officer"
    r = role.strip().lower()
    if r in ("analyst", "admin"):
        return "analyst"
    return "officer"


def format_inr_cr(val: Any, decimals: int = 2) -> str:
    """Format INR Crore value with Indian comma grouping (e.g., 17,749.00)."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return "Not available"
    neg = val < 0
    num = abs(float(val))
    s = f"{num:.{decimals}f}"
    int_part, dec_part = s.split(".") if "." in s else (s, "")
    if len(int_part) >= 5:
        last3 = int_part[-3:]
        rest = int_part[:-3]
        groups = []
        while len(rest) > 2:
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        int_formatted = ",".join(groups) + "," + last3
    else:
        int_formatted = int_part
    res = f"{'-' if neg else ''}{int_formatted}.{dec_part}" if dec_part else f"{'-' if neg else ''}{int_formatted}"
    return res


def format_lakh_crore(val: Any) -> str:
    """Return ' (= X.XX lakh crore)' when val >= 10,000 Cr, else ''."""
    if val is None or isinstance(val, bool) or not isinstance(val, (int, float)):
        return ""
    if abs(float(val)) >= 10000.0:
        return f" ({float(val) / 100000.0:.2f} lakh crore)"
    return ""


def confidence_label(extraction_conf: Any, freshness: str, data_vintage: str = "") -> str:
    """Compute plain-word traffic-light confidence marker from CONFIDENCE_THRESHOLDS."""
    try:
        conf = float(extraction_conf) if extraction_conf is not None else 0.0
    except (TypeError, ValueError):
        conf = 0.0
    fresh = str(freshness or "")
    if conf >= CONFIDENCE_THRESHOLDS["high_min_extraction_conf"] and fresh == CONFIDENCE_THRESHOLDS["fresh_signal_label"]:
        return "[HIGH CONFIDENCE]"
    if conf >= CONFIDENCE_THRESHOLDS["medium_min_extraction_conf"] or fresh in (
        CONFIDENCE_THRESHOLDS["fresh_signal_label"],
        CONFIDENCE_THRESHOLDS["aging_signal_label"],
    ):
        return "[MEDIUM CONFIDENCE]"
    return "[LOW CONFIDENCE]"


def status_badge_text(risk_state: str, confirmed_alert_eligible: bool) -> str:
    """Return plain-English status badge for Officer header."""
    if risk_state == "confirmed_observed_disruption" and confirmed_alert_eligible:
        return "CONFIRMED EVENT - ACTION REQUIRED"
    if risk_state == "suppressed_signal":
        return "NO ACTIVE DISRUPTION - ROUTINE WATCH"
    if risk_state == "unconfirmed_standalone_scenario":
        return "WHAT-IF SCENARIO - NOT A NEWS EVENT"
    return "WATCH & PREPARE - not a confirmed event yet"


# ════════════════════════════════════════════════════════════════
# PURE DATA BUILDER
# ════════════════════════════════════════════════════════════════

def _fmt_val(val: Any, decimals: int = 2, suffix: str = "") -> str:
    """Format a numeric value or return 'Not available'."""
    if val is None or isinstance(val, bool):
        return "Not available"
    if isinstance(val, (int, float)):
        return f"{val:.{decimals}f}{suffix}"
    s = str(val).strip()
    return s if s else "Not available"


def build_report_data(result: Dict[str, Any]) -> Dict[str, Any]:
    """Pure data transformation: extracts and structures report fields.

    Does no I/O, no network calls, and no file modifications.
    Every number comes from pipeline output. Missing fields produce 'Not available'.
    """
    if not isinstance(result, dict):
        result = {}

    # 1. Headline & metadata
    raw_headline = result.get("headline") or result.get("signal", {}).get("headline") or "Semiconductor Supply Disruption"
    target_oem = result.get("target_oem") or result.get("company") or "Maruti Suzuki"
    engine_used = result.get("engine_used") or result.get("engine") or result.get("signal", {}).get("engine") or "fast"

    # 2. Extract signal
    signal = result.get("signal")
    if not signal or not isinstance(signal, dict):
        signal = {k: v for k, v in result.items() if k not in ("risk_result", "mc_result", "pcar_metrics", "grounding")}

    is_disruption = signal.get("is_disruption", True)
    disruption_type = signal.get("disruption_type")
    event_type = signal.get("event_type") or disruption_type or "Generic Disruption"
    component = signal.get("component") or "Integrated Circuits"
    regions = signal.get("affected_regions") or ([signal.get("region")] if signal.get("region") else ["Global"])
    region_str = ", ".join(str(r) for r in regions if r) if regions else "Global"
    severity_pct = signal.get("severity_pct")
    severity_level = signal.get("severity")
    duration_days = signal.get("duration_days")
    confidence = signal.get("confidence")
    confidence_reason = signal.get("confidence_reason")

    # Generic disruption check
    is_generic = (
        not disruption_type
        or str(disruption_type).strip().lower() in ("generic disruption", "generic", "none", "unknown", "")
        or str(event_type).strip().lower() in ("generic disruption", "generic", "none", "unknown", "")
    )
    generic_note = GENERIC_DISRUPTION_NOTE if is_generic else None

    # 3. Deterministic Risk Assessment
    risk_meta = result.get("risk_result")
    if not risk_meta or not isinstance(risk_meta, dict):
        try:
            risk_meta = calculate_deterministic_risk_score(signal)
        except Exception:
            risk_meta = {}

    risk_score = risk_meta.get("risk_score")
    if risk_score is None and isinstance(result.get("risk_score"), (int, float)):
        risk_score = float(result["risk_score"])

    if risk_score is not None:
        risk_band = classify_risk_band(risk_score)
        if risk_band == "HIGH":
            band_action_key = "Qualify Dual Source"
        elif risk_band == "MEDIUM":
            band_action_key = "Buffer Inventory"
        else:
            band_action_key = "Monitor & Maintain"
    else:
        risk_band = "Not available"
        band_action_key = "Monitor & Maintain"

    band_directive = risk_meta.get("recommended_action")
    if not band_directive:
        if risk_band == "HIGH":
            band_directive = "Replace Supplier / Qualify Dual-Sourcing Immediately (CSCO Directive)"
        elif risk_band == "MEDIUM":
            band_directive = "Increase Safety Stock & Active Weekly Monitoring"
        elif risk_band == "LOW":
            band_directive = "Maintain Standard Operations & Routine Watch"
        else:
            band_directive = "Not available"

    # 5-factor breakdown
    breakdown = risk_meta.get("breakdown") or result.get("risk_breakdown") or {}
    factor_table = []
    for fdef in FACTOR_METADATA:
        f_entry = breakdown.get(fdef["key"], {})
        f_val = f_entry.get("value") if isinstance(f_entry, dict) else f_entry
        factor_table.append({
            "key": fdef["key"],
            "name": fdef["name"],
            "value": f_val,
            "value_str": _fmt_val(f_val, 3),
            "weight": fdef["weight"],
            "weight_str": f"{fdef['weight']:.2f}",
            "basis": fdef["basis"],
        })

    # 4. Monte Carlo Production Drop
    mc_result = result.get("mc_result") or result.get("mc_stats") or {}
    mean_drop = mc_result.get("mean_drop")
    median_drop = mc_result.get("median_drop")
    p95_drop = mc_result.get("p95_drop")
    p99_drop = mc_result.get("p99_drop")
    n_samples = mc_result.get("n_samples")
    seed = mc_result.get("seed") or mc_result.get("random_seed")
    distribution_source = mc_result.get("distribution_source")

    # Clean mc_stats: strip raw samples array and retain summary stats + optional histogram
    mc_stats_clean = {}
    if isinstance(mc_result, dict):
        for k, v in mc_result.items():
            if k == "samples":
                continue
            mc_stats_clean[k] = v
        if "samples" in mc_result:
            try:
                import numpy as _np
                arr = _np.asarray(mc_result["samples"])
                if len(arr) > 0:
                    counts, bin_edges = _np.histogram(arr, bins=20)
                    mc_stats_clean["histogram"] = {
                        "counts": counts.tolist(),
                        "bin_edges": [round(float(b), 2) for b in bin_edges],
                    }
            except Exception:
                pass

    # 5. Financial Quantification (PCaR for Selected OEM)
    pcar_metrics = result.get("pcar_metrics")
    has_real_pcar = isinstance(pcar_metrics, dict) and pcar_metrics.get("mean_loss_crore") is not None
    pcar_mode = (
        pcar_metrics.get("pcar_mode")
        if isinstance(pcar_metrics, dict) and pcar_metrics.get("pcar_mode")
        else ("SCENARIO" if has_real_pcar else "UNAVAILABLE")
    )
    allocation_status = (
        pcar_metrics.get("allocation_status")
        if isinstance(pcar_metrics, dict) and pcar_metrics.get("allocation_status")
        else (
            "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
            if "maruti" in str(target_oem).lower()
            else "OEM_SPECIFIC_ALLOCATION_UNAVAILABLE"
        )
    )
    national_import_label = (
        pcar_metrics.get("national_import_label")
        if isinstance(pcar_metrics, dict) and pcar_metrics.get("national_import_label")
        else "INDIA_WIDE_IMPORT_EXPOSURE"
    )

    if has_real_pcar:
        effective_base_crore = pcar_metrics.get("effective_base_crore")
        mean_loss_crore = pcar_metrics.get("mean_loss_crore")
        median_loss_crore = pcar_metrics.get("median_loss_crore")
        pcar_95_crore = pcar_metrics.get("pcar_95_crore")
        pcar_99_crore = pcar_metrics.get("pcar_99_crore")
        worst_case_loss_crore = pcar_metrics.get("worst_case_loss_crore")
        extra_proc_cost = pcar_metrics.get("extra_procurement_cost_mean_crore")
    else:
        effective_base_crore = None
        mean_loss_crore = None
        median_loss_crore = None
        pcar_95_crore = None
        pcar_99_crore = None
        worst_case_loss_crore = None
        extra_proc_cost = None

    # 6. Cost-Adjusted Decision (evidence-gated & null-safe)
    ev_status = result.get("event_verification_status")
    if not ev_status:
        rs_tmp = result.get("risk_state") or ""
        if rs_tmp == "confirmed_observed_disruption" and result.get("confirmed_alert_eligible"):
            ev_status = "CONFIRMED"
        elif rs_tmp == "suppressed_signal":
            ev_status = "REJECTED"
        elif rs_tmp == "potential_scenario":
            ev_status = "POTENTIAL"
        else:
            ev_status = "UNVERIFIED"
    ev_conf = result.get("evidence_confidence") or (
        "MODERATE" if ev_status == "CONFIRMED" else ("LOW_TO_MODERATE" if ev_status == "POTENTIAL" else "LOW")
    )
    ev_conf_reason = result.get("evidence_confidence_reason") or (
        "Deterministic risk score uses tier-lookup constants and heuristic DR; independent corroboration and OEM BOM data are required for HIGH evidence confidence."
    )
    data_completeness = result.get("data_completeness") or (
        "COMPLETE_WITH_BOM" if pcar_mode == "CUSTOM_BOM" else "PARTIAL_MACRO_ONLY"
    )
    assumption_dependency = result.get("assumption_dependency") or "HIGH_TIER_LOOKUP_AND_HEURISTIC_DR"

    if risk_score is not None:
        pcar_rec = compute_cost_adjusted_recommendation(
            risk_score=float(risk_score),
            pcar_mean_crore=float(mean_loss_crore) if (has_real_pcar and mean_loss_crore is not None) else None,
            event_verification_status=ev_status,
            has_verified_exposure=(pcar_mode == "CUSTOM_BOM"),
            use_scenario_assumptions=(pcar_mode in ("SCENARIO", "CUSTOM_BOM") and has_real_pcar),
        )
        cost_adjusted_action = pcar_rec.get("recommendation", "Monitor & Verify Sources (Human Review Required)")
        options_ranked = pcar_rec.get("options_ranked", [])
    else:
        pcar_rec = None
        cost_adjusted_action = "Not available"
        options_ranked = []

    # Disagreement evaluation (only when both options have calculable net_benefit_crore)
    disagreement_sentence = None
    if pcar_rec and options_ranked:
        best_opt = options_ranked[0]
        if cost_adjusted_action != band_action_key and best_opt.get("net_benefit_crore") is not None:
            band_opt = next((opt for opt in options_ranked if opt["action"] == band_action_key), None)
            if band_opt and band_opt.get("net_benefit_crore") is not None:
                n_val = f"{best_opt['net_benefit_crore']:.2f}"
                m_val = f"{band_opt['net_benefit_crore']:.2f}"
                disagreement_sentence = DISAGREEMENT_TEMPLATE.format(
                    band_directive=band_directive,
                    action=cost_adjusted_action,
                    n_benefit=n_val,
                    m_benefit=m_val,
                    other=band_opt["action"],
                )

    # 7. Grounding Exposure
    grounding = result.get("grounding") or {}
    grounding_results = grounding.get("grounding_results") or []
    summary = grounding.get("summary") or {}
    graph_stats = summary.get("graph_stats") or {}

    verified_count = summary.get("verified_count", grounding.get("verified_count"))
    total_entities = summary.get("total_entities", grounding.get("total_entities")) or len(grounding_results)
    verification_rate = summary.get("verification_rate", grounding.get("verification_rate"))
    total_nodes = graph_stats.get("total_nodes", grounding.get("total_nodes"))
    total_edges = graph_stats.get("total_edges", grounding.get("total_edges"))

    graph_hash = grounding.get("graph_hash") or summary.get("graph_hash")
    if not graph_hash:
        try:
            from src.grounding_graph import _compute_graph_hash, get_grounding_graph
            graph_hash = _compute_graph_hash(get_grounding_graph())
        except Exception:
            graph_hash = None

    if total_nodes is None or total_edges is None:
        try:
            from src.grounding_graph import get_grounding_graph
            _G = get_grounding_graph()
            if total_nodes is None:
                total_nodes = _G.number_of_nodes()
            if total_edges is None:
                total_edges = _G.number_of_edges()
        except Exception:
            pass

    entities_list = []
    if isinstance(grounding_results, list):
        for ent in grounding_results:
            if isinstance(ent, dict):
                ename = (
                    ent.get("canonical_name")
                    or ent.get("entity_text")
                    or ent.get("entity")
                    or ent.get("name")
                    or "Entity"
                )
                is_verified = (
                    ent.get("status") in ("Graph-Verified", "verified")
                    or ent.get("in_graph") is True
                )
                estat = "In-graph" if is_verified else "Unverified, needs human review"
                entities_list.append({"name": ename, "status": estat})

    # 8. Sensitivity Analysis (Threshold distance and PCaR flip threshold)
    if risk_score is not None:
        if risk_score >= RISK_THRESHOLD_HIGH:
            dist_str = f"Exceeds HIGH threshold ({RISK_THRESHOLD_HIGH:.2f}) by +{risk_score - RISK_THRESHOLD_HIGH:.3f}; distance to MEDIUM boundary is -{risk_score - RISK_THRESHOLD_MEDIUM:.3f}."
        elif risk_score >= RISK_THRESHOLD_MEDIUM:
            dist_str = f"Distance to HIGH threshold ({RISK_THRESHOLD_HIGH:.2f}) is +{RISK_THRESHOLD_HIGH - risk_score:.3f}; distance to LOW boundary is -{risk_score - RISK_THRESHOLD_MEDIUM:.3f}."
        else:
            dist_str = f"Distance to MEDIUM threshold ({RISK_THRESHOLD_MEDIUM:.2f}) is +{RISK_THRESHOLD_MEDIUM - risk_score:.3f}; distance to HIGH ({RISK_THRESHOLD_HIGH:.2f}) is +{RISK_THRESHOLD_HIGH - risk_score:.3f}."
    else:
        dist_str = "Not available"

    pcar_flip_str = (
        " ".join(pcar_rec.get("flip_boundaries", []))
        if pcar_rec and pcar_rec.get("flip_boundaries")
        else "NOT_CALCULABLE — verified PCaR and risk-reduction inputs required."
    )

    # 9. Risk-state & PCaR attribution semantics
    cg = signal.get("claim_grounding") or {}
    event_polarity = signal.get("event_polarity") or cg.get("event_polarity") or risk_meta.get("event_polarity") or "uncertain"
    occurrence_type = signal.get("occurrence_type") or cg.get("occurrence_type") or risk_meta.get("occurrence_type") or "unknown"

    has_validated_grounding = bool(
        isinstance(result.get("signal"), dict)
        and (
            result["signal"].get("claim_grounding")
            or result["signal"].get("event_polarity")
            or result["signal"].get("occurrence_type")
        )
    )
    explicit_state = result.get("risk_state") or (risk_meta.get("risk_state") if has_validated_grounding else None)
    if explicit_state in (
        "confirmed_observed_disruption",
        "potential_scenario",
        "suppressed_signal",
        "unconfirmed_standalone_scenario",
    ):
        risk_state = explicit_state
    elif has_validated_grounding:
        risk_state = classify_risk_state(signal).get("risk_state", "unconfirmed_standalone_scenario")
    else:
        risk_state = "unconfirmed_standalone_scenario"

    requires_human_confirmation = bool(
        result.get("requires_human_confirmation")
        if result.get("requires_human_confirmation") is not None
        else risk_meta.get("requires_human_confirmation", risk_state == "potential_scenario")
    )
    confirmed_alert_eligible = bool(
        result.get("confirmed_alert_eligible")
        if result.get("confirmed_alert_eligible") is not None
        else risk_meta.get("confirmed_alert_eligible", risk_state == "confirmed_observed_disruption")
    )

    state_banner_map = {
        "confirmed_observed_disruption": "CONFIRMED OBSERVED DISRUPTION",
        "potential_scenario": "POTENTIAL SCENARIO — CONFIRMATION REQUIRED",
        "suppressed_signal": "SUPPRESSED SIGNAL — NO CONFIRMED DISRUPTION",
        "unconfirmed_standalone_scenario": "STANDALONE WHAT-IF SCENARIO — NOT A VERIFIED NEWS EVENT",
    }
    state_banner = state_banner_map.get(risk_state, "STANDALONE WHAT-IF SCENARIO — NOT A VERIFIED NEWS EVENT")
    risk_state_label = result.get("risk_state_label") or risk_meta.get("risk_state_label") or state_banner

    pcar_attribution = result.get("pcar_attribution")
    if has_real_pcar and not isinstance(pcar_attribution, dict):
        try:
            base_probs = simulate_causal_impact({"is_disruption": False, "severity": 0, "duration_days": 0})
            base_mc = run_monte_carlo(base_probs, n_samples=int(n_samples or 10000), random_seed=42)
            base_macro = calculate_pcar(base_mc, company_name="Entire Indian Automotive Industry", random_seed=42)
            if target_oem in ("Macro (aggregate)", "Entire Indian Automotive Industry"):
                base_oem = base_macro
            else:
                try:
                    base_oem = calculate_pcar_by_company(target_oem, base_macro)
                except (ValueError, KeyError):
                    base_oem = calculate_pcar(base_mc, company_name=target_oem, random_seed=42)
            pcar_attribution = compute_pcar_attribution(pcar_metrics, base_oem, risk_state=risk_state)
        except Exception:
            pcar_attribution = None

    attr_dict = pcar_attribution if isinstance(pcar_attribution, dict) else {}
    baseline_pcar_95_crore = attr_dict.get("baseline_pcar_95_crore")
    scenario_pcar_95_crore = attr_dict.get("scenario_pcar_95_crore", pcar_95_crore)
    incremental_pcar_95_crore = attr_dict.get("incremental_pcar_95_crore")
    event_attributable_pcar_95_crore = attr_dict.get("event_attributable_pcar_95_crore")
    event_attributable_pcar_eligible = bool(attr_dict.get("event_attributable_pcar_eligible", False))
    pcar_attribution_status = attr_dict.get("pcar_attribution_status", "not_available")
    pcar_attribution_label = attr_dict.get("pcar_attribution_label", state_banner)

    # 10. Formulate state-aware narrative strings (for backwards compatibility)
    p95_str = _fmt_val(p95_drop, 1, "%")
    mean_str = _fmt_val(mean_drop, 1, "%")
    pcar_95_str = _fmt_val(pcar_95_crore, 2, " Cr") if has_real_pcar else "Not available"

    if risk_state == "suppressed_signal":
        explanation = (
            f"[{state_banner}] No active supply disruption confirmed for {component} ({region_str}); "
            f"baseline model floor is not attributed to the article."
        )
        estimated_impact = (
            f"[{state_banner}] Monte Carlo baseline mean drop is {mean_str} (P95 = {p95_str}). "
            f"Baseline P95 model output for {target_oem} is {pcar_95_str}; Event-Attributable PCaR: Not Established."
        )
    elif risk_state == "potential_scenario":
        explanation = (
            f"[{state_banner}] Unconfirmed potential {event_type} affecting {component} in {region_str} "
            f"(modeled severity {severity_pct if severity_pct is not None else 'Not available'}% "
            f"for ~{duration_days if duration_days is not None else 'Not available'} days; human confirmation required)."
        )
        estimated_impact = (
            f"[{state_banner}] Conditional what-if Monte Carlo estimates mean drop of {mean_str} (P95 = {p95_str}). "
            f"Conditional scenario P95 exposure for {target_oem} is {pcar_95_str} (not realized or confirmed event-attributable loss)."
        )
    elif risk_state == "unconfirmed_standalone_scenario":
        explanation = (
            f"[{state_banner}] Standalone what-if {event_type} simulation for {component} in {region_str} "
            f"(modeled severity {severity_pct if severity_pct is not None else 'Not available'}% "
            f"for ~{duration_days if duration_days is not None else 'Not available'} days; not a verified news event)."
        )
        estimated_impact = (
            f"[{state_banner}] Standalone scenario Monte Carlo estimates mean drop of {mean_str} (P95 = {p95_str}). "
            f"Conditional scenario P95 exposure for {target_oem} is {pcar_95_str}; news-event attribution is not established."
        )
    else:
        explanation = (
            f"[{state_banner}] Detected {event_type} affecting {component} in {region_str} "
            f"with severity {severity_pct if severity_pct is not None else 'Not available'}% "
            f"for ~{duration_days if duration_days is not None else 'Not available'} days."
        )
        estimated_impact = (
            f"Monte Carlo simulation estimates a mean production drop of {mean_str} "
            f"(P95 = {p95_str}). Estimated P95 PCaR for {target_oem} is {pcar_95_str}."
        )

    return {
        "metadata": {
            "title": REPORT_TITLE,
            "pipeline_version": PIPELINE_VERSION,
            "timestamp_utc": _utc_now().strftime("%Y-%m-%d %H:%M:%S UTC"),
            "headline": raw_headline,
            "target_oem": target_oem,
            "engine": engine_used,
            "data_vintage": result.get("data_vintage") or "UN Comtrade 2022 Full Year | SIAM FY24 | 2021 Backtest",
            "selected_duration_days": result.get("selected_duration_days") or duration_days,
            "scenario_date_utc": result.get("scenario_date_utc") or _utc_now().strftime("%Y-%m-%d"),
            "freshness_classification": result.get("freshness_classification") or (signal.get("claim_grounding") or {}).get("source_metadata", {}).get("freshness_classification") or "Unverified Date",
        },
        "signal": {
            "is_disruption": is_disruption,
            "disruption_type": disruption_type or "Generic Disruption",
            "event_type": event_type,
            "component": component,
            "region": region_str,
            "severity_pct": severity_pct,
            "severity_level": severity_level,
            "duration_days": duration_days,
            "confidence": confidence,
            "confidence_reason": confidence_reason or "Automated signal extraction",
            "generic_note": generic_note,
            "event_polarity": event_polarity,
            "occurrence_type": occurrence_type,
        },
        "risk": {
            "risk_score": risk_score,
            "risk_band": risk_band,
            "risk_state": risk_state,
            "risk_state_label": risk_state_label,
            "state_banner": state_banner,
            "event_verification_status": ev_status,
            "evidence_confidence": ev_conf,
            "evidence_confidence_reason": ev_conf_reason,
            "data_completeness": data_completeness,
            "assumption_dependency": assumption_dependency,
            "requires_human_confirmation": requires_human_confirmation,
            "confirmed_alert_eligible": confirmed_alert_eligible,
            "confirmed_incident_summary_eligible": risk_state == "confirmed_observed_disruption",
            "band_directive": band_directive,
            "factors": factor_table,
            "threshold_info": f"LOW < {RISK_THRESHOLD_MEDIUM:.2f}, MEDIUM {RISK_THRESHOLD_MEDIUM:.2f}-{RISK_THRESHOLD_HIGH:.2f}, HIGH >= {RISK_THRESHOLD_HIGH:.2f}",
        },
        "mc": {
            "mean_drop": mean_drop,
            "median_drop": median_drop,
            "p95_drop": p95_drop,
            "p99_drop": p99_drop,
            "n_samples": n_samples,
            "seed": seed,
            "distribution_source": distribution_source,
        },
        "pcar": {
            "has_real_pcar": has_real_pcar,
            "pcar_mode": pcar_mode,
            "allocation_status": allocation_status,
            "national_import_label": national_import_label,
            "scenario_label": (
                "SCENARIO - NOT VERIFIED PROCUREMENT" if pcar_mode == "SCENARIO" else None
            ),
            "company_name": target_oem,
            "effective_base_crore": effective_base_crore,
            "mean_loss_crore": mean_loss_crore,
            "median_loss_crore": median_loss_crore,
            "pcar_95_crore": pcar_95_crore,
            "pcar_99_crore": pcar_99_crore,
            "worst_case_loss_crore": worst_case_loss_crore,
            "extra_procurement_cost_crore": extra_proc_cost,
            "baseline_pcar_95_crore": baseline_pcar_95_crore,
            "scenario_pcar_95_crore": scenario_pcar_95_crore,
            "incremental_pcar_95_crore": incremental_pcar_95_crore,
            "event_attributable_pcar_95_crore": event_attributable_pcar_95_crore,
            "event_attributable_pcar_eligible": event_attributable_pcar_eligible,
            "pcar_attribution_status": pcar_attribution_status,
            "pcar_attribution_label": pcar_attribution_label,
            "pcar_attribution": pcar_attribution,
            "formula": "PCaR = Drop% x Base x Spot premium U[1.3, 2.8]",
            "metric_version": METRIC_VERSION,
            "assumptions": dict(PCAR_ASSUMPTIONS),
            "disclaimer": FRONTEND_ESTIMATE_NOTE,
        },
        "decision": {
            "band_directive": band_directive,
            "cost_adjusted_action": cost_adjusted_action,
            "options_ranked": options_ranked,
            "disagreement_sentence": disagreement_sentence,
            "assumption_note": OPTIONS_ASSUMPTION_NOTE,
        },
        "grounding": {
            "verified_count": verified_count,
            "total_entities": total_entities,
            "verification_rate": verification_rate,
            "entities": entities_list,
            "graph_hash": graph_hash,
            "total_nodes": total_nodes,
            "total_edges": total_edges,
        },
        "sensitivity": {
            "distance_to_threshold": dist_str,
            "pcar_flip_threshold": pcar_flip_str,
        },
        "limits": {
            "confidence_limits_text": CONFIDENCE_LIMITS_TEXT,
            "footer_text": FOOTER_TEXT,
        },
        "operational_simulation": result.get("operational_simulation"),
        "duration_analysis": result.get("duration_analysis"),
        "tradestat_summary": result.get("tradestat_summary"),
        "automotive_end_use_summary": result.get("automotive_end_use_summary"),
        "access_context": result.get("access_context") or {
            "username": "authenticated_user",
            "roles": ["officer"],
            "report_role": "officer",
        },
        "system_health": result.get("system_health") or {
            "api_version": METRIC_VERSION,
            "graph_hash": graph_hash,
            "graph_nodes": total_nodes,
            "graph_edges": total_edges,
        },
        # Backwards compatibility fields
        "explanation": explanation,
        "estimated_impact": estimated_impact,
        "recommended_action": cost_adjusted_action if cost_adjusted_action != "Not available" else band_directive,
        "risk_score": risk_score,
        "risk_breakdown": breakdown,
        "mc_stats": mc_stats_clean,
        "pcar_rec": pcar_rec or {},
    }


# ════════════════════════════════════════════════════════════════
# RAW PDF 1.4 RENDERER (A4, 3 PAGES, HELVETICA & COURIER)
# ════════════════════════════════════════════════════════════════

def _ascii_sanitize(text: Any) -> str:
    """Ensure strictly 7-bit ASCII safe text for PDF Type1 fonts."""
    if text is None:
        return "Not available"
    s = str(text)
    # Common Unicode replacements (preserve single spacing around em-dash)
    s = s.replace(" \u2014 ", " - ").replace("\u20b9", "INR ").replace("\u2265", ">=").replace("\u2264", "<=")
    s = s.replace("\u2014", " - ").replace("\u2013", "-").replace("\u2018", "'").replace("\u2019", "'")
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u00a0", " ")
    # Strip any remaining non-ASCII bytes
    clean = "".join(ch if 32 <= ord(ch) <= 126 or ch == "\n" else " " for ch in s)
    return clean


def _esc_pdf(text: Any) -> str:
    """Escape PDF text literal syntax (parentheses and backslashes)."""
    s = _ascii_sanitize(text)
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _wrap_text(text: str, max_chars: int = 80) -> List[str]:
    """Wrap text into lines without slicing or word breaking."""
    text = _ascii_sanitize(text)
    words = text.split()
    if not words:
        return [""]
    lines = []
    current_line = []
    current_len = 0
    for word in words:
        if current_len + len(word) + (1 if current_line else 0) <= max_chars:
            current_line.append(word)
            current_len += len(word) + (1 if len(current_line) > 1 else 0)
        else:
            if current_line:
                lines.append(" ".join(current_line))
            current_line = [word]
            current_len = len(word)
    if current_line:
        lines.append(" ".join(current_line))
    return lines


class PDFPageBuilder:
    """Helper to build raw PDF commands for a single A4 page."""

    def __init__(self, page_num: int, total_pages: int = 3):
        self.page_num = page_num
        self.total_pages = total_pages
        self.commands = []
        self.margin_x = 50
        self.page_width = 595
        self.page_height = 842
        self.curr_y = 792

    def add_rect(self, x: float, y: float, w: float, h: float, r: float, g: float, b: float, fill: bool = True):
        cmd = f"{r:.2f} {g:.2f} {b:.2f} rg\n{x:.1f} {y:.1f} {w:.1f} {h:.1f} re {'f' if fill else 's'}\n"
        self.commands.append(cmd)

    def add_line(self, x1: float, y1: float, x2: float, y2: float, r: float = 0.8, g: float = 0.8, b: float = 0.8):
        cmd = f"{r:.2f} {g:.2f} {b:.2f} RG 1 w\n{x1:.1f} {y1:.1f} m {x2:.1f} {y2:.1f} l S\n"
        self.commands.append(cmd)

    def add_text(
        self,
        text: str,
        x: float,
        y: float,
        font: str = "/F2",
        size: float = 10,
        r: float = 0,
        g: float = 0,
        b: float = 0,
    ):
        esc_t = _esc_pdf(text)
        cmd = f"BT {font} {size:.1f} Tf {r:.2f} {g:.2f} {b:.2f} rg {x:.1f} {y:.1f} Td ({esc_t}) Tj ET\n"
        self.commands.append(cmd)

    def add_wrapped_text(
        self,
        text: str,
        x: float,
        start_y: float,
        max_chars: int = 80,
        line_height: float = 13,
        font: str = "/F2",
        size: float = 9.5,
        r: float = 0.1,
        g: float = 0.1,
        b: float = 0.1,
    ) -> float:
        lines = _wrap_text(text, max_chars)
        y = start_y
        for line in lines:
            self.add_text(line, x, y, font=font, size=size, r=r, g=g, b=b)
            y -= line_height
        return y

    def finish_footer(self):
        # Footer dividing line and unbroken full disclaimer (fits 495pt A4 content width)
        self.add_line(self.margin_x, 48, self.page_width - self.margin_x, 48, 0.75, 0.75, 0.75)
        self.add_text(FOOTER_TEXT, self.margin_x, 37, font="/F2", size=6.0, r=0.45, g=0.45, b=0.45)
        self.add_text(f"Page {self.page_num} of {self.total_pages}", self.margin_x, 26, font="/F2", size=7.0, r=0.45, g=0.45, b=0.45)

    def get_stream(self) -> str:
        self.finish_footer()
        return "".join(self.commands)


def build_officer_sections(data: Dict[str, Any]) -> Dict[str, Any]:
    """Build deterministic plain-language sections (A-H) for the Officer role."""
    meta = data.get("metadata", {})
    sig = data.get("signal", {})
    risk = data.get("risk", {})
    mc = data.get("mc", {})
    pcar = data.get("pcar", {})
    dec = data.get("decision", {})

    oem = meta.get("target_oem") or "Target OEM"
    risk_state = risk.get("risk_state", "unconfirmed_standalone_scenario")
    confirmed_elig = bool(risk.get("confirmed_alert_eligible", False))
    state_banner = risk.get("state_banner", "STANDALONE WHAT-IF SCENARIO - NOT A VERIFIED NEWS EVENT")
    badge = status_badge_text(risk_state, confirmed_elig)

    freshness = str(meta.get("freshness_classification") or "Unverified Date")
    date_note = (
        "News publication date is unverified; treat timing with caution."
        if "unverified" in freshness.lower()
        else f"News date status: {freshness} ({meta.get('scenario_date_utc', 'N/A')})."
    )
    dur_str = _fmt_val(sig.get("duration_days"), 0, " days")
    what_happened = (
        f"Headline: \"{meta.get('headline', '')}\". "
        f"This {sig.get('event_type', 'supply event')} involves {sig.get('component', 'semiconductor inputs')} "
        f"in {sig.get('region', 'key supplier regions')} for an expected duration of {dur_str}. {date_note}"
    )

    risk_band = str(risk.get("risk_band", "LOW"))
    risk_score_str = _fmt_val(risk.get("risk_score"), 3)
    band_meaning = {
        "HIGH": "Immediate preparation or supplier diversification is warranted.",
        "MEDIUM": "Elevated watch and buffer-stock review are advised.",
        "LOW": "Routine monitoring is sufficient under standard operations.",
    }.get(risk_band, "Routine monitoring is advised.")
    why_matters = (
        f"Supply chain link: Gallium/Germanium -> Semiconductor Chips -> Automotive ECU -> {oem} vehicles. "
        f"Risk level: {risk_band} (score {risk_score_str}) - {band_meaning}"
    )

    has_pcar = bool(pcar.get("has_real_pcar"))
    p95_val = pcar.get("pcar_95_crore")
    mean_val = pcar.get("mean_loss_crore")
    base_val = pcar.get("effective_base_crore")
    if has_pcar and p95_val is not None:
        p95_fmt = format_inr_cr(p95_val, 2)
        p95_lakh = format_lakh_crore(p95_val)
        mean_fmt = format_inr_cr(mean_val, 2) if mean_val is not None else "Not available"
        base_fmt = format_inr_cr(base_val, 2) if base_val is not None else "Not available"
        attr_val = pcar.get("event_attributable_pcar_95_crore")
        attr_str = (
            f"INR {format_inr_cr(attr_val, 2)} Cr"
            if (pcar.get("event_attributable_pcar_eligible") and attr_val is not None)
            else "Not Established"
        )
        money_lines = [
            f"Planning figure: about INR {p95_fmt} Cr{p95_lakh} (1 in 20 chance of being worse).",
            f"Expected (average) exposure: INR {mean_fmt} Cr | Exposed base spend: INR {base_fmt} Cr | Event-attributable: {attr_str}.",
        ]
    else:
        alloc_status = pcar.get("allocation_status", "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE")
        money_lines = [
            f"Planning figure: UNAVAILABLE ({alloc_status} - procurement/BOM evidence required).",
            "India HS 8542 (INR 1,33,814.34 Cr) = INDIA-WIDE IMPORT EXPOSURE | Event-attributable: Not Established.",
        ]
    mean_drop_str = _fmt_val(mc.get("mean_drop"), 1, "%")
    p95_drop_str = _fmt_val(mc.get("p95_drop"), 1, "%")
    money_lines.append(
        f"Production impact: about {mean_drop_str} fewer vehicles during the disruption; in a bad case about {p95_drop_str}."
    )
    money_lines.append(ROLE_TEXT["officer"]["what_if_notice"])

    band_dir = dec.get("band_directive", "Not available")
    cost_act = dec.get("cost_adjusted_action", "Not available")
    ranked = dec.get("options_ranked") or []
    best_opt = ranked[0] if ranked else None
    if best_opt:
        nb_val = best_opt.get("net_benefit_crore")
        nb_str = f"INR {format_inr_cr(nb_val, 2)} Cr ({best_opt.get('benefit_status', 'SCENARIO')})" if nb_val is not None else f"NOT_CALCULABLE ({best_opt.get('reason', 'RISK_REDUCTION_NOT_MODELLED')})"
        opt_line = (
            f"Recommended option: {best_opt.get('action')} - cost INR {format_inr_cr(best_opt.get('impl_cost_crore'), 2)} Cr, "
            f"takes about {best_opt.get('lead_time_weeks', 0)} weeks, net benefit {nb_str}."
        )
    else:
        opt_line = "Recommended option details: Not available."

    if risk_state == "confirmed_observed_disruption" and confirmed_elig:
        status_action_exp = ROLE_TEXT["officer"]["confirmed_action_explainer"]
        next_steps = ROLE_TEXT["officer"]["next_steps_confirmed"]
    elif risk_state == "suppressed_signal":
        status_action_exp = ROLE_TEXT["officer"]["suppressed_action_explainer"]
        next_steps = ROLE_TEXT["officer"]["next_steps_suppressed"]
    else:
        status_action_exp = ROLE_TEXT["officer"]["unconfirmed_action_explainer"]
        next_steps = ROLE_TEXT["officer"]["next_steps_unconfirmed"]

    action_lines = [
        f"Band Directive: {band_dir}",
        f"Cost-Adjusted Action: {cost_act}",
        opt_line,
        status_action_exp,
    ]
    if dec.get("disagreement_sentence"):
        disagree = dec["disagreement_sentence"]
        suffix = "Costs and reductions are illustrative model assumptions."
        if disagree.endswith(suffix):
            head = disagree[: -len(suffix)].strip()
            if head:
                action_lines.append(head)
            action_lines.append(suffix)
        else:
            action_lines.append(disagree)
    else:
        action_lines.append(OPTIONS_ASSUMPTION_NOTE)

    conf_badge = confidence_label(sig.get("confidence"), freshness, str(meta.get("data_vintage", "")))
    how_sure = (
        f"{conf_badge} Signal extraction confidence: {_fmt_val(sig.get('confidence'), 2)} | "
        f"News freshness: {freshness} | Trade baseline vintage: {meta.get('data_vintage', 'UN Comtrade 2022')}."
    )

    return {
        "oem": oem,
        "badge": badge,
        "state_banner": state_banner,
        "what_happened": what_happened,
        "generic_note": sig.get("generic_note"),
        "why_matters": why_matters,
        "money_lines": money_lines,
        "action_lines": action_lines,
        "how_sure": how_sure,
        "next_steps": next_steps,
    }


def build_analyst_sections(data: Dict[str, Any]) -> Dict[str, Any]:
    """Build supplemental technical explanations and worked formula text for the Analyst role."""
    pcar = data.get("pcar", {})
    mc = data.get("mc", {})
    sens = data.get("sensitivity", {})
    base_val = _fmt_val(pcar.get("effective_base_crore"), 2)
    p95_drop = _fmt_val(mc.get("p95_drop"), 1, "%")
    p95_pcar = _fmt_val(pcar.get("pcar_95_crore"), 2, " INR Cr") if pcar.get("has_real_pcar") else "Not available"
    if not pcar.get("has_real_pcar"):
        worked_line = (
            f"Allocation Status: {pcar.get('allocation_status', 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE')} "
            f"- India HS 8542 = INDIA-WIDE IMPORT EXPOSURE; OEM procurement/BOM evidence required."
        )
    else:
        mode_tag = "[SCENARIO - NOT VERIFIED PROCUREMENT] " if pcar.get("pcar_mode") == "SCENARIO" else "[CUSTOM_BOM] "
        worked_line = (
            f"{mode_tag}Worked Check: Base Spend ({base_val} Cr) x P95 Drop ({p95_drop}) x Spot Premium U[1.3, 2.8] -> P95 = {p95_pcar}"
        )
    return {
        "glossary_title": ROLE_TEXT["analyst"]["glossary_title"],
        "glossary_items": ROLE_TEXT["analyst"]["glossary_items"],
        "factor_warning": ROLE_TEXT["analyst"]["factor_warning"],
        "factor_table_note": ROLE_TEXT["analyst"]["factor_table_note"],
        "worked_formula_line": worked_line,
        "fin_table_note": ROLE_TEXT["analyst"]["fin_table_note"],
        "mit_table_note": ROLE_TEXT["analyst"]["mit_table_note"],
        "threshold_explain": f"Threshold Note: {sens.get('distance_to_threshold', '')} - shows margin before the risk band changes.",
        "flip_explain": f"Flip Note: {sens.get('pcar_flip_threshold', '')} - shows loss level where mitigation switches.",
        "limitations_trust_para": ROLE_TEXT["analyst"]["limitations_trust_para"],
    }


def _assemble_pdf_pages(page_builders: List[PDFPageBuilder]) -> bytes:
    """Assemble a list of PDFPageBuilder objects into a valid raw PDF 1.4 byte stream."""
    total = len(page_builders)
    for idx, pb in enumerate(page_builders, 1):
        pb.page_num = idx
        pb.total_pages = total

    # Page object IDs: 3 .. 3+total-1; Content stream IDs: 3+total .. 3+2*total-1; Fonts: next 3 IDs
    first_page_id = 3
    first_stream_id = first_page_id + total
    font1_id = first_stream_id + total
    font2_id = font1_id + 1
    font3_id = font1_id + 2

    kids_str = " ".join(f"{first_page_id + i} 0 R" for i in range(total))
    objs = [
        "1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        f"2 0 obj\n<< /Type /Pages /Kids [{kids_str}] /Count {total} >>\nendobj\n",
    ]
    for i in range(total):
        pid = first_page_id + i
        sid = first_stream_id + i
        objs.append(
            f"{pid} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {sid} 0 R "
            f"/Resources << /Font << /F1 {font1_id} 0 R /F2 {font2_id} 0 R /F3 {font3_id} 0 R >> >> >>\nendobj\n"
        )
    for i, pb in enumerate(page_builders):
        sid = first_stream_id + i
        stream = pb.get_stream()
        objs.append(f"{sid} 0 obj\n<< /Length {len(stream)} >>\nstream\n{stream}\nendstream\nendobj\n")

    objs.extend([
        f"{font1_id} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n",
        f"{font2_id} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"{font3_id} 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
    ])

    header = "%PDF-1.4\n"
    offsets = [0]
    body = ""
    curr_offset = len(header.encode("ascii"))
    for obj in objs:
        offsets.append(curr_offset)
        body += obj
        curr_offset += len(obj.encode("ascii"))

    xref_offset = curr_offset
    xref = f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n"
    for off in offsets[1:]:
        xref += f"{off:010d} 00000 n \n"
    trailer = f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    return (header + body + xref + trailer).encode("ascii")


# ── Enterprise Design System Palette ────────────────────────────────
PALETTE = {
    "navy": (0.08, 0.17, 0.27),       # #142B46
    "slate": (0.32, 0.39, 0.47),      # #526477
    "teal": (0.09, 0.55, 0.53),       # #168C88
    "bg_light": (0.96, 0.97, 0.98),   # #F5F7FA
    "bg_tint": (0.92, 0.95, 0.97),    # #EBF2F7
    "border": (0.82, 0.85, 0.89),     # #D1D9E3
    "text": (0.10, 0.12, 0.16),
    "muted": (0.38, 0.42, 0.48),
    "high": (0.71, 0.14, 0.09),       # Restrained red
    "medium": (0.71, 0.28, 0.03),     # Amber
    "low": (0.02, 0.46, 0.28),        # Green
    "unavail": (0.40, 0.44, 0.52),    # Neutral grey
}


def _band_color(band_or_status: str) -> Tuple[float, float, float]:
    s = str(band_or_status or "").upper()
    if "HIGH" in s or "CONFIRMED" in s or "REJECTED" in s:
        if "LOW" in s:
            return PALETTE["low"]
        if "CONFIRMED" in s:
            return PALETTE["teal"]
        return PALETTE["high"]
    if "MEDIUM" in s or "POTENTIAL" in s or "MODERATE" in s or "SCENARIO" in s:
        return PALETTE["medium"]
    if "LOW" in s or "PASS" in s:
        return PALETTE["low"]
    return PALETTE["unavail"]


class ReportDocument:
    """Reusable multi-page enterprise PDF composer with auto-pagination & repeating table headers."""

    def __init__(self, header_title: str, role_label: str):
        self.header_title = _ascii_sanitize(header_title)
        self.role_label = _ascii_sanitize(role_label)
        self.pages: List[PDFPageBuilder] = []
        self.curr: Optional[PDFPageBuilder] = None
        self.y: float = 755.0
        self.bottom_limit: float = 64.0

    def new_page(self, is_cover: bool = False) -> PDFPageBuilder:
        p = PDFPageBuilder(len(self.pages) + 1, 1)
        self.pages.append(p)
        self.curr = p
        if not is_cover:
            p.add_rect(50, 804, 495, 22, *PALETTE["navy"], fill=True)
            p.add_text(self.header_title[:74], 58, 811, font="/F1", size=8.0, r=1.0, g=1.0, b=1.0)
            p.add_text(f"ROLE: {self.role_label}", 458, 811, font="/F1", size=7.5, r=0.65, g=0.90, b=0.90)
            p.add_line(50, 798, 545, 798, *PALETTE["teal"])
            self.y = 782.0
        else:
            self.y = 790.0
        return p

    def ensure_space(self, needed_height: float):
        if self.curr is None or (self.y - needed_height) < self.bottom_limit:
            self.new_page(is_cover=False)

    def add_cover_page(
        self,
        report_type: str,
        subtitle: str,
        meta: Dict[str, Any],
        risk_state_banner: str,
        ev_status: str,
        ev_conf: str,
        classification: str = "Internal Governance & Academic Evaluation",
    ):
        p = self.new_page(is_cover=True)
        p.add_rect(0, 610, 595, 232, *PALETTE["navy"], fill=True)
        p.add_rect(0, 604, 595, 6, *PALETTE["teal"], fill=True)

        p.add_text("SUPPLY CHAIN RISK INTELLIGENCE | v2.0.0", 50, 792, font="/F1", size=9.0, r=0.55, g=0.88, b=0.88)
        y_cov = p.add_wrapped_text(
            "Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions",
            50, 756, max_chars=48, line_height=20, font="/F1", size=16.5, r=1.0, g=1.0, b=1.0
        )
        p.add_text(report_type, 50, y_cov - 10, font="/F1", size=13.0, r=0.75, g=0.92, b=0.95)
        p.add_wrapped_text(subtitle, 50, y_cov - 30, max_chars=74, line_height=12, font="/F2", size=9.5, r=0.85, g=0.90, b=0.95)

        p.add_rect(50, 390, 495, 185, *PALETTE["bg_light"], fill=True)
        p.add_rect(50, 390, 495, 185, *PALETTE["border"], fill=False)
        p.add_rect(50, 569, 495, 6, *PALETTE["navy"], fill=True)

        p.add_text("REPORT METADATA & GOVERNANCE CONTEXT", 64, 550, font="/F1", size=10.0, r=PALETTE["navy"][0], g=PALETTE["navy"][1], b=PALETTE["navy"][2])
        rows = [
            ("Report Type", report_type),
            ("Authenticated Role", self.role_label),
            ("Target OEM Scope", str(meta.get("target_oem") or "Maruti Suzuki")),
            ("Generated (UTC)", str(meta.get("timestamp_utc") or "UTC")),
            ("Report Version", f"v{meta.get('metric_version', METRIC_VERSION)}"),
            ("Classification", classification),
            ("Signal Freshness", f"{meta.get('freshness_classification', 'Unverified Date')} ({meta.get('scenario_date_utc', 'N/A')})"),
            ("Event Status", f"{ev_status} | Evidence Confidence: {ev_conf}"),
        ]
        cy = 528.0
        for lbl, val in rows:
            p.add_text(f"{lbl}:", 64, cy, font="/F1", size=8.8, r=PALETTE["slate"][0], g=PALETTE["slate"][1], b=PALETTE["slate"][2])
            p.add_text(_ascii_sanitize(val)[:68], 200, cy, font="/F2", size=8.8, r=PALETTE["text"][0], g=PALETTE["text"][1], b=PALETTE["text"][2])
            cy -= 17.0

        col = _band_color(ev_status)
        p.add_rect(50, 302, 495, 66, *PALETTE["bg_tint"], fill=True)
        p.add_rect(50, 302, 6, 66, *col, fill=True)
        p.add_text("VERIFICATION & SCENARIO BOUNDARY NOTICE", 66, 350, font="/F1", size=9.5, r=col[0], g=col[1], b=col[2])
        p.add_wrapped_text(
            f"Active Classification: {risk_state_banner}. This report provides evidence-based supply-chain risk assessment, dependency analysis and conditional scenario decision support. It does not predict the occurrence of future disruptions, establish a confirmed incident, or constitute audited OEM procurement or accounting data.",
            66, 334, max_chars=82, line_height=11.0, font="/F2", size=8.3, r=PALETTE["text"][0], g=PALETTE["text"][1], b=PALETTE["text"][2]
        )

        p.add_text("VALUE CHAIN SCOPE", 50, 272, font="/F1", size=9.5, r=PALETTE["navy"][0], g=PALETTE["navy"][1], b=PALETTE["navy"][2])
        y_sc = p.add_wrapped_text(
            "Selected critical metals within HS 8112, including Gallium and Germanium (not separately identifiable in the current 4-digit classification), connect to semiconductor material processing, semiconductor devices (HS 8541), integrated circuits (HS 8542), automotive ECU/sensor assembly and Indian passenger vehicle OEMs.",
            50, 256, max_chars=88, line_height=11.0, font="/F2", size=8.1, r=PALETTE["slate"][0], g=PALETTE["slate"][1], b=PALETTE["slate"][2]
        )
        p.add_line(50, y_sc - 2, 545, y_sc - 2, *PALETTE["border"])
        p.add_wrapped_text(
            "Classification limitation: HS 8112 is a broad commodity heading. Element-specific Gallium/Germanium values require 8-digit tariff-line evidence.",
            50, y_sc - 16, max_chars=88, line_height=11.0, font="/F2", size=8.1, r=PALETTE["muted"][0], g=PALETTE["muted"][1], b=PALETTE["muted"][2]
        )
        self.new_page(is_cover=False)

    def add_section_heading(self, title: str):
        self.ensure_space(34)
        self.y -= 4
        self.curr.add_text(_ascii_sanitize(title), 50, self.y, font="/F1", size=11.0, r=PALETTE["navy"][0], g=PALETTE["navy"][1], b=PALETTE["navy"][2])
        self.curr.add_line(50, self.y - 4, 545, self.y - 4, *PALETTE["teal"])
        self.y -= 17

    def add_paragraph(self, text: str, size: float = 8.8, max_chars: int = 88, color: Tuple[float, float, float] = None, font: str = "/F2", indent: float = 52):
        c = color or PALETTE["text"]
        lines = _wrap_text(_ascii_sanitize(text), max_chars)
        lh = size + 3.2
        for line in lines:
            self.ensure_space(lh + 4)
            self.curr.add_text(line, indent, self.y, font=font, size=size, r=c[0], g=c[1], b=c[2])
            self.y -= lh
        self.y -= 2

    def add_bullets(self, items: List[str], size: float = 8.6, max_chars: int = 84):
        for item in items:
            if item:
                self.add_paragraph(f"- {item}", size=size, max_chars=max_chars, indent=54)

    def add_kpi_row(self, cards: List[Tuple[str, str, str]]):
        if not cards:
            return
        self.ensure_space(58)
        n = min(4, len(cards))
        gap = 8.0
        total_w = 495.0
        card_w = (total_w - gap * (n - 1)) / n
        card_h = 46.0
        top_y = self.y
        for idx, (lbl, val, ckey) in enumerate(cards[:4]):
            x = 50.0 + idx * (card_w + gap)
            col = _band_color(ckey)
            self.curr.add_rect(x, top_y - card_h, card_w, card_h, *PALETTE["bg_light"], fill=True)
            self.curr.add_rect(x, top_y - card_h, card_w, card_h, *PALETTE["border"], fill=False)
            self.curr.add_rect(x, top_y - 4, card_w, 4, *col, fill=True)
            self.curr.add_text(_ascii_sanitize(lbl)[:24], x + 7, top_y - 16, font="/F2", size=7.2, r=PALETTE["muted"][0], g=PALETTE["muted"][1], b=PALETTE["muted"][2])
            self.curr.add_text(_ascii_sanitize(val)[:22], x + 7, top_y - 34, font="/F1", size=9.8, r=col[0], g=col[1], b=col[2])
        self.y -= (card_h + 10)

    def add_panel(self, title: str, lines: List[str], border_color: Tuple[float, float, float] = None, bg_color: Tuple[float, float, float] = None):
        bc = border_color or PALETTE["teal"]
        bg = bg_color or PALETTE["bg_light"]
        wrapped_all: List[str] = []
        for ln in lines:
            wrapped_all.extend(_wrap_text(_ascii_sanitize(ln), 84))
        box_h = 22 + len(wrapped_all) * 11.2 + 6
        self.ensure_space(box_h + 8)
        top_y = self.y
        self.curr.add_rect(50, top_y - box_h, 495, box_h, *bg, fill=True)
        self.curr.add_rect(50, top_y - box_h, 4, box_h, *bc, fill=True)
        self.curr.add_text(_ascii_sanitize(title), 60, top_y - 14, font="/F1", size=8.8, r=bc[0], g=bc[1], b=bc[2])
        cy = top_y - 27
        for wl in wrapped_all:
            self.curr.add_text(wl, 60, cy, font="/F2", size=8.0, r=PALETTE["text"][0], g=PALETTE["text"][1], b=PALETTE["text"][2])
            cy -= 11.2
        self.y = top_y - box_h - 8

    def add_data_table(self, headers: List[str], rows: List[List[str]], col_widths: List[float]):
        def _draw_header():
            self.ensure_space(34)
            self.curr.add_rect(50, self.y - 14, sum(col_widths), 16, *PALETTE["navy"], fill=True)
            cx = 54.0
            for idx, h in enumerate(headers):
                max_c = max(4, int((col_widths[idx] - 6) / 4.6))
                self.curr.add_text(_ascii_sanitize(h)[:max_c], cx, self.y - 10, font="/F1", size=7.6, r=1.0, g=1.0, b=1.0)
                cx += col_widths[idx]
            self.y -= 18

        _draw_header()
        for r_idx, row in enumerate(rows):
            wrapped_cells = []
            max_lines = 1
            for c_idx, cell in enumerate(row):
                max_c = max(6, int((col_widths[c_idx] - 6) / 4.4))
                wlines = _wrap_text(_ascii_sanitize(cell), max_c) or [""]
                wrapped_cells.append(wlines)
                max_lines = max(max_lines, len(wlines))
            row_h = max_lines * 10.2 + 5
            if (self.y - row_h) < self.bottom_limit:
                self.new_page(is_cover=False)
                _draw_header()
            if r_idx % 2 == 1:
                self.curr.add_rect(50, self.y - row_h + 3, sum(col_widths), row_h, *PALETTE["bg_light"], fill=True)
            cx = 54.0
            for c_idx, wlines in enumerate(wrapped_cells):
                for l_idx, wl in enumerate(wlines):
                    self.curr.add_text(wl, cx, self.y - 7 - l_idx * 10.2, font="/F2", size=7.5, r=PALETTE["text"][0], g=PALETTE["text"][1], b=PALETTE["text"][2])
                cx += col_widths[c_idx]
            self.curr.add_line(50, self.y - row_h + 3, 50 + sum(col_widths), self.y - row_h + 3, *PALETTE["border"])
            self.y -= row_h
        self.y -= 6

    def add_bar_chart(self, title: str, items: List[Tuple[str, float, str]], max_val: float = 1.0):
        valid = [(lbl, val, val_str) for lbl, val, val_str in items if val is not None]
        if not valid:
            return
        chart_h = 22 + len(valid) * 16 + 6
        self.ensure_space(chart_h + 8)
        self.curr.add_text(_ascii_sanitize(title), 52, self.y - 2, font="/F1", size=8.8, r=PALETTE["navy"][0], g=PALETTE["navy"][1], b=PALETTE["navy"][2])
        cy = self.y - 18
        bar_max_w = 240.0
        for lbl, val, val_str in valid:
            frac = max(0.0, min(1.0, float(val) / max_val if max_val > 0 else 0.0))
            self.curr.add_text(_ascii_sanitize(lbl)[:28], 54, cy, font="/F2", size=7.8, r=PALETTE["text"][0], g=PALETTE["text"][1], b=PALETTE["text"][2])
            self.curr.add_rect(210, cy - 2, bar_max_w, 9, *PALETTE["bg_light"], fill=True)
            if frac > 0:
                self.curr.add_rect(210, cy - 2, bar_max_w * frac, 9, *PALETTE["teal"], fill=True)
            self.curr.add_text(_ascii_sanitize(val_str), 458, cy, font="/F1", size=7.8, r=PALETTE["navy"][0], g=PALETTE["navy"][1], b=PALETTE["navy"][2])
            cy -= 16
        self.y = cy - 6

    def build_bytes(self) -> bytes:
        total = len(self.pages)
        for idx, p in enumerate(self.pages, start=1):
            p.page_num = idx
            p.total_pages = total
        return _assemble_pdf_pages(self.pages)


def _pcar_display_summary(pcar: Dict[str, Any]) -> Tuple[str, str]:
    if pcar.get("has_real_pcar") and pcar.get("pcar_95_crore") is not None:
        mode = pcar.get("pcar_mode", "SCENARIO")
        tag = "CUSTOM_BOM" if mode == "CUSTOM_BOM" else "SCENARIO - NOT VERIFIED PROCUREMENT"
        return f"INR {format_inr_cr(pcar.get('pcar_95_crore'), 2)} Cr ({tag})", mode
    return f"UNAVAILABLE ({pcar.get('allocation_status', 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE')})", "UNAVAILABLE"


def _add_probabilistic_oem_table(doc: "ReportDocument", plain_language: bool = False) -> None:
    """Render probabilistic 4-OEM comparison (HS 8542, public trade data, no BOM required)."""
    try:
        from src.oem_probabilistic_pcar import estimate_all_oems_probabilistic_pcar
        all_oems = estimate_all_oems_probabilistic_pcar(hs_code="8542", disruption_duration_days=14, severity_score=0.65).get("oems", {})
        if not all_oems:
            return
        rows = []
        for name in ("Maruti Suzuki", "Tata Motors", "Hyundai India", "Mahindra"):
            item = all_oems.get(name)
            if not item:
                continue
            u = item.get("uncertainty_range_crore", {})
            rows.append([
                name,
                f"{item.get('oem_allocation_share_pct', 0):.2f}%",
                f"INR {item.get('estimated_horizon_exposure_crore', 0):.2f} Cr",
                f"INR {item.get('mean_loss_crore', 0):.2f} Cr",
                f"INR {item.get('pcar_95_crore', 0):.2f} Cr (P5-P95: {u.get('p5', 0):.1f}-{u.get('p95', 0):.1f})",
            ])
        if rows:
            col4 = "1-in-20 Bad Case & Range" if plain_language else "95% PCaR & Range"
            col3 = "Expected Loss" if plain_language else "Mean Loss"
            intro = (
                "Probabilistic OEM Exposure Comparison (HS 8542, 14-day scenario; Public Trade Data — Not Verified BOM):"
                if plain_language
                else "Probabilistic OEM Exposure Comparison (HS 8542, 14d, 10,000 MC draws, seed=42; Public Data & Multi-Factor Proxies — Not Verified BOM):"
            )
            doc.add_paragraph(
                intro,
                size=8.2,
                color=PALETTE["slate"],
            )
            doc.add_data_table(
                ["Target OEM", "Alloc Share", "Horizon Exposure", col3, col4],
                rows,
                [95, 62, 95, 88, 155],
            )
    except Exception:
        pass


def _render_officer_pdf_bytes(data: Dict[str, Any]) -> bytes:
    """Render 12-section executive Officer Decision Report in plain operational language."""
    meta = data.get("metadata", {})
    sig = data.get("signal", {})
    risk = data.get("risk", {})
    pcar = data.get("pcar", {})
    dec = data.get("decision", {})
    grd = data.get("grounding", {})
    sec = build_officer_sections(data)
    oem = sec["oem"]
    ev_status = risk.get("event_verification_status", "UNVERIFIED")
    ev_conf = risk.get("evidence_confidence", "LOW")
    headline_str = str(meta.get("headline") or sig.get("headline") or "Not available")

    doc = ReportDocument("OFFICER DECISION REPORT", "OFFICER")
    # 1. Cover Page and Report Metadata
    doc.add_cover_page(
        report_type="OFFICER DECISION REPORT",
        subtitle="Operational Incident Assessment, Supply Chain Dependencies, Exposure Availability & Recommended Actions",
        meta=meta,
        risk_state_banner=sec["state_banner"],
        ev_status=ev_status,
        ev_conf=ev_conf,
    )

    # 2. Executive Summary (NO 60-second briefing wording)
    doc.add_section_heading("2. EXECUTIVE SUMMARY")
    exp_card = (
        f"INR {format_inr_cr(pcar.get('pcar_95_crore'), 2)} Cr"
        if (pcar.get("has_real_pcar") and pcar.get("pcar_95_crore") is not None)
        else "UNAVAILABLE"
    )
    doc.add_kpi_row([
        ("SCENARIO RISK BAND", f"{risk.get('risk_band', 'N/A')} ({_fmt_val(risk.get('risk_score'), 2)})", str(risk.get("risk_band", ""))),
        ("EVENT STATUS", ev_status, ev_status),
        ("EVIDENCE CONFIDENCE", ev_conf, ev_conf),
        ("OEM EXPOSURE", exp_card, "UNAVAILABLE" if exp_card == "UNAVAILABLE" else "MEDIUM"),
    ])
    doc.add_paragraph(f"Status: {sec['badge']} ({sec['state_banner']}).")
    doc.add_paragraph(sec["what_happened"])
    if sig.get("generic_note"):
        doc.add_paragraph(f"[!] Note: {sig['generic_note']}", size=8.2, color=PALETTE["high"])

    # 3. Incident Intelligence and Signal Details
    doc.add_section_heading("3. INCIDENT INTELLIGENCE AND SIGNAL DETAILS")
    doc.add_data_table(
        ["Field", "Observed Detail"],
        [
            ["Headline / Signal", headline_str],
            ["Disruption Type / Severity", f"{sig.get('disruption_type', 'Supply shock')} | {sig.get('severity_level', 'Unknown')} ({_fmt_val(sig.get('severity_pct'), 0, '%')})"],
            ["Affected Region / Component", f"{sig.get('regions_str', 'Not specified')} | {sig.get('component', 'Not specified')}"],
            ["Signal Freshness", f"{meta.get('freshness_classification', 'Unverified Date')} ({meta.get('scenario_date_utc', 'N/A')})"],
        ],
        [155, 340],
    )

    # 4. Event Verification Status
    doc.add_section_heading("4. EVENT VERIFICATION STATUS")
    doc.add_data_table(
        ["Verification Attribute", "Status / Value"],
        [
            ["Event Verification Status", f"{ev_status} ({sec['state_banner']})"],
            ["Human Confirmation Required", str(risk.get("requires_human_confirmation", True))],
            ["Confirmed Incident Summary Inclusion", str(bool(risk.get("confirmed_incident_summary_eligible", False)))],
        ],
        [185, 310],
    )
    doc.add_paragraph(f"Confirmed incident summary inclusion: {bool(risk.get('confirmed_incident_summary_eligible', False))}", size=8.2)

    # 5. Risk Severity and Evidence Confidence
    doc.add_section_heading("5. RISK SEVERITY AND EVIDENCE CONFIDENCE")
    doc.add_paragraph(
        f"Scenario Risk Band: {risk.get('risk_band')} (score {_fmt_val(risk.get('risk_score'), 3)}; prioritizes scenarios, not a probability of occurrence). "
        f"Evidence Confidence: {ev_conf}. {risk.get('evidence_confidence_reason', '')}"
    )

    # 6. Affected Supply Chain Entities
    doc.add_section_heading("6. AFFECTED SUPPLY CHAIN ENTITIES")
    doc.add_paragraph(sec["why_matters"])
    ent_rows = [[e.get("name", ""), e.get("status", "")] for e in (grd.get("entities") or [])[:8]]
    if ent_rows:
        doc.add_data_table(["Extracted Entity", "Supply Chain Graph Verification"], ent_rows, [230, 265])

    # 7. Operational Exposure and Supplier Dependency
    doc.add_section_heading("7. OPERATIONAL EXPOSURE AND SUPPLIER DEPENDENCY")
    doc.add_paragraph(
        f"Supplier Dependency Context: {oem} uses a domain chain-dependency heuristic; verify actual Tier-1 supplier lead times and buffer inventory before committing capital."
    )

    # 8. Financial Exposure and PCaR Availability
    doc.add_section_heading("8. FINANCIAL EXPOSURE AND EXPOSURE AVAILABILITY")
    if pcar.get("has_real_pcar") and pcar.get("pcar_95_crore") is not None:
        doc.add_paragraph(
            f"Scenario / BOM Exposure (1-in-20 bad case): INR {format_inr_cr(pcar.get('pcar_95_crore'), 2)} Cr "
            f"| Expected (average) exposure: INR {format_inr_cr(pcar.get('mean_loss_crore'), 2)} Cr "
            f"| Exposed base spend: INR {format_inr_cr(pcar.get('effective_base_crore'), 2)} Cr "
            f"(Event-Attributable: {'INR ' + format_inr_cr(pcar.get('event_attributable_pcar_95_crore'), 2) + ' Cr' if pcar.get('event_attributable_pcar_eligible') else 'Not Established'}). "
            f"Note: {pcar.get('scenario_label') or 'User-supplied BOM'}."
        )
    else:
        doc.add_panel(
            f"{oem} Procurement Exposure: UNAVAILABLE",
            [
                f"{oem} Procurement Cost at Risk: UNAVAILABLE ({pcar.get('allocation_status', 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE')}).",
                "National HS 8542 imports (INR 1,33,814.34 Cr) = INDIA-WIDE IMPORT EXPOSURE.",
                "Reason: Verified OEM-specific procurement allocation evidence is unavailable (not OEM spend).",
                "Event-Attributable exposure: Not Established.",
            ],
            border_color=PALETTE["medium"],
        )
    _add_probabilistic_oem_table(doc, plain_language=True)

    # 9. Disruption Scenario Assessment
    doc.add_section_heading("9. DISRUPTION SCENARIO ASSESSMENT")
    for line in sec["money_lines"][-2:]:
        doc.add_paragraph(f"- {line}")
    ranked = dec.get("options_ranked") or []
    if ranked:
        mit_rows = []
        for opt in ranked:
            nb = opt.get("net_benefit_crore")
            nb_str = f"INR {format_inr_cr(nb, 2)} Cr" if nb is not None else f"NOT_CALCULABLE ({opt.get('reason', 'RISK_REDUCTION_NOT_MODELLED')})"
            av = opt.get("avoided_loss_crore")
            av_str = f"INR {format_inr_cr(av, 2)} Cr" if av is not None else "NOT_CALCULABLE"
            mit_rows.append([
                str(opt.get("action", "")),
                f"INR {format_inr_cr(opt.get('impl_cost_crore'), 2)} Cr",
                f"{opt.get('lead_time_weeks', 0)} wks",
                av_str,
                nb_str,
            ])
        doc.add_data_table(["Option", "Impl. Cost", "Lead Time", "Avoided Loss", "Net Benefit / Status"], mit_rows, [115, 78, 58, 102, 142])

    # 10. Recommended Operational Actions
    doc.add_section_heading("10. RECOMMENDED OPERATIONAL ACTIONS")
    if ev_status == "REJECTED":
        gated_action = "Close or continue monitoring according to workflow policy (no disruption attributed)."
    elif ev_status == "POTENTIAL":
        gated_action = "Preparedness & Supplier Assessment (contingency planning only; do not replace supplier)."
    elif ev_status == "CONFIRMED":
        gated_action = f"{dec.get('cost_adjusted_action')} (execute only after verifying OEM exposure and supplier dependency)."
    else:
        gated_action = "Monitor & Verify Sources (Human Review Required; no irreversible procurement action)."
    doc.add_bullets([
        f"Recommended Operational Action: {gated_action}",
        f"Band Directive: {dec.get('band_directive', 'Not available')} | Cost-Adjusted Action: {dec.get('cost_adjusted_action', 'Monitor & Verify')}",
        sec["action_lines"][3] if len(sec["action_lines"]) > 3 else "",
    ])
    if dec.get("disagreement_sentence"):
        doc.add_panel("DECISION RECONCILIATION", [str(dec["disagreement_sentence"]), str(dec.get("assumption_note", ""))], border_color=PALETTE["medium"])
    elif dec.get("assumption_note"):
        doc.add_paragraph(str(dec["assumption_note"]), size=7.8, color=PALETTE["muted"])

    # 11. Human Approval and Escalation Requirements
    doc.add_section_heading("11. HUMAN APPROVAL AND ESCALATION REQUIREMENTS")
    doc.add_bullets([
        "Officer Workflow States: [1] Acknowledge Threat -> [2] Assign to Triage Desk -> [3] Approve / Resolve.",
        f"Next Steps: {sec['next_steps']}",
        "Human confirmation is mandatory before supplier replacement, procurement commitment, or spot purchasing.",
    ])

    # 12. Limitations and Required Verification
    doc.add_section_heading("12. LIMITATIONS AND REQUIRED VERIFICATION")
    doc.add_panel(
        "REQUIRED VERIFICATION & BOUNDARIES",
        [
            "This is a what-if estimate, NOT a loss that has happened.",
            "A HIGH risk score alone never triggers automatic supplier replacement.",
            "Verify news corroboration and upload OEM Bill of Materials (BOM) data to unlock OEM-specific financial exposure.",
        ],
        border_color=PALETTE["slate"],
    )
    return doc.build_bytes()


def render_pdf_bytes(data: Dict[str, Any], role: str = "officer") -> bytes:
    """Render structured report data into a strictly two-role ('officer' or 'analyst') A4 PDF 1.4 byte stream."""
    resolved_role = resolve_report_role(role)
    if resolved_role == "officer":
        return _render_officer_pdf_bytes(data)
    return _render_analyst_pdf_bytes(data)


def _render_analyst_pdf_bytes(data: Dict[str, Any]) -> bytes:
    """Render full 14-section technical Analyst Decision Report."""
    meta = data.get("metadata", {})
    sig = data.get("signal", {})
    risk = data.get("risk", {})
    mc = data.get("mc", {})
    pcar = data.get("pcar", {})
    dec = data.get("decision", {})
    sens = data.get("sensitivity", {})
    grd = data.get("grounding", {})
    analyst_sec = build_analyst_sections(data)
    aeu = data.get("automotive_end_use_summary") or {}
    cov = aeu.get("coverage_report") or {}

    ev_status = risk.get("event_verification_status", "UNVERIFIED")
    ev_conf = risk.get("evidence_confidence", "LOW")
    pcar_lbl, pcar_mode = _pcar_display_summary(pcar)
    headline_str = str(meta.get("headline") or sig.get("headline") or "Not available")

    doc = ReportDocument("ANALYST DECISION REPORT", "ANALYST")
    # 1. Cover Page and Report Metadata
    doc.add_cover_page(
        report_type="ANALYST DECISION REPORT",
        subtitle="Signal Extraction, Graph Grounding, Five-Factor Risk, TRADESTAT Trade Intelligence, Automotive End-Use Coverage, PCaR & Monte Carlo",
        meta=meta,
        risk_state_banner=risk.get("state_banner", ""),
        ev_status=ev_status,
        ev_conf=ev_conf,
    )

    # 2. Executive Summary
    doc.add_section_heading("2. EXECUTIVE SUMMARY")
    doc.add_kpi_row([
        ("DETERMINISTIC RISK", f"{_fmt_val(risk.get('risk_score'), 3)} ({risk.get('risk_band', 'N/A')})", str(risk.get("risk_band", ""))),
        ("EVENT VERIFICATION", ev_status, ev_status),
        ("EVIDENCE CONFIDENCE", ev_conf, ev_conf),
        ("MC P95 DROP", _fmt_val(mc.get("p95_drop"), 1, "%"), "MEDIUM"),
    ])
    doc.add_paragraph(
        f"Event: \"{headline_str}\". Target OEM: {meta.get('target_oem')}. "
        f"Active Risk State: {risk.get('state_banner')}. Confirmed incident summary inclusion: {bool(risk.get('confirmed_incident_summary_eligible', False))}. "
        f"OEM PCaR: {pcar_lbl}. Directive: {dec.get('cost_adjusted_action')}."
    )
    if dec.get("disagreement_sentence"):
        doc.add_panel("DECISION RECONCILIATION", [str(dec["disagreement_sentence"])], border_color=PALETTE["medium"])

    # 3. Signal Extraction and Evidence Verification
    doc.add_section_heading("3. SIGNAL EXTRACTION AND EVIDENCE VERIFICATION")
    doc.add_data_table(
        ["Parameter", "Extracted / Resolved Value", "Evidence Basis"],
        [
            ["Headline / Signal", headline_str, "Input disruption signal"],
            ["Event Polarity / Occurrence", f"{sig.get('event_polarity', 'uncertain')} / {sig.get('occurrence_type', 'unknown')}", "Module B claim grounding"],
            ["Disruption Type / Severity", f"{sig.get('disruption_type')} | {sig.get('severity_level')} ({_fmt_val(sig.get('severity_pct'), 0, '%')})", "Rubric model assumption"],
            ["Duration / Extraction Conf.", f"{_fmt_val(sig.get('duration_days'), 0, ' days')} | {_fmt_val(sig.get('confidence'), 2)}", str(sig.get("confidence_reason", ""))],
            ["Event Verification Status", ev_status, f"Human confirmation req: {risk.get('requires_human_confirmation')}"],
            ["Evidence Confidence", ev_conf, str(risk.get("evidence_confidence_reason", ""))],
            ["Data Completeness", str(risk.get("data_completeness", "PARTIAL_MACRO_ONLY")), str(risk.get("assumption_dependency", ""))],
        ],
        [135, 165, 195],
    )
    if sig.get("generic_note"):
        doc.add_paragraph(f"[!] Note: {sig['generic_note']}", size=8.0, color=PALETTE["high"])

    # 4. Supply Chain Exposure and Graph Grounding
    doc.add_section_heading("4. SUPPLY CHAIN EXPOSURE AND GRAPH GROUNDING")
    doc.add_paragraph(
        f"GraphRAG Check: {grd.get('verified_count', 0)} of {grd.get('total_entities', 0)} extracted entities verified "
        f"({grd.get('verification_rate', '0%')}) against the static {grd.get('total_nodes', 30)}-node / "
        f"{grd.get('total_edges', 69)}-edge supply-chain graph (hash {grd.get('graph_hash', '31f67108669b9208')})."
    )
    ent_rows = [[e.get("name", ""), e.get("status", "")] for e in (grd.get("entities") or [])[:10]]
    if ent_rows:
        doc.add_data_table(["Entity", "Grounding Status"], ent_rows, [230, 265])

    # 5. Deterministic Five-Factor Risk Assessment
    doc.add_section_heading("5. DETERMINISTIC FIVE-FACTOR RISK ASSESSMENT")
    doc.add_paragraph("Formula: Risk = 0.35*EB + 0.25*DR + 0.20*DC + 0.10*TC + 0.10*ED (LOW < 0.45, MEDIUM 0.45-0.60, HIGH >= 0.60).")
    factor_rows = []
    chart_items = []
    for f in (risk.get("factors") or []):
        w = f.get("weight", 0.0)
        v = f.get("value")
        c = f.get("contribution")
        factor_rows.append([str(f.get("name", "")), _fmt_val(v, 3), _fmt_val(w, 2), _fmt_val(c, 3), str(f.get("basis", ""))])
        chart_items.append((str(f.get("name", "")), float(c) if isinstance(c, (int, float)) else 0.0, _fmt_val(c, 3)))
    doc.add_data_table(["Factor", "Value", "Weight", "Contrib.", "Evidence Basis"], factor_rows, [120, 50, 50, 55, 220])
    doc.add_bar_chart("Factor Contribution Breakdown (Weighted Sum)", chart_items, max_val=0.40)
    doc.add_paragraph(ROLE_TEXT["analyst"]["factor_warning"], size=8.0, color=PALETTE["medium"])

    # 6. TRADESTAT Import Analysis
    doc.add_section_heading("6. TRADESTAT IMPORT ANALYSIS")
    doc.add_paragraph("OFFICIAL TRADESTAT IMPORT EXPOSURE ANALYSIS (DGCI&S EIDB, FY 2021-22 to FY 2025-26). HS 8112: Gallium/Germanium-specific value not isolated.", size=8.4, color=PALETTE["slate"])
    annual_records = aeu.get("annual_records") or []
    if annual_records:
        ts_rows = []
        for r in annual_records:
            ts_rows.append([
                str(r.get("financial_year", "")),
                str(r.get("hs_code", "")),
                _fmt_val(r.get("india_total_imports_inr_cr"), 2),
                _fmt_val(r.get("china_imports_inr_cr"), 2),
                _fmt_val(r.get("china_import_share_pct"), 2, "%"),
                str(r.get("reason_code", "CHINA_ORIGIN_END_USE_UNAVAILABLE")),
            ])
        doc.add_data_table(
            ["FY", "HS", "India Imports (Cr)", "China Imports (Cr)", "China %", "End-Use Reason Code"],
            ts_rows,
            [52, 36, 90, 90, 52, 175],
        )
        hs8542_chart = [
            (f"HS 8542 FY {r.get('financial_year')}", float(r.get("china_import_share_pct", 0)) / 100.0, f"{r.get('china_import_share_pct')}% China")
            for r in annual_records if str(r.get("hs_code")) == "8542"
        ]
        doc.add_bar_chart("HS 8542 China Share of India Imports (FY 2021-22 to FY 2025-26)", hs8542_chart, max_val=0.50)
    else:
        doc.add_paragraph("TRADESTAT annual summary not attached to this standalone payload; see /api/v1/tradestat/summary.")

    # 7. National Automotive Benchmark and Industry Proxy Analysis
    doc.add_section_heading("7. NATIONAL AUTOMOTIVE BENCHMARK AND INDUSTRY PROXY ANALYSIS")
    doc.add_paragraph("AUTOMOTIVE END-USE EVIDENCE AND IMPORT EXPOSURE (MoSPI SUT, EY-IESA, SIAM):", size=8.4, color=PALETTE["slate"])
    doc.add_paragraph("National imports do not automatically equal domestic consumption.", size=8.2, color=PALETTE["muted"])
    imp_cov = cov.get("import_data_coverage", {})
    nb_cov = cov.get("national_auto_benchmark_coverage", {})
    np_cov = cov.get("national_auto_proxy_coverage", {})
    ch_cov = cov.get("china_origin_auto_end_use_coverage", {})
    ge_cov = cov.get("element_specific_ga_ge_coverage", {})
    doc.add_data_table(
        ["Layer / Metric", "Coverage", "Classification & Limitation"],
        [
            ["Observed Import Totals (HS 8542/8541/8112)", f"{imp_cov.get('covered', 15)}/{imp_cov.get('total', 15)}", "OFFICIAL TRADESTAT EIDB (imports != domestic consumption)"],
            ["National Auto Benchmark (EY-IESA 16%)", f"{nb_cov.get('covered', 5)}/{nb_cov.get('total', 15)}", "BENCHMARK_ONLY (HS 8542 CY 2025; not copied to HS 8541)"],
            ["National Auto Proxy (MoSPI SUT Sl. 114)", f"{np_cov.get('covered', 4)}/{np_cov.get('total', 15)}", "INDUSTRY_PROXY (14.35% FY23 / 7.51% FY24; Transport aggregate)"],
        ],
        [170, 65, 260],
    )

    # 8. China-Origin Automotive End-Use Coverage
    doc.add_section_heading("8. CHINA-ORIGIN AUTOMOTIVE END-USE COVERAGE")
    doc.add_data_table(
        ["Coverage Dimension", "Observed", "Status & Required Evidence"],
        [
            ["China-Origin Automotive End-Use", f"{ch_cov.get('covered', 0)}/{ch_cov.get('total', 15)}", "UNAVAILABLE (CHINA_ORIGIN_END_USE_UNAVAILABLE)"],
            ["HS 8112 Gallium/Germanium Isolation", f"{ge_cov.get('covered', 0)}/{ge_cov.get('total', 5)}", "UNAVAILABLE (requires 8-digit tariff-line data; HS8112_ELEMENT_SPECIFIC_VALUE_UNAVAILABLE)"],
        ],
        [170, 65, 260],
    )

    # 9. PCaR Methodology and Availability
    doc.add_section_heading("9. PCaR METHODOLOGY AND AVAILABILITY")
    doc.add_paragraph(
        f"PCaR Mode: {pcar_mode} | Allocation Status: {pcar.get('allocation_status', 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE')}. "
        f"India HS 8542 (INR 1,33,814.34 Cr) = INDIA-WIDE IMPORT EXPOSURE, not OEM procurement."
    )

    # 10. Monte Carlo Scenario Analysis
    doc.add_section_heading("10. MONTE CARLO SCENARIO ANALYSIS")
    doc.add_data_table(
        ["Simulation Parameter / Output", "Value", "Disclosure"],
        [
            ["Mean / Median Drop", f"{_fmt_val(mc.get('mean_drop'), 1, '%')} / {_fmt_val(mc.get('median_drop'), 1, '%')}", f"Draws: {mc.get('n_samples', 10000)} | Seed: {mc.get('seed', 42)}"],
            ["P95 / P99 Production Drop", f"{_fmt_val(mc.get('p95_drop'), 1, '%')} / {_fmt_val(mc.get('p99_drop'), 1, '%')}", "Conditional scenario percentiles (not absolute worst-case)"],
            ["Backend vs Frontend Basis", "Joint Drop% x Base x U[1.3, 2.8]", "Frontend quick estimate uses marginal P95 Drop x 2.05"],
        ],
        [150, 145, 200],
    )

    # 11. Scenario Results and Financial Interpretation
    doc.add_section_heading("11. SCENARIO RESULTS AND FINANCIAL INTERPRETATION")
    attr_p95_val = pcar.get("event_attributable_pcar_95_crore")
    attr_p95_str = _fmt_val(attr_p95_val, 2) if (pcar.get("event_attributable_pcar_eligible") and attr_p95_val is not None) else "Not Established"
    doc.add_data_table(
        ["PCaR Metric", "Value (INR Cr)", "Methodology / Status"],
        [
            ["Base Spend (effective_base_crore)", _fmt_val(pcar.get("effective_base_crore"), 2), "UNAVAILABLE unless BOM / explicit Scenario"],
            ["Baseline P95 Floor", _fmt_val(pcar.get("baseline_pcar_95_crore"), 2), "LOW-State Baseline Model Floor"],
            ["Mean PCaR Loss", _fmt_val(pcar.get("mean_loss_crore"), 2), "Expected Stressed Loss"],
            ["PCaR P95 Loss (Scenario)", _fmt_val(pcar.get("pcar_95_crore"), 2), "95th percentile outcome"],
            ["Incremental P95 Exposure", _fmt_val(pcar.get("incremental_pcar_95_crore"), 2), "Scenario Minus Baseline Floor"],
            ["Event-Attributable P95 PCaR", attr_p95_str, str(pcar.get("pcar_attribution_status", "not_available"))],
            ["PCaR P99 Loss", _fmt_val(pcar.get("pcar_99_crore"), 2), "99th percentile tail outcome"],
            ["Extra Procurement Cost (Mean)", _fmt_val(pcar.get("extra_procurement_cost_crore"), 2), "Spot Premium Above Baseline"],
        ],
        [170, 95, 230],
    )
    doc.add_paragraph(analyst_sec["worked_formula_line"], size=8.0, color=PALETTE["navy"])
    _add_probabilistic_oem_table(doc)

    # 12. Mitigation Options and Benefit Status
    doc.add_section_heading("12. MITIGATION OPTIONS AND BENEFIT STATUS")
    ranked_options = dec.get("options_ranked") or []
    if ranked_options:
        mit_rows = []
        for opt in ranked_options:
            rr = opt.get("risk_reduction")
            rr_stat = opt.get("risk_reduction_status", "")
            red_pct = "not modelled" if rr is None else ("0% (base)" if rr == 0 else (f"{rr * 100:.0f}% (Scen)" if rr_stat == "SCENARIO_ASSUMPTION" else f"{rr * 100:.0f}%"))
            avoided = _fmt_val(opt.get("avoided_loss_crore"), 2) if opt.get("avoided_loss_crore") is not None else "NOT_CALC"
            net_ben = _fmt_val(opt.get("net_benefit_crore"), 2) if opt.get("net_benefit_crore") is not None else "NOT_CALC"
            mit_rows.append([str(opt.get("action")), _fmt_val(opt.get("impl_cost_crore"), 2), red_pct, f"{opt.get('lead_time_weeks', 0)} wks", avoided, net_ben])
        doc.add_data_table(["Action", "Cost (Cr)", "Risk Red.", "Lead", "Avoided", "Net Benefit"], mit_rows, [130, 65, 80, 50, 80, 90])

    # 13. Decision Sensitivity Analysis
    doc.add_section_heading("13. DECISION SENSITIVITY ANALYSIS")
    doc.add_paragraph(f"Band Boundary Distance: {sens.get('distance_to_threshold')}", size=8.3)
    doc.add_paragraph(f"Cost-Adjusted Flip Boundary: {sens.get('pcar_flip_threshold')}", size=8.3)

    # 14. Methodology Governance, Limitations and Data Provenance
    doc.add_section_heading("14. METHODOLOGY GOVERNANCE, LIMITATIONS AND DATA PROVENANCE")
    doc.add_panel(
        "METHODOLOGY GOVERNANCE & PROVENANCE",
        [
            CONFIDENCE_LIMITS_TEXT,
            "References: UN Comtrade CY 2022 (HS 8542); DGCI&S TRADESTAT EIDB (FY 2021-22 to FY 2025-26); MoSPI SUT (FY 2022-24); EY-IESA Semicon India 2.0; SIAM 2021 Backtest; AlMahri et al. (2026) adaptation.",
            "Glossary: " + " | ".join(ROLE_TEXT["analyst"]["glossary_items"][:4]),
        ],
        border_color=PALETTE["navy"],
    )
    return doc.build_bytes()


# ════════════════════════════════════════════════════════════════
# DISK-SAVING ENTRYPOINT (BACKWARD COMPATIBLE)
# ════════════════════════════════════════════════════════════════

def _sanitize_for_json(obj: Any) -> Any:
    """Recursively strip internal keys ('_*'), raw samples array, and convert numpy types to native Python types."""
    if isinstance(obj, dict):
        clean = {}
        for k, v in obj.items():
            if str(k).startswith("_") or k == "samples":
                continue
            clean[k] = _sanitize_for_json(v)
        return clean
    if isinstance(obj, list):
        return [_sanitize_for_json(x) for x in obj]
    if hasattr(obj, "tolist"):
        return obj.tolist()
    if hasattr(obj, "item"):
        return obj.item()
    return obj


def cleanup_old_reports(
    reports_dir: Optional[Path] = None,
    max_age_days: Optional[int] = None,
    max_count: Optional[int] = None,
) -> int:
    """
    Enforces executive PDF report retention policy:
      - Purges reports older than max_age_days (default: 7 days or COUNTERVERSE_REPORT_MAX_AGE_DAYS)
      - Caps total stored reports to max_count (default: 50 or COUNTERVERSE_REPORT_MAX_COUNT)
    Returns count of purged files.
    """
    if reports_dir is None:
        reports_dir = Path(__file__).resolve().parents[1] / "static" / "reports"

    if not reports_dir.exists():
        return 0

    if max_age_days is None:
        max_age_days = int(os.getenv("COUNTERVERSE_REPORT_MAX_AGE_DAYS", "7"))
    if max_count is None:
        max_count = int(os.getenv("COUNTERVERSE_REPORT_MAX_COUNT", "50"))

    pdf_files = [f for f in reports_dir.glob("*.pdf") if f.is_file()]
    if not pdf_files:
        return 0

    deleted = 0
    now = time.time()
    max_age_seconds = max_age_days * 86400

    # Sort files by modification time (newest first)
    pdf_files.sort(key=lambda f: f.stat().st_mtime, reverse=True)

    # 1. Enforce max_count limit
    if len(pdf_files) > max_count:
        excess_files = pdf_files[max_count:]
        for f in excess_files:
            try:
                f.unlink(missing_ok=True)
                deleted += 1
            except Exception:
                pass
        pdf_files = pdf_files[:max_count]

    # 2. Enforce max_age limit
    for f in pdf_files:
        try:
            age = now - f.stat().st_mtime
            if age > max_age_seconds:
                f.unlink(missing_ok=True)
                deleted += 1
        except Exception:
            pass

    return deleted


def generate_report(signal_or_result: Dict[str, Any], role: str = "officer") -> Dict[str, Any]:
    """Generate and save the role-specific executive decision support report PDF.

    Extends existing functionality without parallel modules.
    Accepts full pipeline result or minimal disruption signal.
    """
    resolved_role = resolve_report_role(role)
    report_data = build_report_data(signal_or_result)

    # Save formatted PDF report
    reports_dir = Path(__file__).resolve().parents[1] / "static" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    timestamp = _utc_now().strftime("%Y%m%d_%H%M%S")
    oem_raw = str(report_data.get("metadata", {}).get("target_oem") or "oem").lower()
    oem_slug = "".join(ch if ch.isalnum() else "_" for ch in oem_raw).strip("_") or "oem"
    filename = f"decision_support_report_{oem_slug}_{resolved_role}_{timestamp}.pdf"
    file_path = reports_dir / filename

    pdf_bytes = render_pdf_bytes(report_data, role=resolved_role)

    with open(file_path, "wb") as f:
        f.write(pdf_bytes)

    # Enforce retention policy
    try:
        cleanup_old_reports(reports_dir)
    except Exception:
        pass

    report_url = f"/static/reports/{filename}"

    return {
        "explanation": report_data["explanation"],
        "estimated_impact": report_data["estimated_impact"],
        "recommended_action": report_data["recommended_action"],
        "risk_score": float(report_data["risk_score"]) if isinstance(report_data["risk_score"], (int, float)) else 0.0,
        "risk_breakdown": _sanitize_for_json(report_data["risk_breakdown"]),
        "mc_stats": _sanitize_for_json(report_data["mc_stats"]),
        "pcar": _sanitize_for_json(report_data["pcar_rec"]),  # Kept for backward compatibility
        "pcar_metrics": _sanitize_for_json(report_data["pcar"]),  # Actual financial PCaR metrics
        "recommendation": _sanitize_for_json(report_data["pcar_rec"]),  # Cost-adjusted directive
        "report_url": report_url,
        "report_role": resolved_role,
        "metric_version": METRIC_VERSION,
        "assumptions": dict(PCAR_ASSUMPTIONS),
        "data": _sanitize_for_json(report_data),
    }
