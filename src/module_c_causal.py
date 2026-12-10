"""
Module C: Deterministic Risk Manager & Causal Probability Engine
Adapted from AlMahri et al. (2026), Section 3.2.5 (Risk Manager Agent) & Section 3.2.6 (CSCO Agent).

================================================================================
AI SAFETY SEPARATION PRINCIPLE (AlMahri et al. 2026, Section 1 & 3.2.5):
--------------------------------------------------------------------------------
"Critical computations, including risk score calculations, graph traversals, and
supplier matching, are delegated to deterministic functions. LLMs are used
primarily for reasoning, interpretation, and tool selection rather than direct
computation."

This module implements the deterministic mathematical risk scoring formula from
Section 3.2.5:
  risk_score = 0.35*(exposure_breadth) +
               0.25*(dependency_ratio) +
               0.20*(downstream_criticality) +
               0.10*(tier1_centrality) +
               0.10*(exposure_depth_normalized)

Thresholds (Section 3.2.5 & 3.2.6):
  • HIGH risk   (risk_score >= 0.60): Replace supplier / Qualify dual-source
  • MEDIUM risk (0.45 <= risk_score < 0.60): Increase monitoring & buffer inventory
  • LOW risk    (risk_score < 0.45): Maintain standard operations
================================================================================
"""

import time
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)

# Centralized Risk Score Threshold Constants (Section 3.2.5 & 3.2.6)
# Used as single source of truth across module_c, module_i_report, and api/main
RISK_THRESHOLD_HIGH: float = 0.60
RISK_THRESHOLD_MEDIUM: float = 0.45


def classify_risk_band(risk_score: float) -> str:
    """Classifies risk_score into ordinal risk band: HIGH, MEDIUM, or LOW."""
    if risk_score >= RISK_THRESHOLD_HIGH:
        return "HIGH"
    elif risk_score >= RISK_THRESHOLD_MEDIUM:
        return "MEDIUM"
    return "LOW"


NODE_TO_GRAPH_ID = {
    "Raw Material Supplier": "gallium_supplier",
    "Port/Logistics": "busan_port",
    "Tier-1 Supplier": "tier1_supplier_a",
    "Tier-2 Supplier": "tier2_component_mfg",
    "Semiconductor Fab": "tsmc_fab",
    "Assembly Hub": "assembly_hub_india",
}

DEFAULT_FALLBACK_GRAPH_ID = "tier1_supplier_a"


def map_node_to_graph_id(node_name: Any) -> str:
    """
    Maps an SLM-extracted affected_node string to the canonical graph node identifier.
    Guarantees an explicit fallback to 'tier1_supplier_a' for any unmapped, empty,
    or None input string so that a KeyError never propagates.
    """
    if not node_name or not isinstance(node_name, str):
        return DEFAULT_FALLBACK_GRAPH_ID
    return NODE_TO_GRAPH_ID.get(node_name.strip(), DEFAULT_FALLBACK_GRAPH_ID)


def compute_dependency_ratio(
    direct_import_share: float,
    upstream_concentration_penalty: float = 0.0,
    transit_corridor_share: float = 0.0,
    unhedged_exposure_weight: float = 0.75,
    label: str = ""
) -> Dict[str, Any]:
    """
    Computes deterministic Dependency Ratio (DR) from empirical UN Comtrade data
    and upstream supply concentration factors (Priority 2.2 / Fix 2, Option a).

    Mathematical Formulation:
    -------------------------
    DR = (S_direct + S_transit) + C_upstream * (1.0 - (S_direct + S_transit)) * W_unhedged

    Where:
      • S_direct = Direct bilateral import share (UN Comtrade reporter 699, HS 8542/8112)
      • S_transit = Re-export / maritime conduit share (e.g. Hong Kong transit for mainland Chinese ICs)
      • C_upstream = Upstream market power / monopoly concentration (e.g. >90% global refining monopoly)
      • W_unhedged = 0.75 represents an assumed penalty weight for unsubstitutable upstream bottlenecks,
                     applied uniformly across all components; this is a disclosed modeling assumption.

    Returns:
      Dict with calculated DR (float clamped to [0, 1]) and audit metadata.
    """
    effective_direct = direct_import_share + transit_corridor_share
    residual_exposure = max(0.0, 1.0 - effective_direct)
    monopoly_markup = upstream_concentration_penalty * residual_exposure * unhedged_exposure_weight
    raw_dr = effective_direct + monopoly_markup
    dr = min(1.0, max(0.0, round(raw_dr, 3)))

    return {
        "dependency_ratio": dr,
        "direct_import_share": direct_import_share,
        "transit_corridor_share": transit_corridor_share,
        "upstream_concentration_penalty": upstream_concentration_penalty,
        "unhedged_exposure_weight": unhedged_exposure_weight,
        "formula": "DR = (S_direct + S_transit) + C_upstream * (1 - (S_direct + S_transit)) * 0.75",
        "description": label
    }


def classify_risk_state(signal: Dict[str, Any]) -> Dict[str, Any]:
    """
    Classify the semantic risk state across three mutually exclusive categories:
      - confirmed_observed_disruption: adverse + observed + grounded + eligible
      - potential_scenario: adverse + potential/forecast (or unconfirmed); human confirmation required
      - suppressed_signal: mitigating, neutral, contradictory numeric, or outside scope
    """
    is_disruption = bool(signal.get("is_disruption", True))
    has_grounding_meta = ("claim_grounding" in signal) or ("event_polarity" in signal) or ("occurrence_type" in signal)
    cg = signal.get("claim_grounding") or {}
    event_polarity = signal.get("event_polarity") or cg.get("event_polarity", "uncertain")
    occurrence_type = signal.get("occurrence_type") or cg.get("occurrence_type", "unknown")
    scope_relevance = signal.get("counterverse_scope_relevance") or cg.get("counterverse_scope_relevance", "Unknown")
    outside_scope = bool(signal.get("outside_counterverse_scope") or scope_relevance == "Outside scope")
    requires_human_confirmation = bool(signal.get("requires_human_confirmation", False))
    propagation_status = signal.get("propagation_status", "")

    if (
        not is_disruption
        or outside_scope
        or propagation_status in ("suppressed_non_disruptive", "suppressed_outside_scope", "suppressed_contradictory_numeric")
        or event_polarity in ("mitigating", "neutral")
    ):
        return {
            "risk_state": "suppressed_signal",
            "risk_state_label": "Suppressed Signal (Non-Disruptive / Out-of-Scope / Unverified)",
            "confirmed_alert_eligible": False,
            "confirmed_disruption_count_eligible": False,
            "requires_human_confirmation": requires_human_confirmation,
        }

    if not has_grounding_meta:
        return {
            "risk_state": "confirmed_observed_disruption",
            "risk_state_label": "Confirmed Observed Disruption",
            "confirmed_alert_eligible": True,
            "confirmed_disruption_count_eligible": True,
            "requires_human_confirmation": False,
        }

    if (
        event_polarity == "adverse"
        and occurrence_type == "observed"
        and not requires_human_confirmation
        and propagation_status != "potential_what_if_unconfirmed"
    ):
        return {
            "risk_state": "confirmed_observed_disruption",
            "risk_state_label": "Confirmed Observed Disruption",
            "confirmed_alert_eligible": True,
            "confirmed_disruption_count_eligible": True,
            "requires_human_confirmation": False,
        }

    return {
        "risk_state": "potential_scenario",
        "risk_state_label": "Potential / Unconfirmed Scenario (Human Confirmation Required)",
        "confirmed_alert_eligible": False,
        "confirmed_disruption_count_eligible": False,
        "requires_human_confirmation": True,
    }


def calculate_deterministic_risk_score(signal: Dict[str, Any]) -> Dict[str, Any]:
    """
    Computes deterministic multi-factor risk score according to AlMahri et al. (2026),
    Section 3.2.5.
    
    Fix 1: Routes raw SLM text through the knowledge graph grounding layer (resolve_entity)
    BEFORE risk scoring. Evaluates canonical graph entities instead of fragile literal substrings.
    Applies a documented conservative MEDIUM fallback for unverified components.
    """
    # ── Non-Disruption / Control Scenario Protection (Generalized Semantic Guard) ──
    is_disruption = signal.get("is_disruption", True)
    cg = signal.get("claim_grounding") or {}
    event_polarity = signal.get("event_polarity") or cg.get("event_polarity", "uncertain")
    occurrence_type = signal.get("occurrence_type") or cg.get("occurrence_type", "unknown")
    scope_relevance = signal.get("counterverse_scope_relevance") or cg.get("counterverse_scope_relevance", "Unknown")
    outside_scope = bool(signal.get("outside_counterverse_scope") or scope_relevance == "Outside scope")
    requires_human_confirmation = bool(signal.get("requires_human_confirmation", False))
    propagation_status = signal.get(
        "propagation_status",
        "confirmed_observed_disruption" if is_disruption else "suppressed_non_disruptive",
    )
    summary_text = str(signal.get("summary", "")).lower()
    headline_text = str(signal.get("headline", "")).lower()
    full_ctx = f"{summary_text} {headline_text}"

    # Auto-extracted disruption parameters from SLM (Module B)
    affected_node = signal.get("affected_node", "Tier-1 Supplier")
    graph_node_id = map_node_to_graph_id(affected_node)
    event_type = signal.get("event_type", signal.get("disruption_type", "Generic Disruption"))
    duration_days = int(signal.get("duration_days", 45))
    severity_pct_raw = signal.get("severity_pct")
    if severity_pct_raw is not None:
        try:
            severity_pct = float(severity_pct_raw)
        except (ValueError, TypeError):
            severity_pct = 55.0
    else:
        severity_pct = None

    def _is_non_disruptive_event(text: str) -> bool:
        # 1. Direct explicit negations of disruption, stoppage, or supply concerns
        negations = [
            "no supply chain concerns", "no supply chain impact", "no supply concerns",
            "without work stoppage", "zero work stoppage", "no work stoppage",
            "without stoppage", "no disruption", "zero disruption",
            "no policy changes", "no policy change", "zero vessel waiting",
            "zero waiting", "no delay", "no delays", "smoothly completed",
            "completed smoothly", "ahead of production restart", "ahead of schedule"
        ]
        if any(neg in text for neg in negations):
            return True

        # 2. Routine corporate, operational, commercial milestones, or bilateral renewals
        routine_indicators = [
            "routine quarterly earnings", "quarterly earnings call", "earnings call",
            "routine maintenance", "scheduled annual maintenance", "scheduled maintenance",
            "annual maintenance shutdown", "planned maintenance", "opens new headquarters",
            "customer experience center", "celebrates milestone", "sales milestone",
            "rollout of 100,000th", "annual wage agreement", "collective bargaining agreement",
            "bilateral cooperation agreement", "renews standard bilateral",
            "cooperation agreement with no", "standard bilateral cooperation"
        ]
        
        # Acute disruption triggers that override routine phrasing
        acute_triggers = [
            "export control", "export ban", "restricts export", "embargo",
            "earthquake", "tsunami", "flood", "typhoon", "hurricane",
            "walkout strike", "dockworkers strike", "indefinite strike",
            "acute shortage", "severe shortage", "bottleneck", "port closure",
            "indefinite maritime reroute", "emergency shutdown", "submerge",
            "damages coastal", "curbs create", "sparking acute"
        ]
        
        has_routine = any(r in text for r in routine_indicators)
        has_acute = any(a in text for a in acute_triggers)
        return has_routine and not has_acute

    # If SLM flagged false disruption, outside CounterVerse scope, or verified benign context:
    if not is_disruption or outside_scope or _is_non_disruptive_event(full_ctx):
        return {
            "risk_score": 0.000,
            "risk_level": "LOW",
            "recommended_action": "Maintain Standard Operations & Routine Monitoring",
            "breakdown": {
                "exposure_breadth": {"value": 0.0, "weight": 0.35, "contribution": 0.0, "desc": "Benign operational event / standard operations"},
                "dependency_ratio": {"value": 0.0, "weight": 0.25, "contribution": 0.0, "desc": "Zero supply disruption"},
                "downstream_criticality": {"value": 0.0, "weight": 0.20, "contribution": 0.0, "desc": "Nominal vehicle assembly flow"},
                "tier1_centrality": {"value": 0.0, "weight": 0.10, "contribution": 0.0, "desc": "Nominal operations"},
                "exposure_depth": {"value": 0.0, "weight": 0.10, "contribution": 0.0, "desc": "Zero tier shock"}
            },
            "canonical_component": "None (Control / Routine)",
            "canonical_region": "None",
            "unverified_fallback_applied": False,
            "classification_flag": "Non-disruptive / outside-scope operational event confirmed",
            "affected_node": affected_node,
            "graph_node_id": graph_node_id,
            "event_type": event_type,
            "severity_pct": severity_pct if severity_pct is not None else 0.0,
            "duration_days": duration_days,
            "event_polarity": event_polarity,
            "occurrence_type": occurrence_type,
            "counterverse_scope_relevance": scope_relevance,
            "outside_counterverse_scope": outside_scope,
            "requires_human_confirmation": requires_human_confirmation,
            "propagation_status": propagation_status if not outside_scope else "suppressed_outside_scope",
            "risk_state": "suppressed_signal",
            "risk_state_label": "Suppressed Signal (Non-Disruptive / Out-of-Scope / Unverified)",
            "confirmed_alert_eligible": False,
            "confirmed_disruption_count_eligible": False,
        }

    severity = int(signal.get("severity", 2))
    raw_comp = str(signal.get("component", "")).strip()
    raw_reg = str(signal.get("region", "Global")).strip()

    # ── Grounding Graph Canonical Entity Resolution (Fix 1) ──
    from src.grounding_graph import resolve_entity, ground_entities
    grounding = signal.get("grounding")
    if not grounding:
        grounding = ground_entities(signal)

    grounding_results = grounding.get("grounding_results", [])
    verified_components = [
        g["canonical_name"] for g in grounding_results 
        if g.get("status") == "Graph-Verified" and g.get("entity_type") == "component"
    ]
    canonical_component = verified_components[0] if verified_components else resolve_entity(raw_comp)

    # Fallback to headline/summary context if SLM left component empty
    if not canonical_component:
        text_context = f"{summary_text} {headline_text} {str(signal.get('disruption_type', '')).lower()}".lower()
        if "wafer" in text_context or "lithography" in text_context:
            canonical_component = "Semiconductor Wafer"
        elif "gallium" in text_context or "germanium" in text_context:
            canonical_component = "Gallium"
        elif "semiconductor" in text_context or "chip" in text_context or "fab" in text_context:
            canonical_component = "Integrated Circuits"
        elif any(k in text_context for k in ["container", "cargo", "port", "dock", "freight", "shipping", "breakwater"]):
            canonical_component = "Integrated Circuits"  # Electronics maritime transit

    verified_regions = [
        g["canonical_name"] for g in grounding_results 
        if g.get("status") == "Graph-Verified" and g.get("entity_type") == "country"
    ]
    canonical_region = verified_regions[0] if verified_regions else (resolve_entity(raw_reg) or raw_reg or "Global")

    # ── Canonical Risk Parameter Allocation (Fix 1 & Fix 2) ──
    unverified_fallback = False
    classification_warning = None

    if canonical_component in ["Gallium", "Germanium"]:
        # Tier-4 Critical raw material refining bottleneck
        exposure_breadth = 0.90
        dr_calc = compute_dependency_ratio(
            direct_import_share=0.362,
            upstream_concentration_penalty=0.900,
            unhedged_exposure_weight=0.75,
            label="UN Comtrade HS 8112: China direct 36.2% share + 90% refining monopoly penalty (W=0.75) = 0.793"
        )
        downstream_criticality = 0.95
        tier1_centrality = 0.75
        exposure_depth = 1.00

    elif canonical_component in ["Integrated Circuits", "Semiconductor Wafer", "Microcontroller", "ECU"]:
        # Tier-2/3 Fabricated semiconductor components
        exposure_breadth = 0.85
        reg_low = canonical_region.lower()
        if "china" in reg_low or "shanghai" in reg_low:
            dr_calc = compute_dependency_ratio(
                direct_import_share=0.314,
                transit_corridor_share=0.246,
                upstream_concentration_penalty=0.0,
                unhedged_exposure_weight=0.75,
                label="UN Comtrade HS 8542: China direct 31.4% + HK trade conduit 24.6% = 0.560"
            )
        elif "taiwan" in reg_low or "kaohsiung" in reg_low or "hsinchu" in reg_low:
            dr_calc = compute_dependency_ratio(
                direct_import_share=0.063,
                upstream_concentration_penalty=0.700,
                unhedged_exposure_weight=0.75,
                label="UN Comtrade HS 8542: Taiwan direct 6.3% + TSMC auto MCU concentration (0.70, W=0.75) = 0.555"
            )
        elif "korea" in reg_low or "busan" in reg_low:
            dr_calc = compute_dependency_ratio(
                direct_import_share=0.140,
                upstream_concentration_penalty=0.450,
                unhedged_exposure_weight=0.75,
                label="UN Comtrade HS 8542: South Korea 14.0% direct import + memory concentration (W=0.75) = 0.430"
            )
        elif "japan" in reg_low or "kyushu" in reg_low:
            dr_calc = compute_dependency_ratio(
                direct_import_share=0.080,
                upstream_concentration_penalty=0.600,
                unhedged_exposure_weight=0.75,
                label="UN Comtrade HS 8542: Japan MCU wafer processing concentration (W=0.75) = 0.494"
            )
        else:
            dr_calc = compute_dependency_ratio(
                direct_import_share=0.762,
                upstream_concentration_penalty=0.0,
                unhedged_exposure_weight=0.75,
                label="UN Comtrade HS 8542: Combined East Asia 76.2% import share = 0.762"
            )
        downstream_criticality = 0.95
        tier1_centrality = 0.80
        exposure_depth = 0.75

    elif canonical_component == "Automotive Sensor":
        exposure_breadth = 0.55
        dr_calc = compute_dependency_ratio(
            direct_import_share=0.500,
            upstream_concentration_penalty=0.0,
            unhedged_exposure_weight=0.75,
            label="Tier-1 automotive sub-assembly baseline = 0.500"
        )
        downstream_criticality = 0.65
        tier1_centrality = 0.65
        exposure_depth = 0.25

    else:
        # Documented conservative MEDIUM fallback for unverified components (Fix 1)
        unverified_fallback = True
        classification_warning = "Component could not be confidently classified in knowledge graph — conservative MEDIUM estimate applied"
        exposure_breadth = 0.60
        dr_calc = compute_dependency_ratio(
            direct_import_share=0.500,
            upstream_concentration_penalty=0.0,
            unhedged_exposure_weight=0.75,
            label="Conservative unverified component baseline = 0.500"
        )
        downstream_criticality = 0.60
        tier1_centrality = 0.55
        exposure_depth = 0.50

    dependency_ratio = dr_calc["dependency_ratio"]
    dr_source = dr_calc["description"]

    # ── Severity Modulation (±15% fine-tuning based on event magnitude) ──
    sev_mod = 1.0 + (severity - 2) * 0.12

    eb = min(max(round(exposure_breadth * sev_mod, 3), 0.0), 1.0)
    dr = min(max(round(dependency_ratio * sev_mod, 3), 0.0), 1.0)
    dc = min(max(round(downstream_criticality * sev_mod, 3), 0.0), 1.0)
    tc = min(max(round(tier1_centrality * (1.0 + (severity - 2) * 0.05), 3), 0.0), 1.0)
    ed = min(max(round(exposure_depth, 3), 0.0), 1.0)

    # ── Weighted Formula (AlMahri et al. 2026, Section 3.2.5) ──
    contrib_eb = round(0.35 * eb, 4)
    contrib_dr = round(0.25 * dr, 4)
    contrib_dc = round(0.20 * dc, 4)
    contrib_tc = round(0.10 * tc, 4)
    contrib_ed = round(0.10 * ed, 4)

    raw_risk_score = contrib_eb + contrib_dr + contrib_dc + contrib_tc + contrib_ed
    risk_score = round(min(max(raw_risk_score, 0.0), 1.0), 3)

    # Threshold classification (Section 3.2.5 & 3.2.6)
    if risk_score >= RISK_THRESHOLD_HIGH:
        risk_level = "HIGH"
        recommended_action = "Replace Supplier / Qualify Dual-Sourcing Immediately (CSCO Directive)"
    elif risk_score >= RISK_THRESHOLD_MEDIUM:
        risk_level = "MEDIUM"
        recommended_action = "Increase Safety Stock & Active Weekly Monitoring"
    else:
        risk_level = "LOW"
        recommended_action = "Maintain Standard Operations & Routine Watch"

    risk_state_info = classify_risk_state(signal)

    return {
        "risk_score": risk_score,
        "risk_level": risk_level,
        "recommended_action": recommended_action,
        "canonical_component": canonical_component,
        "canonical_region": canonical_region,
        "unverified_fallback_applied": unverified_fallback,
        "classification_warning": classification_warning,
        "affected_node": affected_node,
        "graph_node_id": graph_node_id,
        "event_type": event_type,
        "severity_pct": severity_pct if severity_pct is not None else (35.0 if severity == 1 else 55.0 if severity == 2 else 75.0 if severity == 3 else 90.0),
        "duration_days": duration_days,
        "event_polarity": event_polarity,
        "occurrence_type": occurrence_type,
        "counterverse_scope_relevance": scope_relevance,
        "outside_counterverse_scope": outside_scope,
        "propagation_status": propagation_status,
        **risk_state_info,
        "formula": "0.35*(Exposure Breadth) + 0.25*(Dependency Ratio) + 0.20*(Downstream Criticality) + 0.10*(Tier-1 Centrality) + 0.10*(Exposure Depth)",
        "breakdown": {
            "exposure_breadth": {"value": eb, "weight": 0.35, "contribution": contrib_eb, "desc": "Tier-2/3 component categories affected in locked chain"},
            "dependency_ratio": {"value": dr, "weight": 0.25, "contribution": contrib_dr, "desc": f"Derived from real Comtrade import shares: {dr_source}"},
            "downstream_criticality": {"value": dc, "weight": 0.20, "contribution": contrib_dc, "desc": "Essentiality of microcontrollers/chips to vehicle ECU assembly continuity"},
            "tier1_centrality": {"value": tc, "weight": 0.10, "contribution": contrib_tc, "desc": "Degree connectivity of exposed Tier-1 electronic nodes"},
            "exposure_depth": {"value": ed, "weight": 0.10, "contribution": contrib_ed, "desc": "Tier depth of disruption origin in supply chain (Tier-4=1.0, Tier-1=0.25)"}
        }
    }


def simulate_causal_impact(signal: dict) -> dict:
    """
    Translates the deterministic risk score into posterior marginal probabilities
    for the OEM Production Drop node.

    This replaces ad-hoc severity rules with the AlMahri et al. (2026) multi-factor
    risk score grounding.

    Args:
        signal: The parsed disruption signal from Module B.

    Returns:
        A dictionary containing:
        - "High (>15%)", "Medium (5-15%)", "Low (<5%)", "None": float probabilities
        - "_risk_meta": full deterministic score and breakdown for dashboard inspection
    """
    logger.info(f"Simulating causal impact via deterministic formula for signal: {signal}")

    # Compute deterministic risk score
    risk_meta = calculate_deterministic_risk_score(signal)
    # Explicit fallback to tier1_supplier_a for any unmapped or missing node string
    graph_node_id = map_node_to_graph_id(signal.get("affected_node", risk_meta.get("affected_node")))
    risk_meta["graph_node_id"] = graph_node_id
    r = risk_meta["risk_score"]

    # Ground Bayesian posterior marginals directly in the deterministic risk score
    if r >= RISK_THRESHOLD_HIGH:
        # High Risk: Dominant probability in High (>15%) drop
        p_high = round(0.50 + 0.35 * ((r - RISK_THRESHOLD_HIGH) / (1.0 - RISK_THRESHOLD_HIGH)), 2)
        p_med = round(0.28 - 0.10 * ((r - RISK_THRESHOLD_HIGH) / (1.0 - RISK_THRESHOLD_HIGH)), 2)
        p_low = round(0.14 - 0.08 * ((r - RISK_THRESHOLD_HIGH) / (1.0 - RISK_THRESHOLD_HIGH)), 2)
        p_none = max(round(1.0 - (p_high + p_med + p_low), 2), 0.02)
    elif r >= RISK_THRESHOLD_MEDIUM:
        # Medium Risk: Peak probability in Medium (5-15%) drop
        norm = (r - RISK_THRESHOLD_MEDIUM) / (RISK_THRESHOLD_HIGH - RISK_THRESHOLD_MEDIUM)
        p_high = round(0.15 + 0.20 * norm, 2)
        p_med = round(0.48 + 0.05 * norm, 2)
        p_low = round(0.25 - 0.12 * norm, 2)
        p_none = max(round(1.0 - (p_high + p_med + p_low), 2), 0.04)
    else:
        # Low Risk: Peak in Low (<5%) and None
        norm = r / RISK_THRESHOLD_MEDIUM
        p_high = round(0.02 + 0.06 * norm, 2)
        p_med = round(0.12 + 0.16 * norm, 2)
        p_low = round(0.48 + 0.04 * norm, 2)
        p_none = max(round(1.0 - (p_high + p_med + p_low), 2), 0.20)

    # Normalize to ensure sum is strictly 1.00
    total = p_high + p_med + p_low + p_none
    probs = {
        "High (>15%)": round(p_high / total, 3),
        "Medium (5-15%)": round(p_med / total, 3),
        "Low (<5%)": round(p_low / total, 3),
        "None": round(p_none / total, 3),
        "_risk_meta": risk_meta,
        "affected_node": risk_meta.get("affected_node", "Tier-1 Supplier"),
        "graph_node_id": graph_node_id,
        "event_type": risk_meta.get("event_type", "Generic Disruption"),
        "severity_pct": risk_meta.get("severity_pct", 55.0),
        "duration_days": risk_meta.get("duration_days", 45),
    }

    logger.info(f"Deterministic risk score = {r} ({risk_meta['risk_level']}), Probs = {probs}")
    return probs


def compute_cost_adjusted_recommendation(
    risk_score: float,
    pcar_mean_crore: Optional[float] = None,
    mitigation_options: list = None,
    event_verification_status: str = "UNVERIFIED",
    has_verified_exposure: bool = False,
    supplier_dependency_ratio: Optional[float] = None,
    use_scenario_assumptions: bool = False,
) -> dict:
    """
    Computes cost-benefit adjusted recommendation and evidence-gated operational directive.

    Rules:
      - If pcar_mean_crore is None (UNAVAILABLE), avoided_loss_crore = None,
        net_benefit_crore = None, benefit_status = "NOT_CALCULABLE", reason = "PCAR_UNAVAILABLE".
      - If risk_reduction is None / unverified and use_scenario_assumptions is False,
        avoided_loss_crore = None, net_benefit_crore = None,
        benefit_status = "NOT_CALCULABLE", reason = "RISK_REDUCTION_NOT_MODELLED".
      - When use_scenario_assumptions is True (and pcar_mean_crore is not None),
        40% / 70% reductions are calculated and explicitly tagged as
        "SCENARIO_ASSUMPTION" (illustrative what-if only, never verified benefit).
      - Event verification & recommendation gating:
        * UNVERIFIED / REJECTED -> Monitor & Verify Sources (Human Review Required)
        * POTENTIAL -> Preparedness & Supplier Assessment (no irreversible replacement)
        * CONFIRMED -> Operational action only if verified exposure & dependency justify it;
          never auto-recommend supplier replacement solely from HIGH deterministic score.
    """
    default_options = [
        {
            "action": "Monitor & Maintain",
            "impl_cost_crore": 0.0,
            "risk_reduction": 0.0,
            "risk_reduction_status": "BASELINE_NO_ACTION",
            "assumption_source": "Baseline control (no intervention)",
            "time_horizon_weeks": 0,
            "lead_time_weeks": 0,
            "confidence": "HIGH",
        },
        {
            "action": "Buffer Inventory",
            "impl_cost_crore": 15.0,
            "risk_reduction": 0.40 if use_scenario_assumptions else None,
            "risk_reduction_status": "SCENARIO_ASSUMPTION" if use_scenario_assumptions else "RISK_REDUCTION_NOT_MODELLED",
            "assumption_source": "Illustrative academic scenario assumption (not empirically calibrated)" if use_scenario_assumptions else "Not modelled — empirical mitigation data unavailable",
            "time_horizon_weeks": 12,
            "lead_time_weeks": 4,
            "confidence": "LOW_ASSUMPTION" if use_scenario_assumptions else "UNAVAILABLE",
        },
        {
            "action": "Qualify Dual Source",
            "impl_cost_crore": 45.0,
            "risk_reduction": 0.70 if use_scenario_assumptions else None,
            "risk_reduction_status": "SCENARIO_ASSUMPTION" if use_scenario_assumptions else "RISK_REDUCTION_NOT_MODELLED",
            "assumption_source": "Illustrative academic scenario assumption (not empirically calibrated)" if use_scenario_assumptions else "Not modelled — empirical mitigation data unavailable",
            "time_horizon_weeks": 26,
            "lead_time_weeks": 12,
            "confidence": "LOW_ASSUMPTION" if use_scenario_assumptions else "UNAVAILABLE",
        },
    ]
    opts_input = mitigation_options if mitigation_options is not None else default_options

    analysis = []
    calculable_rows = []
    for params in opts_input:
        action = params["action"]
        impl_cost = float(params["impl_cost_crore"])
        rr = params.get("risk_reduction")
        rr_status = params.get(
            "risk_reduction_status",
            "VERIFIED" if rr is not None and not use_scenario_assumptions else ("SCENARIO_ASSUMPTION" if rr is not None else "RISK_REDUCTION_NOT_MODELLED"),
        )
        if action == "Monitor & Maintain" and rr == 0.0:
            avoided_loss = 0.0 if pcar_mean_crore is not None else None
            net_benefit = 0.0 if pcar_mean_crore is not None else None
            benefit_status = "CALCULABLE_BASELINE" if pcar_mean_crore is not None else "NOT_CALCULABLE"
            reason = None if pcar_mean_crore is not None else "PCAR_UNAVAILABLE"
        elif pcar_mean_crore is None:
            avoided_loss = None
            net_benefit = None
            benefit_status = "NOT_CALCULABLE"
            reason = "PCAR_UNAVAILABLE"
        elif rr is None:
            avoided_loss = None
            net_benefit = None
            benefit_status = "NOT_CALCULABLE"
            reason = "RISK_REDUCTION_NOT_MODELLED"
        else:
            avoided_loss = round(float(pcar_mean_crore) * float(rr), 2)
            net_benefit = round(avoided_loss - impl_cost, 2)
            benefit_status = "SCENARIO_ILLUSTRATIVE" if rr_status == "SCENARIO_ASSUMPTION" else "CALCULABLE"
            reason = None

        row = {
            "action": action,
            "impl_cost_crore": impl_cost,
            "risk_reduction": rr,
            "risk_reduction_status": rr_status,
            "avoided_loss_crore": avoided_loss,
            "net_benefit_crore": net_benefit,
            "benefit_status": benefit_status,
            "reason": reason,
            "time_horizon_weeks": params.get("time_horizon_weeks", 12),
            "lead_time_weeks": params.get("lead_time_weeks", 0),
            "assumption_source": params.get("assumption_source", "Illustrative assumption"),
            "confidence": params.get("confidence", "LOW_ASSUMPTION"),
        }
        analysis.append(row)
        if net_benefit is not None:
            calculable_rows.append(row)

    # Dynamic flip boundaries from validated/scenario inputs
    flip_boundaries = []
    if calculable_rows and use_scenario_assumptions:
        mon = next((r for r in analysis if r["action"] == "Monitor & Maintain"), None)
        buf = next((r for r in analysis if r["action"] == "Buffer Inventory"), None)
        dual = next((r for r in analysis if r["action"] == "Qualify Dual Source"), None)
        if buf and buf.get("risk_reduction") and buf["risk_reduction"] > 0:
            buf_break_even = round(buf["impl_cost_crore"] / buf["risk_reduction"], 2)
            flip_boundaries.append(
                f"Buffer Inventory breaks even at scenario Mean PCaR >= {buf_break_even:.2f} Cr (SCENARIO ASSUMPTION)."
            )
            if dual and dual.get("risk_reduction") and dual["risk_reduction"] > buf["risk_reduction"]:
                dual_over_buf = round(
                    (dual["impl_cost_crore"] - buf["impl_cost_crore"])
                    / (dual["risk_reduction"] - buf["risk_reduction"]),
                    2,
                )
                flip_boundaries.append(
                    f"Qualify Dual Source exceeds Buffer at scenario Mean PCaR >= {dual_over_buf:.2f} Cr (SCENARIO ASSUMPTION)."
                )
    if not flip_boundaries:
        flip_boundaries.append("NOT_CALCULABLE — verified PCaR and risk-reduction inputs required.")

    # Sort calculable rows first (descending net_benefit), then non-calculable
    analysis.sort(
        key=lambda x: (x["net_benefit_crore"] is not None, x["net_benefit_crore"] if x["net_benefit_crore"] is not None else -1e18),
        reverse=True,
    )
    best_calculable = max(calculable_rows, key=lambda x: x["net_benefit_crore"]) if calculable_rows else None

    # Evidence-gated recommendation rules (Phase 3.3 + Condition 2)
    status_norm = str(event_verification_status or "UNVERIFIED").strip().upper()
    if status_norm in ("UNVERIFIED", "REJECTED"):
        directive = "Monitor & Verify Sources (Human Review Required)"
        threshold_rec = "Monitor & Verify Sources"
        cost_adjusted_best = best_calculable["action"] if best_calculable else "Monitor & Maintain"
    elif status_norm == "POTENTIAL":
        directive = "Preparedness & Supplier Assessment (Contingency Only)"
        threshold_rec = "Preparedness & Supplier Assessment"
        cost_adjusted_best = best_calculable["action"] if best_calculable else "Monitor & Maintain"
    elif status_norm == "CONFIRMED":
        # Even when CONFIRMED, do not auto-recommend supplier replacement solely from HIGH risk_score
        if has_verified_exposure and (supplier_dependency_ratio is None or supplier_dependency_ratio >= 0.30):
            if best_calculable is not None:
                directive = best_calculable["action"]
            elif risk_score >= RISK_THRESHOLD_HIGH:
                directive = "Evaluate Dual Source / Buffer Feasibility (Verified Exposure)"
            elif risk_score >= RISK_THRESHOLD_MEDIUM:
                directive = "Buffer Inventory Assessment"
            else:
                directive = "Monitor & Maintain"
        else:
            directive = "Evaluate Operational Exposure & Buffer Feasibility (Pending Verified OEM Procurement)"
        threshold_rec = directive
        cost_adjusted_best = best_calculable["action"] if best_calculable else directive
    else:
        directive = "Monitor & Verify Sources (Human Review Required)"
        threshold_rec = directive
        cost_adjusted_best = best_calculable["action"] if best_calculable else "Monitor & Maintain"

    calculable_interventions = [
        r for r in calculable_rows if r.get("benefit_status") in ("CALCULABLE", "SCENARIO_ILLUSTRATIVE")
    ]
    return {
        "recommendation": directive,
        "cost_adjusted_best": cost_adjusted_best,
        "threshold_only_rec": threshold_rec,
        "agreement": cost_adjusted_best == threshold_rec,
        "event_verification_status": status_norm,
        "mitigation_benefit_status": (
            "SCENARIO_ILLUSTRATIVE" if (calculable_interventions and use_scenario_assumptions and pcar_mean_crore is not None)
            else ("CALCULABLE" if (calculable_interventions and pcar_mean_crore is not None) else "NOT_CALCULABLE")
        ),
        "flip_boundaries": flip_boundaries,
        "options_ranked": analysis,
        "note": (
            "Illustrative scenario assumptions only; not empirical OEM savings."
            if use_scenario_assumptions and pcar_mean_crore is not None
            else "Avoided loss and net benefit are NOT_CALCULABLE without verified PCaR and risk-reduction inputs."
        ),
    }


