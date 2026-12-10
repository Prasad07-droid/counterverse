# -*- coding: utf-8 -*-
"""
Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions — FastAPI REST Backend
========================================================================================================
Provides headless access to the Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions pipeline for
enterprise integration, CI/CD, and automated supply chain monitoring.

Endpoints:
  POST /api/v1/analyze-headline  — Full pipeline: SLM → GraphRAG → Risk → Directive
  POST /api/v1/simulate-risk     — Monte Carlo simulation with custom parameters
  POST /api/v1/calculate-pcar    — PCaR for predefined OEM or custom BOM
  GET  /api/v1/health            — System status, GPU, graph integrity

Launch:
  uvicorn api.main:app --host 0.0.0.0 --port 8000
"""

import hashlib
import os
import json
import secrets
import sys
import uuid
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, List, Dict, Any
from contextlib import asynccontextmanager

# ── Auth, metrics, rate-limiting ──
try:
    from src.auth import (
        create_access_token,
        authenticate_user,
        AUTH_AVAILABLE,
        oauth2_scheme,
        require_roles,
        require_officer,
        require_analyst,
        require_admin,
        require_authenticated,
        verify_security_configuration,
    )
except ImportError:
    AUTH_AVAILABLE = False
    oauth2_scheme = None
    def create_access_token(data, expires_delta=None): return "no-auth"
    def authenticate_user(u, p): return None
    def require_roles(*r): return lambda: None
    require_officer = lambda: None
    require_analyst = lambda: None
    require_admin = lambda: None
    require_authenticated = lambda: None
    def verify_security_configuration(): pass

try:
    from slowapi import Limiter, _rate_limit_exceeded_handler
    from slowapi.util import get_remote_address
    from slowapi.errors import RateLimitExceeded
    _limiter = Limiter(key_func=get_remote_address, default_limits=["60/minute"])
    _SLOWAPI_AVAILABLE = True
except ImportError:
    _limiter = None
    _SLOWAPI_AVAILABLE = False

try:
    from src.metrics import PROMETHEUS_AVAILABLE, RISK_SCORE_GAUGE, PCAR_GAUGE, alert_slack, alert_teams
    from prometheus_client import make_asgi_app as _make_metrics_app
except ImportError:
    PROMETHEUS_AVAILABLE = False
    RISK_SCORE_GAUGE = PCAR_GAUGE = None
    _make_metrics_app = None
    def alert_slack(message: str, level: str = "info") -> bool: return False
    def alert_teams(message: str, level: str = "info") -> bool: return False

# ── Path setup ──
_API_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _API_DIR.parent
for p in [str(_PROJECT_ROOT), str(_API_DIR)]:
    if p not in sys.path:
        sys.path.insert(0, p)

from fastapi import FastAPI, HTTPException, Depends, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# ── Project imports ──
from src.grounding_graph import (
    get_grounding_graph,
    get_graph_summary,
    ground_entities,
    verify_graph_integrity,
    _compute_graph_hash,
)
from src.module_c_causal import (
    simulate_causal_impact,
    calculate_deterministic_risk_score,
    compute_cost_adjusted_recommendation,
    RISK_THRESHOLD_HIGH,
    RISK_THRESHOLD_MEDIUM,
    classify_risk_band,
)
from src.module_i_report import generate_report
from src.tradestat_service import (
    TARGET_HS_CODES,
    compute_tradestat_analytics,
    get_hs_breakdown,
    load_annual_country_imports,
    load_annual_imports,
    load_monthly_imports,
    load_reconciliation_report,
    load_tradestat_inventory,
    load_validation_summary,
)
from src.automotive_end_use_service import (
    export_automotive_end_use_dataset,
    get_automotive_end_use_annual,
    get_automotive_end_use_benchmarks,
    get_automotive_end_use_sources,
    get_automotive_end_use_summary,
    get_automotive_end_use_validation,
)
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import (
    calculate_pcar,
    calculate_pcar_by_company,
    calculate_pcar_custom_bom,
    compute_pcar_attribution,
    OEM_PROFILES,
    SUPPORTED_OEM_COMPANIES,
    METRIC_VERSION,
    PCAR_ASSUMPTIONS,
)
from src.module_f_ops_sim import (
    DurationImpactRequest,
    OperationalSimulationRequest,
    analyze_duration_impact,
    simulate_operations,
)
from src.data_sources import (
    SOURCED_HS8542_BASELINE_CRORE,
    USD_INR_RATE,
    load_comtrade_data,
    sanitize_headline,
    fetch_headlines_resilient,
)
from src.module_a_ingest import _fetch_twitter

logger = logging.getLogger("counterverse.api")

# ── SLM availability check ──
SLM_AVAILABLE = False
_SLM_SKIP_REASON = "Not loaded"
try:
    import torch
    _HAS_GPU = torch.cuda.is_available()
except ImportError:
    _HAS_GPU = False

if _HAS_GPU:
    try:
        from src.module_b_slm import extract_signal, extract_signal_with_grounding
        SLM_AVAILABLE = True
        _SLM_SKIP_REASON = None
    except (ImportError, RuntimeError, OSError) as e:
        _SLM_SKIP_REASON = str(e)
else:
    _SLM_SKIP_REASON = "No CUDA GPU available"

# Import fast heuristic always
try:
    from src.module_b_slm import extract_signal_fast
except ImportError:
    extract_signal_fast = None


# ════════════════════════════════════════════════════════════════
# REQUEST / RESPONSE SCHEMAS
# ════════════════════════════════════════════════════════════════

class HeadlineRequest(BaseModel):
    """Request body for /analyze-headline."""
    headline: str = Field(..., min_length=5, max_length=500, description="News headline text")
    engine: str = Field(
        default="fast",
        description="Inference engine: 'fast' (rule-based heuristic) or 'slm' (Qwen2.5 GPU inference)"
    )
    company: str = Field(
        default="Maruti Suzuki",
        description="Target OEM for PCaR calculation"
    )
    mc_samples: int = Field(default=10000, ge=100, le=500000, description="Monte Carlo sample count")
    severity_pct_override: Optional[int] = Field(
        default=None,
        ge=0,
        le=100,
        description="Optional extracted severity-percent override; omitted preserves current behavior",
    )
    duration_days_override: Optional[int] = Field(
        default=None,
        ge=1,
        le=90,
        description="Optional extracted duration-days override; omitted preserves current behavior",
    )
    trusted_provenance_id: Optional[str] = Field(
        default=None,
        description="Optional server-issued provenance ID from human-officer confirmation or corroborated workflow",
    )

class HeadlineResponse(BaseModel):
    """Response for /analyze-headline."""
    headline: str
    engine_used: str
    signal: Dict[str, Any]
    grounding: Dict[str, Any]
    risk_score: float
    risk_label: str
    risk_state: str = "confirmed_observed_disruption"
    risk_state_label: str = "Confirmed Observed Disruption"
    event_verification_status: str = "UNVERIFIED"
    evidence_confidence: str = "LOW"
    evidence_confidence_reason: str = ""
    data_completeness: str = "PARTIAL_MACRO_ONLY"
    assumption_dependency: str = "HIGH_TIER_LOOKUP_AND_HEURISTIC_DR"
    confirmed_alert_eligible: bool = True
    confirmed_disruption_count_eligible: bool = True
    requires_human_confirmation: bool = False
    csco_directive: str
    mitigation_analysis: Optional[Dict[str, Any]] = None
    pcar_metrics: Dict[str, Any]
    pcar_attribution: Optional[Dict[str, Any]] = None
    pipeline_time_ms: float

class SimulateRequest(BaseModel):
    """Request body for /simulate-risk."""
    event_type: str = Field(default="supply_disruption", description="Disruption event type")
    severity: int = Field(default=3, ge=1, le=5, description="Severity level (1-5)")
    duration_days: int = Field(default=30, ge=1, le=365, description="Expected disruption duration")
    mc_samples: int = Field(default=10000, ge=100, le=500000, description="Monte Carlo draws")
    random_seed: Optional[int] = Field(default=42, description="Random seed for reproducibility")

class SimulateResponse(BaseModel):
    """Response for /simulate-risk."""
    risk_score: float
    risk_label: str
    probabilities: Dict[str, Any]
    mc_stats: Dict[str, float]
    simulation_config: Dict[str, Any]
    pipeline_time_ms: float

class PcarRequest(BaseModel):
    """Request body for /calculate-pcar."""
    company: str = Field(
        default="Maruti Suzuki",
        description="Target OEM or 'Entire Indian Automotive Industry' for aggregate"
    )
    risk_score: float = Field(default=0.65, ge=0.0, le=1.0, description="Input risk score")
    mc_samples: int = Field(default=10000, ge=100, le=500000, description="Monte Carlo draws")
    custom_baseline_crore: Optional[float] = Field(
        default=None,
        description="Custom BOM baseline in Crore INR (overrides UN Comtrade default)"
    )
    baseline_output_value_crore: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional output-value baseline in Crore INR; omitted means lost-output metrics are unavailable"
    )
    risk_state: Optional[str] = Field(
        default=None,
        description="Optional semantic risk state: confirmed_observed_disruption | potential_scenario | suppressed_signal | unconfirmed_standalone_scenario"
    )
    signal_confirmed_observed: bool = Field(
        default=False,
        description="Deprecated/ignored for authorization; confirmation requires server-side validated_signal_id"
    )
    validated_signal_id: Optional[str] = Field(
        default=None,
        description="Server-issued ID from /api/v1/simulate for a validated confirmed observed disruption"
    )
    headline: Optional[str] = Field(
        default=None,
        description="Optional event headline for token event-binding verification"
    )
    random_seed: int = Field(
        default=42,
        description="Monte Carlo random seed (bound to validated token when confirming attribution)"
    )
    component: Optional[str] = Field(
        default=None,
        description="Optional component identity for token binding verification"
    )
    disruption_type: Optional[str] = Field(
        default=None,
        description="Optional disruption type for token binding verification"
    )
    bom_components: Optional[List[Dict[str, Any]]] = Field(
        default=None,
        description="Optional BOM component list for token binding verification"
    )
    calculation_mode: Optional[str] = Field(
        default=None,
        description="Optional PCaR calculation mode: UNAVAILABLE (default for unverified top-down HS8542) | SCENARIO | CUSTOM_BOM"
    )

class PcarResponse(BaseModel):
    """Response for /calculate-pcar."""
    company_name: str
    pcar_mode: str = "UNAVAILABLE"
    evidence_status: str = "UNAVAILABLE"
    allocation_status: str = "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
    automotive_end_use_status: str = "AUTOMOTIVE_END_USE_SHARE_UNAVAILABLE"
    national_import_label: str = "INDIA_WIDE_IMPORT_EXPOSURE"
    industry_baseline_crore: Optional[float] = None
    scenario_label: Optional[str] = None
    allocation_unavailable_reason: Optional[str] = None
    effective_base_crore: Optional[float] = None
    mean_loss_crore: Optional[float] = None
    pcar_95_crore: Optional[float] = None
    pcar_99_crore: Optional[float] = None
    worst_case_loss_crore: Optional[float] = None
    extra_procurement_cost_mean_crore: Optional[float] = None
    extra_procurement_cost_p95_crore: Optional[float] = None
    extra_procurement_cost_p99_crore: Optional[float] = None
    lost_output_value_mean_crore: Optional[float] = None
    lost_output_value_p95_crore: Optional[float] = None
    lost_output_value_p99_crore: Optional[float] = None
    lost_output_value_status: str
    market_share_pct: Optional[float] = None
    dependency_ratio_pct: Optional[float] = None
    data_provenance: Optional[Dict[str, Any]] = None
    metric_version: str = "2.0.0"
    assumptions: Optional[Dict[str, Any]] = None
    pcar_attribution: Optional[Dict[str, Any]] = None
    pipeline_time_ms: float

class BOMComponentItem(BaseModel):
    """Line item in a Custom Bill of Materials."""
    component_name: str = Field(..., description="Component / part name")
    hs_code: str = Field(default="8542", description="HS Code (e.g. 8542 for Semiconductors)")
    annual_spend_crore: float = Field(..., gt=0, description="Annual procurement spend in ₹ Crore")

class CustomBOMRequest(BaseModel):
    """Request body for /calculate-custom-bom."""
    company_name: str = Field(default="Custom Enterprise OEM", description="Company or division name")
    components: List[BOMComponentItem] = Field(..., min_length=1, description="List of BOM line items")
    risk_score: float = Field(default=0.65, ge=0.0, le=1.0, description="Input risk score")
    mc_samples: int = Field(default=10000, ge=100, le=500000, description="Monte Carlo draws")
    ground_against_graph: bool = Field(default=True, description="Verify components against the grounding graph")
    baseline_output_value_crore: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional output-value baseline in Crore INR"
    )

class CustomBOMResponse(BaseModel):
    """Response for /calculate-custom-bom."""
    company_name: str
    pcar_mode: str = "CUSTOM_BOM"
    evidence_status: str = "SOURCE_BASED_ESTIMATE"
    allocation_status: str = "CUSTOM_BOM_VERIFIED_INPUTS"
    input_source: str = "user_supplied_bom"
    effective_base_crore: float
    component_count: int
    mean_loss_crore: float
    pcar_95_crore: float
    pcar_99_crore: float
    worst_case_loss_crore: float
    extra_procurement_cost_mean_crore: float
    extra_procurement_cost_p95_crore: float
    extra_procurement_cost_p99_crore: float
    lost_output_value_mean_crore: Optional[float] = None
    lost_output_value_p95_crore: Optional[float] = None
    lost_output_value_p99_crore: Optional[float] = None
    lost_output_value_status: str
    component_grounding: List[Dict[str, Any]]
    data_provenance: Optional[Dict[str, Any]] = None
    metric_version: str = "2.0.0"
    assumptions: Optional[Dict[str, Any]] = None
    pcar_attribution: Optional[Dict[str, Any]] = None
    pipeline_time_ms: float

class HeadlinesResponse(BaseModel):
    """Response for /api/v1/headlines."""
    success: bool = True
    fallback_tier: str
    data_vintage: str
    is_stale: bool = False
    staleness_warning: Optional[str] = None
    citation: Optional[str] = None
    message: Optional[str] = None
    total_headlines: int
    articles: List[Dict[str, Any]]
    sources_status: Dict[str, Any]

class DecisionActionRequest(BaseModel):
    """Request body for /api/v1/decision/action."""
    event_id: str = Field(..., description="Target event ID in the decision queue")
    action: str = Field(..., description="Action type: 'acknowledge', 'assign', 'comment', 'resolve'")
    officer: str = Field(default="Procurement Officer", description="Name or role of officer executing the action")
    notes: Optional[str] = Field(default="", description="Operational notes or comments")

class DecisionActionResponse(BaseModel):
    """Response for /api/v1/decision/action."""
    success: bool
    event_id: str
    status: str
    assigned_to: Optional[str] = None
    audit_trail: List[Dict[str, Any]]
    message: str

class HealthResponse(BaseModel):
    """Response for /health."""
    status: str
    mode: str
    data_vintage: str
    gpu_available: bool
    gpu_name: Optional[str] = None
    slm_available: bool
    slm_skip_reason: Optional[str] = None
    graph_nodes: int
    graph_edges: int
    graph_integrity: bool
    graph_hash: str
    baseline_crore: float
    usd_inr_rate: float
    version: str
    reasons: List[str] = Field(default_factory=list, description="Specific diagnostics for degraded or unhealthy status")


# ════════════════════════════════════════════════════════════════
# APP CONSTRUCTION
# ════════════════════════════════════════════════════════════════

# ── Startup Security Lifespan ──
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Validates that insecure default secrets/passwords are not used outside dev mode."""
    verify_security_configuration()
    yield

app = FastAPI(
    title="Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions API",
    description=(
        "Causal AI supply chain disruption risk assessment & Procurement Cost at Risk (PCaR) engine "
        "for Indian automotive semiconductors (risk scoring, GraphRAG grounding, conditional Monte Carlo "
        "scenario simulation, and mitigation evaluation). Not a future disruption forecasting system."
    ),
    version="2.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

# ── CORS Configuration (Restricted to Configured Origins) ──
_DEFAULT_ALLOWED_ORIGINS = [
    "http://localhost:3000",
    "http://localhost:5173",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:5173",
    "http://localhost:8501",
    "http://127.0.0.1:8501",
    "https://prasad07-droid.github.io",
    "https://counterverse.streamlit.app",
]
_env_allowed_origins = os.getenv("COUNTERVERSE_ALLOWED_ORIGINS")
ALLOWED_ORIGINS: List[str] = (
    [o.strip() for o in _env_allowed_origins.split(",") if o.strip()]
    if _env_allowed_origins
    else _DEFAULT_ALLOWED_ORIGINS
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# ── Request ID and Structured Logging Middleware ──
@app.middleware("http")
async def request_id_and_structured_logging(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    t0 = time.perf_counter()
    response: Response = await call_next(request)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    response.headers["X-Request-ID"] = req_id

    # Structured log
    log_record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "request_id": req_id,
        "method": request.method,
        "path": request.url.path,
        "status_code": response.status_code,
        "duration_ms": round(elapsed_ms, 2),
    }
    logger.info(json.dumps(log_record))
    return response

# ── Rate-limiter state ──
if _SLOWAPI_AVAILABLE and _limiter:
    app.state.limiter = _limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# ── Prometheus /metrics endpoint ──
if PROMETHEUS_AVAILABLE and _make_metrics_app:
    app.mount("/metrics", _make_metrics_app())

# ── Static files mount for generated reports ──
_STATIC_DIR = _PROJECT_ROOT / "static"
_STATIC_DIR.mkdir(parents=True, exist_ok=True)
(_STATIC_DIR / "reports").mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")


# ════════════════════════════════════════════════════════════════
# ENDPOINTS
# ════════════════════════════════════════════════════════════════

@app.post("/api/v1/analyze-headline", response_model=HeadlineResponse, dependencies=[Depends(require_authenticated)])
async def analyze_headline(req: HeadlineRequest):
    """
    Full pipeline: Headline → SLM Signal Extraction → GraphRAG Grounding →
    Deterministic Risk Score → Monte Carlo → PCaR Financial Quantification.
    """
    t0 = time.perf_counter()

    # 1. Signal extraction
    engine_used = req.engine
    if req.engine == "slm" and SLM_AVAILABLE:
        try:
            signal = extract_signal(
                req.headline,
                engine="slm",
                severity_pct_override=req.severity_pct_override,
                duration_days_override=req.duration_days_override,
            )
        except Exception as e:
            logger.warning(f"SLM inference failed: {e}. Falling back to fast.")
            signal = (
                extract_signal_fast(
                    req.headline,
                    severity_pct_override=req.severity_pct_override,
                    duration_days_override=req.duration_days_override,
                )
                if extract_signal_fast
                else _fallback_signal(
                    req.headline,
                    severity_pct_override=req.severity_pct_override,
                    duration_days_override=req.duration_days_override,
                )
            )
            engine_used = "fast (fallback)"
    elif extract_signal_fast:
        signal = extract_signal_fast(
            req.headline,
            severity_pct_override=req.severity_pct_override,
            duration_days_override=req.duration_days_override,
        )
        engine_used = "fast"
    else:
        signal = _fallback_signal(
            req.headline,
            severity_pct_override=req.severity_pct_override,
            duration_days_override=req.duration_days_override,
        )
        engine_used = "fallback"

    # 2. GraphRAG grounding
    grounding = ground_entities(signal)

    # 3. Deterministic risk scoring
    risk_result = calculate_deterministic_risk_score(signal)
    risk_score = risk_result.get("risk_score", 0.5)

    # Risk label
    risk_label = classify_risk_band(risk_score)

    # 4. Monte Carlo → PCaR
    probabilities = simulate_causal_impact(signal)
    mc_result = run_monte_carlo(probabilities, n_samples=req.mc_samples)

    # 5. PCaR calculation & baseline attribution
    macro_pcar = calculate_pcar(mc_result, company_name="Entire Indian Automotive Industry")
    if req.company in ("Macro (aggregate)", "Entire Indian Automotive Industry"):
        pcar_metrics = _sanitize_pcar(macro_pcar)
    else:
        try:
            company_pcar = calculate_pcar_by_company(req.company, macro_pcar)
            pcar_metrics = _sanitize_pcar(company_pcar)
        except (ValueError, KeyError):
            pcar_metrics = _sanitize_pcar(calculate_pcar(mc_result, company_name=req.company))

    prov_entry = _verify_trusted_provenance(req.trusted_provenance_id, req.headline)
    trust_info = _enforce_evidence_trust_boundary(risk_result, prov_entry, grounding, risk_score)
    risk_state = trust_info["risk_state"]
    risk_state_label = trust_info["risk_state_label"]
    confirmed_alert_eligible = trust_info["confirmed_alert_eligible"]
    confirmed_disruption_count_eligible = trust_info["confirmed_disruption_count_eligible"]
    requires_human_confirmation = trust_info["requires_human_confirmation"]

    baseline_pcar = _compute_baseline_pcar(
        company_name=req.company,
        n_samples=req.mc_samples,
        random_seed=42,
    )
    pcar_attribution = compute_pcar_attribution(pcar_metrics, baseline_pcar, risk_state=risk_state)

    # 6. CSCO directive & evidence quality (never coerce UNAVAILABLE PCaR None -> 0.0)
    ev_quality = _compute_evidence_quality(trust_info, prov_entry, grounding, pcar_metrics)
    mean_crore = pcar_metrics.get("mean_loss_crore")
    has_verified_exposure = pcar_metrics.get("pcar_mode") == "CUSTOM_BOM"
    use_scenario_assumptions = pcar_metrics.get("pcar_mode") in ("SCENARIO", "CUSTOM_BOM")
    directive_result = compute_cost_adjusted_recommendation(
        risk_score=risk_score,
        pcar_mean_crore=float(mean_crore) if mean_crore is not None else None,
        event_verification_status=ev_quality["event_verification_status"],
        has_verified_exposure=has_verified_exposure,
        use_scenario_assumptions=use_scenario_assumptions,
    )
    csco_directive = directive_result.get("recommendation", "Monitor & Verify Sources (Human Review Required)")

    elapsed_ms = (time.perf_counter() - t0) * 1000

    # Optional opt-in high-risk alerting (never blocks pipeline, gated by confirmed_alert_eligible)
    _dispatch_high_risk_alert(
        req.headline,
        risk_score,
        risk_label,
        req.company,
        float(mean_crore) if mean_crore is not None else 0.0,
        confirmed_alert_eligible=confirmed_alert_eligible,
    )

    return HeadlineResponse(
        headline=req.headline,
        engine_used=engine_used,
        signal=_safe_dict(signal),
        grounding=grounding,
        risk_score=round(risk_score, 4),
        risk_label=risk_label,
        risk_state=risk_state,
        risk_state_label=risk_state_label,
        event_verification_status=ev_quality["event_verification_status"],
        evidence_confidence=ev_quality["evidence_confidence"],
        evidence_confidence_reason=ev_quality["evidence_confidence_reason"],
        data_completeness=ev_quality["data_completeness"],
        assumption_dependency=ev_quality["assumption_dependency"],
        confirmed_alert_eligible=confirmed_alert_eligible,
        confirmed_disruption_count_eligible=confirmed_disruption_count_eligible,
        requires_human_confirmation=requires_human_confirmation,
        csco_directive=csco_directive,
        mitigation_analysis=directive_result,
        pcar_metrics=pcar_metrics,
        pcar_attribution=pcar_attribution,
        pipeline_time_ms=round(elapsed_ms, 1),
    )


class SignalExtractionRequest(BaseModel):
    headline: str = Field(..., min_length=5, max_length=500)
    engine: str = Field(default="fast")
    article_context: Optional[Dict[str, Any]] = None
    trusted_provenance_id: Optional[str] = None


class SignalConfirmRequest(BaseModel):
    headline: str = Field(..., min_length=5, max_length=500)
    justification: Optional[str] = Field(default="Authorized officer confirmation")
    source_evidence: Optional[str] = Field(default=None, description="Corroborating source URL or document reference")
    article_context: Optional[Dict[str, Any]] = None


@app.post("/api/v1/signal/confirm", tags=["Pipeline"])
async def confirm_signal_provenance_endpoint(
    req: SignalConfirmRequest,
    user: dict = Depends(require_roles("admin", "officer")),
):
    """
    Explicitly validate and register a human-confirmed headline provenance record (admin/officer RBAC only).
    Rejects mitigating, neutral, potential, forecast, historical, uncertain, outside-scope, or ungrounded signals.
    """
    sig = extract_signal_fast(req.headline, article_context=req.article_context) if extract_signal_fast else _fallback_signal(req.headline)
    sig["headline"] = req.headline
    grounding = ground_entities(sig)
    risk_res = calculate_deterministic_risk_score(sig)

    if (
        not sig.get("is_disruption", False)
        or risk_res.get("risk_state") != "confirmed_observed_disruption"
        or risk_res.get("event_polarity") != "adverse"
        or risk_res.get("occurrence_type") != "observed"
        or risk_res.get("outside_counterverse_scope")
        or risk_res.get("requires_human_confirmation")
        or (grounding.get("summary") or {}).get("verified_count", 0) < 1
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Signal is ineligible for confirmed disruption status "
                f"(risk_state={risk_res.get('risk_state')}, polarity={risk_res.get('event_polarity')}, "
                f"occurrence={risk_res.get('occurrence_type')}, scope={risk_res.get('counterverse_scope_relevance')})."
            ),
        )

    confirmed_at = datetime.now(timezone.utc).isoformat()
    confirmed_by = str(user.get("sub") or "officer")
    prov_id = register_trusted_article_record(
        title=req.headline,
        source_type="human_officer_confirmed",
        publisher="Authorized Officer Review",
        published_at=confirmed_at,
        independently_corroborated=True,
        confirmed_by=confirmed_by,
        confirmation_timestamp=confirmed_at,
        source_evidence=req.source_evidence or req.justification or "",
        disruption_type=str(sig.get("disruption_type") or ""),
        component=str(sig.get("component") or ""),
    )
    return {
        "trusted_provenance_id": prov_id,
        "signal_provenance": "human_officer_confirmed",
        "headline": req.headline,
        "confirmed_by": confirmed_by,
        "confirmation_timestamp": confirmed_at,
        "source_evidence": req.source_evidence or req.justification,
        "event_fingerprint": _event_fingerprint(req.headline, str(sig.get("disruption_type") or ""), str(sig.get("component") or "")),
    }


@app.post("/api/v1/signal", tags=["Pipeline"], dependencies=[Depends(require_authenticated)])
async def extract_signal_endpoint(req: SignalExtractionRequest):
    """
    Extracts structured supply chain disruption signal from unstructured headline.
    """
    if req.engine == "slm" and SLM_AVAILABLE:
        try:
            signal = extract_signal(req.headline, engine="slm", article_context=req.article_context)
        except Exception:
            signal = extract_signal_fast(req.headline, article_context=req.article_context) if extract_signal_fast else _fallback_signal(req.headline)
    elif extract_signal_fast:
        signal = extract_signal_fast(req.headline, article_context=req.article_context)
    else:
        signal = _fallback_signal(req.headline)

    grounding = ground_entities(signal)
    prov_entry = _verify_trusted_provenance(req.trusted_provenance_id, req.headline)
    signal_provenance = prov_entry["source_type"] if prov_entry else "caller_supplied_text"
    trusted_id = req.trusted_provenance_id if prov_entry else None
    signal["signal_provenance"] = signal_provenance
    signal["trusted_provenance_id"] = trusted_id
    return {
        "signal": _safe_dict(signal),
        "grounding": grounding,
        "engine_used": req.engine,
        "signal_provenance": signal_provenance,
        "trusted_provenance_id": trusted_id,
    }


@app.post("/api/v1/simulate", tags=["Pipeline"], dependencies=[Depends(require_authenticated)])
async def simulate_endpoint(signal_payload: Dict[str, Any]):
    """
    Propagates an extracted signal through causal scoring and Monte Carlo simulation.
    Accepts either an extracted signal directly or a dict wrapping { "signal": ... }.
    Accepts optional mc_samples (default: 10000) and seed/random_seed (default: 42).
    """
    sig = signal_payload.get("signal", signal_payload)
    risk_result = calculate_deterministic_risk_score(sig)
    risk_score = risk_result.get("risk_score", 0.5)
    risk_label = classify_risk_band(risk_score)

    mc_samples = int(signal_payload.get("mc_samples") or signal_payload.get("n_samples") or 10000)
    seed_val = signal_payload.get("seed")
    if seed_val is None:
        seed_val = signal_payload.get("random_seed")
    seed = int(seed_val) if seed_val is not None else 42

    probabilities = simulate_causal_impact(sig)
    mc_result = run_monte_carlo(probabilities, n_samples=mc_samples, random_seed=seed)

    calc_mode = signal_payload.get("calculation_mode")
    pcar_macro = calculate_pcar(
        mc_result,
        company_name="Entire Indian Automotive Industry",
        random_seed=seed,
        calculation_mode=calc_mode,
    )
    baseline_pcar = _compute_baseline_pcar(
        company_name="Entire Indian Automotive Industry",
        n_samples=mc_samples,
        random_seed=seed,
        calculation_mode=calc_mode,
    )

    prov_id = signal_payload.get("trusted_provenance_id") or sig.get("trusted_provenance_id")
    headline_str = str(sig.get("headline") or "")
    prov_entry = _verify_trusted_provenance(prov_id, headline_str)
    sig_grounding = sig.get("grounding") or ground_entities(sig)

    trust_info = _enforce_evidence_trust_boundary(risk_result, prov_entry, sig_grounding, risk_score)
    risk_state = trust_info["risk_state"]
    risk_state_label = trust_info["risk_state_label"]
    confirmed_alert_eligible = trust_info["confirmed_alert_eligible"]
    confirmed_disruption_count_eligible = trust_info["confirmed_disruption_count_eligible"]
    requires_human_confirmation = trust_info["requires_human_confirmation"]
    confirmation_eligible = trust_info["confirmation_eligible"]

    pcar_attribution = compute_pcar_attribution(pcar_macro, baseline_pcar, risk_state=risk_state)

    validated_signal_id = None
    bound_company = str(
        signal_payload.get("company")
        or signal_payload.get("target_oem")
        or sig.get("company")
        or "Entire Indian Automotive Industry"
    )
    req_custom_base = signal_payload.get("custom_baseline_crore")
    req_output_val = signal_payload.get("baseline_output_value_crore")
    req_bom = signal_payload.get("bom_components")

    if confirmation_eligible:
        validated_signal_id = _register_validated_signal(
            risk_score=round(risk_score, 4),
            risk_state=risk_state,
            headline=headline_str,
            disruption_type=str(sig.get("disruption_type") or ""),
            component=str(sig.get("component") or ""),
            bound_company=bound_company,
            mc_samples=mc_samples,
            random_seed=seed,
            custom_baseline_crore=req_custom_base,
            baseline_output_value_crore=req_output_val,
            bom_components=req_bom,
            confirmed_by=str(prov_entry.get("confirmed_by") or "") if prov_entry else "",
            confirmation_timestamp=str(prov_entry.get("confirmation_timestamp") or "") if prov_entry else "",
            provenance_source_type=str(prov_entry.get("source_type") or "") if prov_entry else "",
        )

    ev_quality = _compute_evidence_quality(trust_info, prov_entry, sig_grounding, pcar_macro)
    macro_mean = pcar_macro.get("mean_loss_crore")
    directive_result = compute_cost_adjusted_recommendation(
        risk_score=risk_score,
        pcar_mean_crore=float(macro_mean) if macro_mean is not None else None,
        event_verification_status=ev_quality["event_verification_status"],
        has_verified_exposure=(pcar_macro.get("pcar_mode") == "CUSTOM_BOM"),
        use_scenario_assumptions=(pcar_macro.get("pcar_mode") in ("SCENARIO", "CUSTOM_BOM")),
    )

    return {
        "risk_score": round(risk_score, 4),
        "risk_label": risk_label,
        "risk_state": risk_state,
        "risk_state_label": risk_state_label,
        "event_verification_status": ev_quality["event_verification_status"],
        "evidence_confidence": ev_quality["evidence_confidence"],
        "evidence_confidence_reason": ev_quality["evidence_confidence_reason"],
        "data_completeness": ev_quality["data_completeness"],
        "assumption_dependency": ev_quality["assumption_dependency"],
        "confirmed_alert_eligible": confirmed_alert_eligible,
        "confirmed_disruption_count_eligible": confirmed_disruption_count_eligible,
        "requires_human_confirmation": requires_human_confirmation,
        "provenance_verified": confirmation_eligible,
        "signal_provenance": prov_entry["source_type"] if prov_entry else "caller_supplied_text",
        "independently_corroborated": bool(prov_entry.get("independently_corroborated")) if prov_entry else False,
        "validated_signal_id": validated_signal_id,
        "mitigation_analysis": directive_result,
        "risk_result": _safe_dict(risk_result),
        "factor_breakdown": risk_result.get("breakdown", {}),
        "probabilities": {k: v for k, v in probabilities.items() if not k.startswith("_") and not isinstance(v, dict)},
        "mc_stats": {
            "mean_drop": round(float(mc_result["mean_drop"]), 2),
            "p95_drop": round(float(mc_result["p95_drop"]), 2),
            "p99_drop": round(float(mc_result["p99_drop"]), 2),
            "n_samples": mc_result.get("n_samples", mc_samples),
        },
        "simulation_config": {
            "mc_samples": mc_samples,
            "random_seed": seed,
        },
        "pcar": _sanitize_pcar(pcar_macro),
        "pcar_attribution": pcar_attribution,
        "csco_directive": directive_result.get("recommendation", "Maintain Standard Operations"),
        "metric_version": pcar_macro.get("metric_version", METRIC_VERSION),
        "assumptions": pcar_macro.get("assumptions"),
    }


@app.post("/api/v1/simulate-risk", response_model=SimulateResponse, dependencies=[Depends(require_analyst)])
async def simulate_risk(req: SimulateRequest):
    """
    Runs Monte Carlo simulation with custom parameters.
    Returns risk distribution statistics without requiring a headline.
    """
    t0 = time.perf_counter()

    # Build a synthetic signal from parameters
    synthetic_signal = {
        "event_type": req.event_type,
        "severity": req.severity,
        "duration_days": req.duration_days,
        "recovery_time_days": max(30, req.duration_days // 2),
        "affected_regions": ["China", "Taiwan"],
        "component": "Integrated Circuits",
        "impacted_industries": ["Automotive", "Semiconductors"],
        "companies": [],
    }

    risk_result = calculate_deterministic_risk_score(synthetic_signal)
    risk_score = risk_result.get("risk_score", 0.5)

    risk_label = classify_risk_band(risk_score)

    probabilities = simulate_causal_impact(synthetic_signal)
    mc_result = run_monte_carlo(
        probabilities,
        n_samples=req.mc_samples,
        random_seed=req.random_seed,
    )

    mc_stats = {
        "mean_drop_pct": mc_result["mean_drop"],
        "median_drop_pct": mc_result["median_drop"],
        "p95_drop_pct": mc_result["p95_drop"],
        "p99_drop_pct": mc_result["p99_drop"],
        "n_samples": mc_result["n_samples"],
    }

    # Remove numpy arrays for JSON serialization
    prob_safe = {k: v for k, v in probabilities.items() if k != "_risk_meta" and not isinstance(v, dict)}

    elapsed_ms = (time.perf_counter() - t0) * 1000

    return SimulateResponse(
        risk_score=round(risk_score, 4),
        risk_label=risk_label,
        probabilities=prob_safe,
        mc_stats=mc_stats,
        simulation_config={
            "event_type": req.event_type,
            "severity": req.severity,
            "duration_days": req.duration_days,
            "mc_samples": req.mc_samples,
            "random_seed": req.random_seed,
        },
        pipeline_time_ms=round(elapsed_ms, 1),
    )


@app.post("/api/v1/pcar/calculate", response_model=PcarResponse, tags=["Procurement Cost-at-Risk"], dependencies=[Depends(require_authenticated)])
@app.post("/api/v1/calculate-pcar", response_model=PcarResponse, dependencies=[Depends(require_authenticated)])
async def calculate_pcar_endpoint(req: PcarRequest):
    """
    Calculate Procurement Cost at Risk for a specific OEM or custom baseline.
    """
    t0 = time.perf_counter()

    # Build minimal signal for the requested risk score
    is_suppressed_req = (req.risk_score == 0.0) or (req.risk_state == "suppressed_signal")
    synthetic_signal = {
        "is_disruption": not is_suppressed_req,
        "event_type": "supply_disruption",
        "severity": 0 if is_suppressed_req else max(1, min(5, int(req.risk_score * 5) + 1)),
        "duration_days": 0 if is_suppressed_req else 60,
        "recovery_time_days": 0 if is_suppressed_req else 45,
        "affected_regions": ["China"],
        "component": "Integrated Circuits",
        "impacted_industries": ["Automotive"],
        "companies": [],
    }

    probabilities = simulate_causal_impact(synthetic_signal)
    mc_result = run_monte_carlo(probabilities, n_samples=req.mc_samples, random_seed=req.random_seed)

    baseline = req.custom_baseline_crore or SOURCED_HS8542_BASELINE_CRORE
    effective_calc_mode = req.calculation_mode
    if effective_calc_mode is None and req.custom_baseline_crore is not None:
        effective_calc_mode = "SCENARIO"

    if req.company in ("Entire Indian Automotive Industry", "Macro (aggregate)"):
        pcar = calculate_pcar(
            mc_result,
            baseline_revenue_crore=baseline,
            company_name="Entire Indian Automotive Industry",
            baseline_output_value_crore=req.baseline_output_value_crore,
            random_seed=req.random_seed,
            calculation_mode=effective_calc_mode,
        )
    else:
        macro_pcar = calculate_pcar(
            mc_result,
            baseline_revenue_crore=baseline,
            company_name="Entire Indian Automotive Industry",
            baseline_output_value_crore=req.baseline_output_value_crore,
            random_seed=req.random_seed,
            calculation_mode=effective_calc_mode,
        )
        try:
            pcar = calculate_pcar_by_company(req.company, macro_pcar)
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown company: '{req.company}'. Supported: {SUPPORTED_OEM_COMPANIES}"
            )

    elapsed_ms = (time.perf_counter() - t0) * 1000
    baseline_pcar = _compute_baseline_pcar(
        company_name=req.company,
        n_samples=req.mc_samples,
        random_seed=req.random_seed,
        baseline_revenue_crore=baseline,
        baseline_output_value_crore=req.baseline_output_value_crore,
        calculation_mode=effective_calc_mode,
    )
    reg_entry = _VALIDATED_SIGNAL_REGISTRY.get(req.validated_signal_id) if req.validated_signal_id else None
    now_ts = time.time()
    token_headline_ok = (
        req.headline is None
        or (reg_entry is not None and req.headline.strip().lower() == str(reg_entry.get("headline", "")).strip().lower())
    )
    token_component_ok = (
        req.component is None
        or (reg_entry is not None and req.component.strip().lower() == str(reg_entry.get("component", "")).strip().lower())
    )
    token_disruption_ok = (
        req.disruption_type is None
        or (reg_entry is not None and req.disruption_type.strip().lower() == str(reg_entry.get("disruption_type", "")).strip().lower())
    )
    req_bom_fp = _bom_fingerprint(req.bom_components)
    token_bom_ok = (
        reg_entry is not None and req_bom_fp == str(reg_entry.get("bom_fingerprint", "default_comtrade_hs8542"))
    )
    if req.risk_state == "suppressed_signal":
        effective_risk_state = "suppressed_signal"
    elif req.risk_state == "potential_scenario":
        effective_risk_state = "potential_scenario"
    elif (
        req.risk_state == "confirmed_observed_disruption"
        and reg_entry is not None
        and not reg_entry.get("consumed", False)
        and now_ts <= float(reg_entry.get("expires_at", 0.0))
        and reg_entry.get("risk_state") == "confirmed_observed_disruption"
        and abs(float(reg_entry.get("risk_score", -1.0)) - float(req.risk_score)) < 1e-3
        and reg_entry.get("bound_company") == req.company
        and int(reg_entry.get("mc_samples", -1)) == int(req.mc_samples)
        and int(reg_entry.get("random_seed", -1)) == int(req.random_seed)
        and reg_entry.get("custom_baseline_crore") == req.custom_baseline_crore
        and reg_entry.get("baseline_output_value_crore") == req.baseline_output_value_crore
        and token_headline_ok
        and token_component_ok
        and token_disruption_ok
        and token_bom_ok
        and req.risk_score > 0.0
    ):
        reg_entry["consumed"] = True
        effective_risk_state = "confirmed_observed_disruption"
    else:
        effective_risk_state = "unconfirmed_standalone_scenario"
    pcar_attribution = compute_pcar_attribution(pcar, baseline_pcar, risk_state=effective_risk_state)

    def _round_opt(val: Optional[float]) -> Optional[float]:
        return round(float(val), 2) if val is not None else None

    return PcarResponse(
        company_name=pcar.get("company_name", req.company),
        pcar_mode=pcar.get("pcar_mode", "UNAVAILABLE"),
        evidence_status=pcar.get("evidence_status", "UNAVAILABLE"),
        allocation_status=pcar.get("allocation_status", "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"),
        automotive_end_use_status=pcar.get("automotive_end_use_status", "AUTOMOTIVE_END_USE_SHARE_UNAVAILABLE"),
        national_import_label=pcar.get("national_import_label", "INDIA_WIDE_IMPORT_EXPOSURE"),
        industry_baseline_crore=pcar.get("industry_baseline_crore"),
        scenario_label=pcar.get("scenario_label"),
        allocation_unavailable_reason=pcar.get("allocation_unavailable_reason"),
        effective_base_crore=pcar.get("effective_base_crore"),
        mean_loss_crore=_round_opt(pcar.get("mean_loss_crore")),
        pcar_95_crore=_round_opt(pcar.get("pcar_95_crore")),
        pcar_99_crore=_round_opt(pcar.get("pcar_99_crore")),
        worst_case_loss_crore=_round_opt(pcar.get("worst_case_loss_crore")),
        extra_procurement_cost_mean_crore=_round_opt(pcar.get("extra_procurement_cost_mean_crore")),
        extra_procurement_cost_p95_crore=_round_opt(pcar.get("extra_procurement_cost_p95_crore")),
        extra_procurement_cost_p99_crore=_round_opt(pcar.get("extra_procurement_cost_p99_crore")),
        lost_output_value_mean_crore=pcar.get("lost_output_value_mean_crore"),
        lost_output_value_p95_crore=pcar.get("lost_output_value_p95_crore"),
        lost_output_value_p99_crore=pcar.get("lost_output_value_p99_crore"),
        lost_output_value_status=pcar.get(
            "lost_output_value_status",
            "not_calculated_missing_output_value_baseline",
        ),
        market_share_pct=pcar.get("market_share_pct"),
        dependency_ratio_pct=pcar.get("dependency_ratio_pct"),
        data_provenance=pcar.get("data_provenance"),
        metric_version=pcar.get("metric_version", METRIC_VERSION),
        assumptions=pcar.get("assumptions"),
        pcar_attribution=pcar_attribution,
        pipeline_time_ms=round(elapsed_ms, 1),
    )


@app.post(
    "/api/v1/calculate-custom-bom",
    response_model=CustomBOMResponse,
    tags=["Procurement Cost-at-Risk"],
    summary="Compute enterprise PCaR from a custom Bill of Materials (BOM) with GraphRAG grounding",
    dependencies=[Depends(require_authenticated)],
)
async def calculate_custom_bom(req: CustomBOMRequest):
    """
    Computes enterprise-specific Procurement Cost-at-Risk (PCaR) from an OEM's
    custom Bill of Materials (component name, HS code, annual spend in ₹ Crore).
    
    Validates each line item against the supply-chain grounding graph and replaces
    the aggregate UN Comtrade macro baseline with the enterprise's actual BOM spend.
    """
    t0 = time.perf_counter()
    components_raw = [c.model_dump() for c in req.components]

    # Run Monte Carlo simulation based on input risk
    dummy_signal = {
        "event_type": "supply_disruption",
        "severity": min(5, max(1, int(req.risk_score * 5) + 1)),
        "duration_days": 30,
        "recovery_time_days": 30,
        "affected_regions": ["Taiwan", "East Asia"],
        "component": "Integrated Circuits",
        "impacted_industries": ["Automotive"],
        "companies": [req.company_name],
    }
    probs = simulate_causal_impact(dummy_signal)
    mc_result = run_monte_carlo(probs, n_samples=req.mc_samples)

    try:
        custom_pcar = calculate_pcar_custom_bom(
            mc_samples=mc_result,
            bom_components=components_raw,
            company_name=req.company_name,
            ground_against_graph=req.ground_against_graph,
            baseline_output_value_crore=req.baseline_output_value_crore,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    elapsed_ms = (time.perf_counter() - t0) * 1000
    baseline_probs = simulate_causal_impact({"is_disruption": False, "severity": 0, "duration_days": 0})
    baseline_mc = run_monte_carlo(baseline_probs, n_samples=req.mc_samples, random_seed=42)
    baseline_custom_pcar = calculate_pcar_custom_bom(
        mc_samples=baseline_mc,
        bom_components=components_raw,
        company_name=req.company_name,
        ground_against_graph=req.ground_against_graph,
        baseline_output_value_crore=req.baseline_output_value_crore,
    )
    custom_attr = compute_pcar_attribution(
        custom_pcar,
        baseline_custom_pcar,
        risk_state="unconfirmed_standalone_scenario",
    )
    custom_attr["pcar_attribution_label"] = (
        "Custom BOM Standalone Scenario Exposure (Event Attribution Not Available)"
    )

    return CustomBOMResponse(
        company_name=custom_pcar.get("company_name", req.company_name),
        pcar_mode=custom_pcar.get("pcar_mode", "CUSTOM_BOM"),
        evidence_status=custom_pcar.get("evidence_status", "SOURCE_BASED_ESTIMATE"),
        allocation_status=custom_pcar.get("allocation_status", "CUSTOM_BOM_VERIFIED_INPUTS"),
        input_source=custom_pcar.get("input_source", "user_supplied_bom"),
        effective_base_crore=float(custom_pcar.get("effective_base_crore", custom_pcar.get("total_baseline_crore", 0.0))),
        component_count=int(custom_pcar.get("component_count", custom_pcar.get("num_components", len(components_raw)))),
        mean_loss_crore=round(float(custom_pcar.get("mean_loss_crore", 0.0)), 2),
        pcar_95_crore=round(float(custom_pcar.get("pcar_95_crore", 0.0)), 2),
        pcar_99_crore=round(float(custom_pcar.get("pcar_99_crore", 0.0)), 2),
        worst_case_loss_crore=round(float(custom_pcar.get("worst_case_loss_crore", 0.0)), 2),
        extra_procurement_cost_mean_crore=round(float(custom_pcar.get("extra_procurement_cost_mean_crore", 0.0)), 2),
        extra_procurement_cost_p95_crore=round(float(custom_pcar.get("extra_procurement_cost_p95_crore", 0.0)), 2),
        extra_procurement_cost_p99_crore=round(float(custom_pcar.get("extra_procurement_cost_p99_crore", 0.0)), 2),
        lost_output_value_mean_crore=custom_pcar.get("lost_output_value_mean_crore"),
        lost_output_value_p95_crore=custom_pcar.get("lost_output_value_p95_crore"),
        lost_output_value_p99_crore=custom_pcar.get("lost_output_value_p99_crore"),
        lost_output_value_status=custom_pcar.get(
            "lost_output_value_status",
            "not_calculated_missing_output_value_baseline",
        ),
        component_grounding=custom_pcar.get("component_grounding", custom_pcar.get("grounding_results", [])),
        data_provenance=custom_pcar.get("data_provenance"),
        metric_version=custom_pcar.get("metric_version", METRIC_VERSION),
        assumptions=custom_pcar.get("assumptions"),
        pcar_attribution=custom_attr,
        pipeline_time_ms=round(elapsed_ms, 1),
    )


@app.post(
    "/api/v1/simulate-operations",
    tags=["Operational Simulation"],
    summary="Deterministic day-by-day inventory, capacity-constrained alternative sourcing, and BOM bottleneck simulation",
    dependencies=[Depends(require_authenticated)],
)
async def simulate_operations_endpoint(req: OperationalSimulationRequest):
    """
    Runs deterministic what-if operational inventory simulation (Module F) across
    baseline, unmitigated, and mitigated scenarios.
    Complements Monte Carlo / PCaR without mutating the supply-chain graph or PCaR outputs.
    """
    t0 = time.perf_counter()
    result = simulate_operations(req)
    result["pipeline_time_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return result


@app.post(
    "/api/v1/duration-impact",
    tags=["Operational Simulation"],
    summary="Disruption Duration Impact Analysis across 7/14/30/60/90-day scenarios",
    dependencies=[Depends(require_authenticated)],
)
async def duration_impact_endpoint(req: DurationImpactRequest):
    """
    Evaluates how procurement financial exposure, inventory buffer depletion, and
    alternative-sourcing recovery vary across 7/14/30/60/90-day disruption durations.
    Reuses Module F and preserves existing PCaR non-additivity.
    """
    t0 = time.perf_counter()
    result = analyze_duration_impact(req)
    result["pipeline_time_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return result


@app.get("/api/v1/health", response_model=HealthResponse)
async def health():
    """System health check: GPU, SLM, graph integrity, baselines."""
    G = get_grounding_graph()
    integrity = verify_graph_integrity(G)
    graph_hash = _compute_graph_hash(G)

    reasons: List[str] = []
    GOLDEN_HASH = "31f67108669b9208"

    # 1. Critical graph health checks
    if not integrity:
        reasons.append("Graph integrity verification failed (topology disconnected or invalid)")
    if graph_hash != GOLDEN_HASH:
        reasons.append(f"Graph hash mismatch: expected {GOLDEN_HASH}, computed {graph_hash}")

    # 2. SLM and GPU availability
    if not SLM_AVAILABLE:
        reasons.append(f"SLM inference unavailable: {_SLM_SKIP_REASON or 'Not loaded'} (fast heuristic active)")

    # 3. Custom overlay presence
    overlay_path = _PROJECT_ROOT / "data" / "processed" / "grounding_graph_custom.json"
    if not overlay_path.exists():
        reasons.append("Grounding graph custom overlay file missing from disk")

    # 4. Headline cache database staleness check
    cache_db_path = _PROJECT_ROOT / "data" / "processed" / "headline_cache.db"
    if not cache_db_path.exists():
        reasons.append("Headline cache database missing from disk")
    else:
        try:
            mtime = cache_db_path.stat().st_mtime
            age_hours = (time.time() - mtime) / 3600.0
            if age_hours > 24.0:
                reasons.append(f"Headline cache is stale ({age_hours:.1f} hours old, threshold 24h)")
        except Exception:
            pass

    # Status classification: unhealthy if graph broken or hash mismatch; degraded if warnings exist; otherwise healthy
    if not integrity or graph_hash != GOLDEN_HASH:
        status_code = "unhealthy"
    elif reasons:
        status_code = "degraded"
    else:
        status_code = "healthy"

    gpu_name = None
    if _HAS_GPU:
        try:
            import torch
            gpu_name = torch.cuda.get_device_name(0)
        except Exception:
            pass

    comtrade_data = load_comtrade_data()

    return HealthResponse(
        status=status_code,
        mode="slm" if SLM_AVAILABLE else "fast",
        data_vintage=str(comtrade_data.get("data_vintage", "2022 Full Year")),
        gpu_available=_HAS_GPU,
        gpu_name=gpu_name,
        slm_available=SLM_AVAILABLE,
        slm_skip_reason=_SLM_SKIP_REASON,
        graph_nodes=G.number_of_nodes(),
        graph_edges=G.number_of_edges(),
        graph_integrity=integrity,
        graph_hash=graph_hash,
        baseline_crore=float(SOURCED_HS8542_BASELINE_CRORE),
        usd_inr_rate=USD_INR_RATE,
        version="2.0.0",
        reasons=reasons,
    )


@app.get(
    "/api/v1/headlines",
    response_model=HeadlinesResponse,
    tags=["Ingestion"],
    summary="Fetch live or cached supply chain disruption headlines with resilient 4-tier fallback",
    dependencies=[Depends(require_authenticated)],
)
async def get_headlines_endpoint(max_records: int = 8):
    """
    Retrieves supply chain disruption headlines using a 4-tier fallback chain:
      1. GDELT 2.0 API (live)
      2. Google News RSS (live fallback)
      3. SQLite cached headlines (recent)
      4. Static fallback cache (last resort)

    Surfaces data provenance, vintage, staleness warnings, and source statuses (including Twitter).
    """
    res = fetch_headlines_resilient(max_records=max_records)
    tw_status = _fetch_twitter()

    tier = res.get("fallback_tier", "UNKNOWN")
    sources_status = {
        "gdelt": "active" if tier == "GDELT_LIVE" else "fallback_triggered",
        "rss": "active" if tier in ("GDELT_LIVE", "RSS_LIVE") else "fallback_triggered",
        "sqlite": "available",
        "twitter": {
            "status": tw_status.get("status", "not_configured"),
            "message": tw_status.get("message", "Twitter credentials not configured (COUNTERVERSE_TWITTER_BEARER_TOKEN missing)"),
        },
    }

    articles = res.get("articles", [])

    return HeadlinesResponse(
        success=bool(res.get("success", True)),
        fallback_tier=tier,
        data_vintage=res.get("data_vintage", "UNKNOWN"),
        is_stale=bool(res.get("is_stale", False)),
        staleness_warning=res.get("staleness_warning"),
        citation=res.get("citation"),
        message=res.get("message"),
        total_headlines=len(articles),
        articles=articles,
        sources_status=sources_status,
    )

# ════════════════════════════════════════════════════════════════
# DECISION SUPPORT REPORT ENDPOINT
# ════════════════════════════════════════════════════════════════

class ReportRequest(BaseModel):
    """Request body for /generate-report."""
    headline: str = Field(..., min_length=5, max_length=500, description="News headline text")
    oem: str = Field(default="Maruti Suzuki", description="Target OEM")
    engine: str = Field(default="fast", description="Inference engine: 'fast' or 'slm'")
    mc_samples: Optional[int] = Field(default=10000, ge=100, le=500000, description="Monte Carlo sample count")
    trusted_provenance_id: Optional[str] = Field(default=None, description="Optional server-issued provenance ID")
    calculation_mode: Optional[str] = Field(default=None, description="Optional PCaR calculation mode: UNAVAILABLE | SCENARIO | CUSTOM_BOM")

    model_config = {"extra": "ignore"}

class ReportResponse(BaseModel):
    """Response for /generate-report containing decision support report."""
    explanation: str
    estimated_impact: str
    recommended_action: str
    risk_score: float
    risk_breakdown: Dict[str, Any]
    mc_stats: Dict[str, Any]
    pcar: Dict[str, Any]  # Kept for backward compatibility (carries recommendation)
    pcar_metrics: Optional[Dict[str, Any]] = None  # Financial PCaR exposure metrics
    recommendation: Optional[Dict[str, Any]] = None  # Cost-adjusted decision directive
    metric_version: Optional[str] = "2.0.0"
    assumptions: Optional[Dict[str, Any]] = None
    risk_state: Optional[str] = None
    risk_state_label: Optional[str] = None
    requires_human_confirmation: Optional[bool] = None
    confirmed_alert_eligible: Optional[bool] = None
    pcar_attribution: Optional[Dict[str, Any]] = None
    report_url: str
    report_role: Optional[str] = None

@app.post("/api/v1/generate-report", response_model=ReportResponse)
async def generate_report_endpoint(
    req: ReportRequest,
    view: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_authenticated),
):
    """Generate role-specific executive decision support report running the full server-side pipeline."""
    user_roles = [str(r).strip().lower() for r in (current_user.get("roles") or [])]
    is_admin = "admin" in user_roles
    jwt_report_role = "analyst" if (is_admin or "analyst" in user_roles) else "officer"

    if view is not None and view.strip() != "":
        req_view = view.strip().lower()
        if req_view not in ("officer", "analyst"):
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported report view '{view}'. Supported views: officer, analyst.",
            )
        if not is_admin and req_view != jwt_report_role:
            raise HTTPException(
                status_code=403,
                detail=f"Unauthorized report view '{req_view}' for authenticated role '{jwt_report_role}'.",
            )
        effective_role = req_view
    else:
        effective_role = jwt_report_role
    # 1. Sanitize headline
    clean_headline, _ = sanitize_headline(req.headline)

    # 2. Extract signal
    engine_used = req.engine
    if req.engine == "slm" and SLM_AVAILABLE:
        try:
            signal = extract_signal(
                clean_headline,
                engine="slm",
            )
        except Exception as e:
            logger.warning(f"SLM inference failed: {e}. Falling back to fast.")
            signal = (
                extract_signal_fast(clean_headline)
                if extract_signal_fast
                else _fallback_signal(clean_headline)
            )
            engine_used = "fast (fallback)"
    elif extract_signal_fast:
        signal = extract_signal_fast(clean_headline)
        engine_used = "fast"
    else:
        signal = _fallback_signal(clean_headline)
        engine_used = "fallback"

    # 3. GraphRAG grounding
    grounding = ground_entities(signal)

    # 4. Deterministic risk scoring
    risk_result = calculate_deterministic_risk_score(signal)
    risk_score = risk_result.get("risk_score", 0.5)

    risk_label = classify_risk_band(risk_score)

    # 5. Monte Carlo simulation
    probabilities = simulate_causal_impact(signal)
    samples = req.mc_samples if req.mc_samples else 10000
    mc_result = run_monte_carlo(probabilities, n_samples=samples)

    # 6. PCaR calculation for selected OEM
    macro_pcar = calculate_pcar(
        mc_result,
        company_name="Entire Indian Automotive Industry",
        calculation_mode=req.calculation_mode,
    )
    company = req.oem if req.oem else "Maruti Suzuki"
    if company in ("Macro (aggregate)", "Entire Indian Automotive Industry"):
        pcar_metrics = _sanitize_pcar(macro_pcar)
    else:
        try:
            company_pcar = calculate_pcar_by_company(company, macro_pcar)
            pcar_metrics = _sanitize_pcar(company_pcar)
        except (ValueError, KeyError):
            pcar_metrics = _sanitize_pcar(
                calculate_pcar(mc_result, company_name=company, calculation_mode=req.calculation_mode)
            )

    prov_entry = _verify_trusted_provenance(req.trusted_provenance_id, clean_headline)
    trust_info = _enforce_evidence_trust_boundary(risk_result, prov_entry, grounding, risk_score)
    risk_state = trust_info["risk_state"]

    baseline_pcar = _compute_baseline_pcar(
        company_name=company,
        n_samples=samples,
        random_seed=42,
        calculation_mode=req.calculation_mode,
    )
    pcar_attribution = compute_pcar_attribution(pcar_metrics, baseline_pcar, risk_state=risk_state)

    ev_quality = _compute_evidence_quality(trust_info, prov_entry, grounding, pcar_metrics)

    G_health = get_grounding_graph()
    graph_ok = verify_graph_integrity(G_health)
    pipeline_result = {
        "headline": clean_headline,
        "engine_used": engine_used,
        "target_oem": company,
        "signal": signal,
        "grounding": grounding,
        "risk_result": risk_result,
        "risk_score": risk_score,
        "risk_label": risk_label,
        "risk_state": risk_state,
        "risk_state_label": trust_info["risk_state_label"],
        "event_verification_status": ev_quality["event_verification_status"],
        "evidence_confidence": ev_quality["evidence_confidence"],
        "evidence_confidence_reason": ev_quality["evidence_confidence_reason"],
        "data_completeness": ev_quality["data_completeness"],
        "assumption_dependency": ev_quality["assumption_dependency"],
        "requires_human_confirmation": trust_info["requires_human_confirmation"],
        "confirmed_alert_eligible": trust_info["confirmed_alert_eligible"],
        "mc_result": mc_result,
        "pcar_metrics": pcar_metrics,
        "pcar_attribution": pcar_attribution,
        "tradestat_summary": compute_tradestat_analytics(),
        "automotive_end_use_summary": _safe_automotive_end_use_summary(),
        "access_context": {
            "username": str(current_user.get("username") or "authenticated_user"),
            "roles": user_roles,
            "report_role": effective_role,
        },
        "system_health": {
            "api_version": "2.0.0",
            "graph_hash": "31f67108669b9208" if graph_ok else "INTEGRITY_MISMATCH",
            "graph_nodes": G_health.number_of_nodes(),
            "graph_edges": G_health.number_of_edges(),
        },
    }

    report = generate_report(pipeline_result, role=effective_role)
    report_data = report.get("data") or {}
    return ReportResponse(
        **report,
        risk_state=report_data.get("risk", {}).get("risk_state", risk_state),
        risk_state_label=report_data.get("risk", {}).get("risk_state_label"),
        requires_human_confirmation=report_data.get("risk", {}).get("requires_human_confirmation"),
        confirmed_alert_eligible=report_data.get("risk", {}).get("confirmed_alert_eligible"),
        pcar_attribution=report_data.get("pcar", {}).get("pcar_attribution") or pcar_attribution,
    )



# ── TRADESTAT Official Indian Import Intelligence Endpoints ─────────

def _validate_hs_param(hs_code: Optional[str]) -> Optional[str]:
    if hs_code is None or hs_code == "":
        return None
    clean = str(hs_code).strip()
    if clean not in TARGET_HS_CODES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported hs_code '{clean}'. Supported codes: {list(TARGET_HS_CODES)}.",
        )
    return clean


@app.get("/api/v1/tradestat/summary", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_summary(hs_code: Optional[str] = None, financial_year: Optional[str] = None):
    code = _validate_hs_param(hs_code)
    return compute_tradestat_analytics(hs_code=code, financial_year=financial_year)


@app.get("/api/v1/tradestat/annual", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_annual(hs_code: Optional[str] = None):
    code = _validate_hs_param(hs_code)
    rows = load_annual_imports(validated_only=True)
    if code:
        rows = [r for r in rows if r.get("hs_code") == code]
    return {"source": "TRADESTAT_EIDB", "count": len(rows), "records": rows}


@app.get("/api/v1/tradestat/monthly", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_monthly():
    return load_monthly_imports()


@app.get("/api/v1/tradestat/country", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_country(hs_code: Optional[str] = None):
    code = _validate_hs_param(hs_code)
    rows = load_annual_country_imports(validated_only=True)
    if code:
        rows = [r for r in rows if r.get("hs_code") == code]
    return {"source": "TRADESTAT_EIDB", "country_focus": "China (CHINA P RP)", "count": len(rows), "records": rows}


@app.get("/api/v1/tradestat/validation", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_validation():
    return {
        "validation_summary": load_validation_summary(),
        "reconciliation_report": load_reconciliation_report(),
        "workbook_inventory": load_tradestat_inventory(),
    }


@app.get("/api/v1/tradestat/hs-breakdown", tags=["TRADESTAT"], dependencies=[Depends(require_authenticated)])
async def get_tradestat_hs_breakdown():
    return get_hs_breakdown()


def _safe_automotive_end_use_summary() -> Optional[Dict[str, Any]]:
    try:
        return get_automotive_end_use_summary()
    except FileNotFoundError:
        return None


@app.get("/api/v1/tradestat/automotive-end-use/summary", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def get_auto_end_use_summary_endpoint():
    try:
        return get_automotive_end_use_summary()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/tradestat/automotive-end-use/annual", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def get_auto_end_use_annual_endpoint(hs_code: Optional[str] = None, financial_year: Optional[str] = None):
    try:
        return get_automotive_end_use_annual(hs_code=hs_code, financial_year=financial_year)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/tradestat/automotive-end-use/benchmarks", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def get_auto_end_use_benchmarks_endpoint():
    try:
        return get_automotive_end_use_benchmarks()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/tradestat/automotive-end-use/sources", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def get_auto_end_use_sources_endpoint():
    try:
        return get_automotive_end_use_sources()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/tradestat/automotive-end-use/validation", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def get_auto_end_use_validation_endpoint():
    try:
        return get_automotive_end_use_validation()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/tradestat/automotive-end-use/export", tags=["TRADESTAT", "Automotive End-Use"], dependencies=[Depends(require_authenticated)])
async def export_auto_end_use_endpoint(format: str = "json", dataset: str = "feed"):
    try:
        exported = export_automotive_end_use_dataset(fmt=format, dataset=dataset)
        return Response(
            content=exported["content"],
            media_type=exported["content_type"],
            headers={"Content-Disposition": f'attachment; filename="{exported["filename"]}"'},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/trade/exposure", tags=["TRADESTAT", "Trade Intelligence"], dependencies=[Depends(require_authenticated)])
async def get_reconciled_trade_exposure_endpoint(hs_code: str = "8542", financial_year: Optional[str] = None):
    """
    Returns reconciled TradeStat (primary India INR Crore FY) and UN Comtrade (CY partner
    cross-reference) exposure for HS 8112, HS 8541, or HS 8542 independently without BOM.
    """
    from src.oem_probabilistic_pcar import get_reconciled_hs_trade_exposure
    code = _validate_hs_param(hs_code) or "8542"
    return get_reconciled_hs_trade_exposure(hs_code=code, financial_year=financial_year)


@app.get("/api/v1/pcar/oem-estimates", tags=["Procurement Cost-at-Risk"], dependencies=[Depends(require_authenticated)])
async def get_oem_probabilistic_estimates_endpoint(
    hs_code: str = "8542",
    duration_days: int = 14,
    severity_score: float = 0.65,
):
    """
    Returns probabilistic OEM-level financial exposure, Mean Loss, and 95% PCaR
    for Maruti Suzuki, Tata Motors, Hyundai India, and Mahindra using public trade
    and operational data without requiring confidential BOM.
    """
    from src.oem_probabilistic_pcar import estimate_all_oems_probabilistic_pcar
    code = _validate_hs_param(hs_code) or "8542"
    return estimate_all_oems_probabilistic_pcar(
        hs_code=code,
        disruption_duration_days=duration_days,
        severity_score=severity_score,
    )


# ── Auth token endpoint ──────────────────────────────────────────
from fastapi.security import OAuth2PasswordRequestForm

class TokenResponse(BaseModel):
    access_token: str
    token_type: str

@app.post("/api/v1/token", response_model=TokenResponse, tags=["Auth"])
async def login(form_data: OAuth2PasswordRequestForm = Depends()):
    """
    Obtain a JWT Bearer token with user roles.
    Default credentials (dev mode):
      - admin / changeme (roles: admin, officer, analyst)
      - officer / officerpass (roles: officer)
      - analyst / analystpass (roles: analyst)
    """
    user = authenticate_user(form_data.username, form_data.password)
    if not user:
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    token = create_access_token(data={"sub": user["username"], "roles": user.get("roles", [])})
    return TokenResponse(access_token=token, token_type="bearer")


# ── Currency conversion helper ───────────────────────────────────
CURRENCY_RATES = {
    "INR": 1.0,
    "USD": 1.0 / USD_INR_RATE,
    "EUR": 1.0 / (USD_INR_RATE * 1.08),  # approximate EUR/INR via USD/EUR 1.08
}

@app.get("/api/v1/currencies", tags=["Utilities"], dependencies=[Depends(require_authenticated)])
async def get_supported_currencies():
    """Returns supported output currencies for PCaR and their INR conversion rates."""
    return {"supported": list(CURRENCY_RATES.keys()), "base": "INR"}


@app.get("/api/v1/backtest/siam", tags=["Model Validation"], dependencies=[Depends(require_analyst)])
async def get_siam_backtest():
    """
    Returns dynamically computed SIAM 2021 historical benchmark backtest results.
    Loads from precomputed data/siam_backtest_results.json or computes on the fly if missing.
    """
    results_path = _PROJECT_ROOT / "data" / "siam_backtest_results.json"
    if results_path.exists():
        try:
            with open(results_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read {results_path}: {e}")

    try:
        from scripts.run_siam_backtest import run_siam_backtest
        return run_siam_backtest(seed=42, n_samples=10000)
    except Exception as e:
        logger.error(f"Failed to compute SIAM backtest on the fly: {e}")
        raise HTTPException(status_code=500, detail=f"SIAM backtest computation failed: {str(e)}")


# ── Live Web Scraping Endpoints ──────────────────────────────────
@app.get("/api/v1/live-news", tags=["News Ingestion"], dependencies=[Depends(require_authenticated)])
@app.get("/api/v1/scrape-news", tags=["News Ingestion"], dependencies=[Depends(require_authenticated)])
async def get_live_news_endpoint(max_total: int = 6):
    """
    Live web scraping endpoint:
    Scrapes real-time supply chain disruption news from Google News RSS & GDELT 2.0,
    evaluates disruption scores, and returns structured headlines for UI ingestion.
    """
    try:
        from src.news_scraper import scrape_live_supply_chain_news
        res = scrape_live_supply_chain_news(max_total=max_total)
        for art in res.get("articles") or []:
            if art.get("source_metadata_validated") and art.get("title"):
                art["trusted_provenance_id"] = register_trusted_article_record(
                    title=art["title"],
                    source_type="server_ingested_rss_gdelt",
                    publisher=str(art.get("publisher") or ""),
                    published_at=str(art.get("published_at") or ""),
                )
        return res
    except Exception as e:
        logger.error(f"Live news scrape failed: {e}")
        raise HTTPException(status_code=500, detail=f"Live news scrape failed: {str(e)}")



# ════════════════════════════════════════════════════════════════
# HELPERS
# ════════════════════════════════════════════════════════════════

_SENT_ALERT_KEYS: set = set()
_VALIDATED_SIGNAL_REGISTRY: Dict[str, Dict[str, Any]] = {}
_TRUSTED_PROVENANCE_REGISTRY: Dict[str, Dict[str, Any]] = {}
_MAX_VALIDATED_SIGNALS = 500
_TOKEN_TTL_SECONDS = 900
_PROVENANCE_TTL_SECONDS = 1800


def _headline_sha256(title: str) -> str:
    return hashlib.sha256(title.strip().lower().encode("utf-8")).hexdigest()


def _event_fingerprint(headline: str, disruption_type: str = "", component: str = "") -> str:
    return hashlib.sha256(
        f"{headline.strip().lower()}|{disruption_type.strip().lower()}|{component.strip().lower()}".encode("utf-8")
    ).hexdigest()


def _bom_fingerprint(bom_components: Optional[List[Dict[str, Any]]]) -> str:
    if not bom_components:
        return "default_comtrade_hs8542"
    canonical = sorted(
        (
            str(c.get("component_name", "")).strip().lower(),
            str(c.get("hs_code", "")).strip(),
            round(float(c.get("annual_spend_crore", 0.0)), 4),
        )
        for c in bom_components
    )
    return hashlib.sha256(json.dumps(canonical, separators=(",", ":")).encode("utf-8")).hexdigest()


def register_trusted_article_record(
    title: str,
    source_type: str,
    publisher: str = "",
    published_at: str = "",
    independently_corroborated: bool = False,
    confirmed_by: str = "",
    confirmation_timestamp: str = "",
    source_evidence: str = "",
    disruption_type: str = "",
    component: str = "",
) -> str:
    """Register a server-ingested or officer-confirmed article provenance record."""
    if len(_TRUSTED_PROVENANCE_REGISTRY) >= _MAX_VALIDATED_SIGNALS:
        oldest_key = next(iter(_TRUSTED_PROVENANCE_REGISTRY))
        _TRUSTED_PROVENANCE_REGISTRY.pop(oldest_key, None)
    prov_id = secrets.token_urlsafe(16)
    _TRUSTED_PROVENANCE_REGISTRY[prov_id] = {
        "headline_hash": _headline_sha256(title),
        "event_fingerprint": _event_fingerprint(title, disruption_type, component),
        "source_type": source_type,
        "publisher": publisher,
        "published_at": published_at,
        "independently_corroborated": bool(independently_corroborated),
        "confirmed_by": confirmed_by,
        "confirmation_timestamp": confirmation_timestamp,
        "source_evidence": source_evidence,
        "expires_at": time.time() + _PROVENANCE_TTL_SECONDS,
    }
    return prov_id


def _verify_trusted_provenance(prov_id: Optional[str], headline: str) -> Optional[Dict[str, Any]]:
    if not prov_id or not headline:
        return None
    entry = _TRUSTED_PROVENANCE_REGISTRY.get(prov_id)
    if not entry:
        return None
    if time.time() > float(entry.get("expires_at", 0.0)):
        return None
    if entry.get("headline_hash") != _headline_sha256(headline):
        return None
    return entry


def _enforce_evidence_trust_boundary(
    risk_result: Dict[str, Any],
    prov_entry: Optional[Dict[str, Any]],
    grounding: Dict[str, Any],
    risk_score: float,
) -> Dict[str, Any]:
    """
    Fail-closed evidence trust gate:
    RSS/GDELT ingestion or caller-supplied text alone NEVER establishes confirmed_observed_disruption.
    Requires human_officer_confirmed OR independently_corroborated=True, plus observed adverse in-scope grounding.
    """
    raw_state = risk_result.get("risk_state", "potential_scenario")
    has_trusted_confirmation = bool(
        prov_entry is not None
        and (
            prov_entry.get("source_type") == "human_officer_confirmed"
            or prov_entry.get("independently_corroborated") is True
        )
    )
    verified_entities = int((grounding.get("summary") or {}).get("verified_count", 0))

    if (
        raw_state == "confirmed_observed_disruption"
        and has_trusted_confirmation
        and bool(risk_result.get("confirmed_disruption_count_eligible"))
        and risk_result.get("event_polarity") == "adverse"
        and risk_result.get("occurrence_type") == "observed"
        and not risk_result.get("outside_counterverse_scope")
        and not risk_result.get("requires_human_confirmation")
        and verified_entities >= 1
        and risk_score > 0.0
    ):
        return {
            "risk_state": "confirmed_observed_disruption",
            "risk_state_label": "Confirmed Observed Disruption",
            "event_verification_status": "CONFIRMED",
            "confirmed_alert_eligible": True,
            "confirmed_disruption_count_eligible": True,
            "requires_human_confirmation": False,
            "confirmation_eligible": True,
        }

    if raw_state == "suppressed_signal":
        return {
            "risk_state": "suppressed_signal",
            "risk_state_label": risk_result.get("risk_state_label", "Suppressed Signal (Non-Disruptive / Out-of-Scope / Unverified)"),
            "event_verification_status": "REJECTED",
            "confirmed_alert_eligible": False,
            "confirmed_disruption_count_eligible": False,
            "requires_human_confirmation": bool(risk_result.get("requires_human_confirmation", False)),
            "confirmation_eligible": False,
        }

    # Fail closed: uncorroborated RSS/GDELT or caller-supplied text cannot become confirmed
    if raw_state == "confirmed_observed_disruption":
        label = (
            "Unconfirmed RSS/GDELT Signal (Human Officer Confirmation Required)"
            if prov_entry and prov_entry.get("source_type") == "server_ingested_rss_gdelt"
            else "Potential / Unconfirmed Scenario (Human Confirmation Required)"
        )
        return {
            "risk_state": "potential_scenario",
            "risk_state_label": label,
            "event_verification_status": "UNVERIFIED",
            "confirmed_alert_eligible": False,
            "confirmed_disruption_count_eligible": False,
            "requires_human_confirmation": True,
            "confirmation_eligible": False,
        }

    return {
        "risk_state": "potential_scenario",
        "risk_state_label": risk_result.get("risk_state_label", "Potential / Unconfirmed Scenario (Human Confirmation Required)"),
        "event_verification_status": "POTENTIAL",
        "confirmed_alert_eligible": False,
        "confirmed_disruption_count_eligible": False,
        "requires_human_confirmation": True,
        "confirmation_eligible": False,
    }


def _compute_evidence_quality(
    trust_info: Dict[str, Any],
    prov_entry: Optional[Dict[str, Any]],
    grounding: Dict[str, Any],
    pcar_metrics: Optional[Dict[str, Any]],
) -> Dict[str, str]:
    """
    Separate Evidence Confidence, Data Completeness, and Assumption Dependency
    from deterministic risk severity (HIGH risk score != HIGH evidence confidence).
    """
    ev_status = str(trust_info.get("event_verification_status") or "UNVERIFIED").upper()
    verified_entities = int((grounding.get("summary") or {}).get("verified_count", 0))
    corroborated = bool(prov_entry and prov_entry.get("independently_corroborated"))
    human_confirmed = bool(prov_entry and prov_entry.get("source_type") == "human_officer_confirmed")
    pcar_mode = (pcar_metrics or {}).get("pcar_mode", "UNAVAILABLE")

    if ev_status == "CONFIRMED" and corroborated and pcar_mode == "CUSTOM_BOM":
        ev_conf = "HIGH"
        reason = "Confirmed & corroborated event with verified grounding and Custom BOM procurement inputs."
    elif ev_status == "CONFIRMED" and (corroborated or human_confirmed):
        ev_conf = "MODERATE"
        reason = "Event confirmed/corroborated, but OEM-specific procurement BOM data is unavailable (macro/heuristic only)."
    elif ev_status in ("POTENTIAL", "UNVERIFIED") and prov_entry is not None and verified_entities >= 1:
        ev_conf = "LOW_TO_MODERATE"
        reason = "Source metadata & graph grounding present, but event lacks independent corroboration or human officer confirmation."
    else:
        ev_conf = "LOW"
        reason = "Uncorroborated text/signal without independent source verification or OEM procurement evidence."

    if pcar_mode == "CUSTOM_BOM":
        data_comp = "COMPLETE_WITH_BOM"
    elif verified_entities >= 1:
        data_comp = "PARTIAL_MACRO_ONLY"
    else:
        data_comp = "UNVERIFIED_TEXT_ONLY"

    return {
        "event_verification_status": ev_status,
        "evidence_confidence": ev_conf,
        "evidence_confidence_reason": reason,
        "data_completeness": data_comp,
        "assumption_dependency": "HIGH_TIER_LOOKUP_AND_HEURISTIC_DR",
    }


def _register_validated_signal(
    risk_score: float,
    risk_state: str,
    headline: str = "",
    disruption_type: str = "",
    component: str = "",
    bound_company: str = "Entire Indian Automotive Industry",
    mc_samples: int = 10000,
    random_seed: int = 42,
    custom_baseline_crore: Optional[float] = None,
    baseline_output_value_crore: Optional[float] = None,
    bom_components: Optional[List[Dict[str, Any]]] = None,
    confirmed_by: str = "",
    confirmation_timestamp: str = "",
    provenance_source_type: str = "",
) -> str:
    """Register a server-validated confirmed disruption signal bound to event, company, BOM, and parameters."""
    if len(_VALIDATED_SIGNAL_REGISTRY) >= _MAX_VALIDATED_SIGNALS:
        oldest_key = next(iter(_VALIDATED_SIGNAL_REGISTRY))
        _VALIDATED_SIGNAL_REGISTRY.pop(oldest_key, None)
    sig_id = secrets.token_urlsafe(16)
    _VALIDATED_SIGNAL_REGISTRY[sig_id] = {
        "risk_score": risk_score,
        "risk_state": risk_state,
        "event_fingerprint": _event_fingerprint(headline, disruption_type, component),
        "headline": headline,
        "disruption_type": disruption_type,
        "component": component,
        "bom_fingerprint": _bom_fingerprint(bom_components),
        "bound_company": bound_company,
        "mc_samples": int(mc_samples),
        "random_seed": int(random_seed),
        "custom_baseline_crore": custom_baseline_crore,
        "baseline_output_value_crore": baseline_output_value_crore,
        "confirmed_by": confirmed_by,
        "confirmation_timestamp": confirmation_timestamp,
        "provenance_source_type": provenance_source_type,
        "expires_at": time.time() + _TOKEN_TTL_SECONDS,
        "consumed": False,
    }
    return sig_id


def _compute_baseline_pcar(
    company_name: str = "Entire Indian Automotive Industry",
    n_samples: int = 10000,
    random_seed: int = 42,
    baseline_revenue_crore: Optional[float] = None,
    baseline_output_value_crore: Optional[float] = None,
    calculation_mode: Optional[str] = None,
) -> dict:
    """Compute the LOW-state baseline PCaR floor for attribution comparison."""
    base_probs = simulate_causal_impact({"is_disruption": False, "severity": 0, "duration_days": 0})
    base_mc = run_monte_carlo(base_probs, n_samples=n_samples, random_seed=random_seed)
    rev = baseline_revenue_crore or SOURCED_HS8542_BASELINE_CRORE
    if company_name in ("Entire Indian Automotive Industry", "Macro (aggregate)"):
        return calculate_pcar(
            base_mc,
            baseline_revenue_crore=rev,
            company_name="Entire Indian Automotive Industry",
            baseline_output_value_crore=baseline_output_value_crore,
            random_seed=random_seed,
            calculation_mode=calculation_mode,
        )
    macro_base = calculate_pcar(
        base_mc,
        baseline_revenue_crore=rev,
        company_name="Entire Indian Automotive Industry",
        baseline_output_value_crore=baseline_output_value_crore,
        random_seed=random_seed,
        calculation_mode=calculation_mode,
    )
    try:
        return calculate_pcar_by_company(company_name, macro_base)
    except (ValueError, KeyError):
        return calculate_pcar(
            base_mc,
            baseline_revenue_crore=rev,
            company_name=company_name,
            baseline_output_value_crore=baseline_output_value_crore,
            random_seed=random_seed,
            calculation_mode=calculation_mode,
        )


def _dispatch_high_risk_alert(
    headline: str,
    risk_score: float,
    risk_label: str,
    company: str,
    pcar_mean_crore: float,
    confirmed_alert_eligible: bool = True,
) -> None:
    """Opt-in, non-blocking Slack/Teams alert for CONFIRMED HIGH risk observed disruptions."""
    if not confirmed_alert_eligible:
        return
    if os.getenv("COUNTERVERSE_ALERTS_ENABLED", "false").lower() not in ("true", "1", "yes"):
        return
    if risk_score < RISK_THRESHOLD_HIGH:
        return
    dedup_key = f"{company}:{headline[:120]}"
    if dedup_key in _SENT_ALERT_KEYS:
        return
    _SENT_ALERT_KEYS.add(dedup_key)
    msg = (
        f"HIGH RISK ({risk_score:.3f} / {risk_label}) for {company}: "
        f"'{headline[:100]}' | Mean PCaR: Rs {pcar_mean_crore:.2f} Cr"
    )
    try:
        alert_slack(msg, level="critical")
        alert_teams(msg, level="critical")
    except Exception as exc:
        logger.warning(f"Optional alert dispatch failed (non-blocking): {exc}")


def _fallback_signal(
    headline: str,
    severity_pct_override: Optional[int] = None,
    duration_days_override: Optional[int] = None,
) -> dict:
    """Minimal signal when no SLM or heuristic is available."""
    return {
        "event_type": "supply_disruption",
        "severity": 3,
        "severity_pct": severity_pct_override if severity_pct_override is not None else 75,
        "duration_days": duration_days_override if duration_days_override is not None else 30,
        "recovery_time_days": 30,
        "affected_regions": [],
        "component": "Integrated Circuits",
        "impacted_industries": ["Automotive", "Semiconductors"],
        "companies": [],
        "headline": headline,
        "engine": "api_fallback",
    }


def _sanitize_pcar(pcar: dict) -> dict:
    """Remove internal sample arrays from PCaR results for JSON serialization."""
    return {k: v for k, v in pcar.items() if not k.startswith("_")}


def _safe_dict(d: Any) -> dict:
    """Ensure dict output even for non-dict returns."""
    if isinstance(d, dict):
        return {k: v for k, v in d.items() if not hasattr(v, '__array__') or isinstance(v, (int, float, str, bool, list))}
    return {"raw": str(d)}


# ════════════════════════════════════════════════════════════════
# DECISION MODE QUEUE AND ACTIONS STORE (Phase 6)
# ════════════════════════════════════════════════════════════════

_DECISION_QUEUE_FILE = _PROJECT_ROOT / "data" / "decision_queue.json"

def _load_decision_queue() -> List[Dict[str, Any]]:
    if not _DECISION_QUEUE_FILE.exists():
        return []
    try:
        with open(_DECISION_QUEUE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"Error loading decision queue: {e}")
        return []

def _save_decision_queue(queue: List[Dict[str, Any]]) -> None:
    _DECISION_QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(_DECISION_QUEUE_FILE, "w", encoding="utf-8") as f:
        json.dump(queue, f, indent=2, ensure_ascii=False)


@app.get("/api/v1/decision/events", tags=["Decision Mode"], dependencies=[Depends(require_authenticated)])
async def get_decision_events():
    """
    Returns the ranked decision event queue for procurement and supply-chain officers.
    Includes human-in-the-loop authorization policy, risk bands, exposure ranges, and audit trails.
    """
    queue = _load_decision_queue()
    return {
        "success": True,
        "policy": "Never auto-execute purchases or supplier changes; recommendations require human officer approval.",
        "total_events": len(queue),
        "events": queue,
    }


@app.post("/api/v1/decision/action", response_model=DecisionActionResponse, tags=["Decision Mode"], dependencies=[Depends(require_officer)])
async def record_decision_action(req: DecisionActionRequest):
    """
    Executes a procurement officer workflow action on a queued disruption event:
    - acknowledge: Officer confirms receipt and triage of threat
    - assign: Delegates event to a specialist desk or officer
    - comment: Adds operational annotations or supplier communications
    - resolve: Final sign-off and approval of mitigation plan
    All actions are timestamped and appended to the persistent audit log.
    """
    queue = _load_decision_queue()
    target_event = None
    for evt in queue:
        if evt.get("id") == req.event_id:
            target_event = evt
            break

    if not target_event:
        raise HTTPException(status_code=404, detail=f"Event '{req.event_id}' not found in decision queue.")

    now_utc = datetime.now(timezone.utc).isoformat()
    action_type = req.action.lower().strip()

    if "audit_trail" not in target_event:
        target_event["audit_trail"] = []

    if action_type == "acknowledge":
        target_event["status"] = "ACKNOWLEDGED"
        msg = f"Event {req.event_id} acknowledged by {req.officer}."
    elif action_type == "assign":
        target_event["assigned_to"] = req.officer
        target_event["status"] = "IN_REVIEW"
        msg = f"Event {req.event_id} assigned to {req.officer}."
    elif action_type == "comment":
        msg = f"Comment added to {req.event_id} by {req.officer}."
    elif action_type == "resolve":
        target_event["status"] = "RESOLVED"
        msg = f"Event {req.event_id} approved and resolved by {req.officer}."
    else:
        raise HTTPException(status_code=400, detail=f"Invalid action '{req.action}'. Supported: acknowledge, assign, comment, resolve.")

    target_event["audit_trail"].append({
        "action": action_type,
        "actor": req.officer,
        "timestamp": now_utc,
        "notes": req.notes or msg,
    })

    _save_decision_queue(queue)

    return DecisionActionResponse(
        success=True,
        event_id=req.event_id,
        status=target_event["status"],
        assigned_to=target_event.get("assigned_to"),
        audit_trail=target_event["audit_trail"],
        message=msg,
    )

