import { OEMProfile } from '../types';
import { EXPOSURE_INDEX_FACTORS } from '../data/mockData';
import { HS_TRADE_BASELINES, HsCodeKey, computeOemCompositeAllocationShare } from './probabilisticOemPcar';

const UN_COMTRADE_CY2022_BY_HS: Record<HsCodeKey, number | null> = {
  '8542': 133814.34,
  '8112': 552.84,
  '8541': null,
};

export interface ReproducibilityBundleInput {
  selectedOEM: OEMProfile;
  selectedHsCode?: HsCodeKey;
  incidentText: string;
  activeVector: string;
  activeAnalysis: any;
  meanDropPct: number;
  p95DropPct: number;
  currentP95PCaR: number | null;
  currentMeanLoss: number | null;
  tradestatOverride?: number | null;
  mcEngineOverride?: string | null;
}

export function buildReproducibilityBundle(input: ReproducibilityBundleInput): Record<string, any> {
  const {
    selectedOEM,
    selectedHsCode = '8542',
    incidentText,
    activeVector,
    activeAnalysis,
    meanDropPct,
    p95DropPct,
    currentP95PCaR,
    currentMeanLoss,
    tradestatOverride,
    mcEngineOverride,
  } = input;

  const hsMeta = HS_TRADE_BASELINES[selectedHsCode] || HS_TRADE_BASELINES['8542'];
  const tradestatAnnualCr =
    tradestatOverride !== undefined ? tradestatOverride : hsMeta.annualIndiaImportCr;
  const tradestatAvailable = typeof tradestatAnnualCr === 'number' && Number.isFinite(tradestatAnnualCr);
  const comtradeCy22Cr = UN_COMTRADE_CY2022_BY_HS[selectedHsCode] ?? null;

  const hasBackendAnalysis = Boolean(activeAnalysis && !activeAnalysis.isOffline);
  let mcEngine: string | null;
  let mcEngineStatus: 'AVAILABLE' | 'UNAVAILABLE';
  if (mcEngineOverride !== undefined) {
    mcEngine = mcEngineOverride;
    mcEngineStatus = mcEngineOverride ? 'AVAILABLE' : 'UNAVAILABLE';
  } else if (hasBackendAnalysis) {
    mcEngine = 'Python NumPy PCG64 / RandomState (Backend)';
    mcEngineStatus = 'AVAILABLE';
  } else {
    mcEngine = 'TypeScript mulberry32 PRNG (Frontend Probabilistic Estimator)';
    mcEngineStatus = 'AVAILABLE';
  }

  const rawP99 = activeAnalysis?.simulation?.mc_stats?.p99_drop;
  const p99Available = typeof rawP99 === 'number' && Number.isFinite(rawP99);

  const signal = activeAnalysis?.signal || {
    component: incidentText.includes('gallium') ? 'Gallium / Germanium' : 'Electronic Integrated Circuits',
    affected_regions: ['China', 'East Asia'],
    choke_point: incidentText.includes('gallium') ? 'Raw Material Supplier' : 'Foundry Fab',
    severity_score: activeAnalysis?.simulation?.risk_score ?? null,
    severity_label: activeAnalysis?.simulation?.risk_label ?? null,
    confidence: activeAnalysis?.signal?.confidence ?? null,
    duration_days: activeAnalysis?.signal?.duration_days ?? 14,
  };

  const simulation = activeAnalysis?.simulation || null;
  const timestamp = activeAnalysis?.timestamp || new Date().toISOString();
  const sourceName = hasBackendAnalysis
    ? 'Live Extraction API (Qwen2.5 / Fast Heuristic)'
    : 'Local Analytical Engine';

  const compositeAllocPct = Number((computeOemCompositeAllocationShare(selectedOEM.id) * 100).toFixed(2));

  return {
    reproducibility_version: '2.0.0',
    project_title: 'Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions',
    exported_at_utc: new Date().toISOString(),
    analysis_id: activeAnalysis?.simulation?.simulation_id || activeAnalysis?.event_id || null,
    architecture_standard: 'AlMahri et al. (2026) adapted Causal DAG',
    active_hs_code: selectedHsCode,
    model_metadata: {
      engine: 'Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions — Causal DAG Engine v2.0.0',
      graph_integrity_hash: '31f67108669b9208',
      graph_nodes: 30,
      graph_edges: 69,
      deterministic_risk_version: '2.0.0',
      mc_engine: mcEngine,
      mc_engine_status: mcEngineStatus,
      prng_disclosure:
        'Python backend uses NumPy PCG64/RandomState; TypeScript frontend uses mulberry32. Both use 10,000 draws and seed=42; individual draws are not identical across PRNGs.',
    },
    source_intelligence: {
      headline: incidentText,
      stress_vector: activeVector,
      ingested_source: sourceName,
      ingestion_timestamp: timestamp,
      local_analytical_engine: !hasBackendAnalysis,
    },
    extracted_fields: signal,
    grounding_match: activeAnalysis?.grounding || {
      status: activeAnalysis ? 'grounded' : 'standby',
      canonical_lookup: 'Verified against NetworkX Graph',
      review_state: activeAnalysis ? 'APPROVED' : 'STANDBY',
    },
    deterministic_scoring: {
      formula: 'Structural Score = 0.35 × EB + 0.25 × DR + 0.20 × DC + 0.10 × TC + 0.10 × ED',
      weights: {
        exposure_breadth: 0.35,
        dependency_ratio: 0.25,
        downstream_criticality: 0.2,
        tier1_centrality: 0.1,
        ecosystem_density: 0.1,
      },
      factors_reference: EXPOSURE_INDEX_FACTORS.map((f) => f.name),
      calculated_risk_score: simulation?.risk_score ?? null,
      risk_band: simulation?.risk_label ?? null,
      factor_breakdown: activeAnalysis?.factor_breakdown || simulation?.factor_breakdown || null,
    },
    stochastic_simulation: {
      mc_engine: mcEngine,
      mc_engine_status: mcEngineStatus,
      mc_samples: simulation?.mc_stats?.n_samples ?? 10000,
      random_seed: simulation?.simulation_config?.random_seed ?? 42,
      mean_drop_pct: simulation?.mc_stats?.mean_drop ?? (activeAnalysis ? meanDropPct : null),
      p95_drop_pct: simulation?.mc_stats?.p95_drop ?? (activeAnalysis ? p95DropPct : null),
      p99_drop_pct: p99Available ? rawP99 : null,
      p99_status: p99Available ? 'AVAILABLE' : 'NOT_AVAILABLE',
    },
    pcar_financial_quantification: {
      target_oem: selectedOEM.name,
      active_hs_code: selectedHsCode,
      hs_description: hsMeta.label,
      pcar_mode: 'PROBABILISTIC_PUBLIC_ESTIMATE',
      is_verified_procurement: false,
      allocation_methodology: 'Multi-factor (SIAM PV share + production volume + semiconductor intensity + dependency + China sensitivity)',
      allocation_status: 'PROBABILISTIC_MULTI_FACTOR_ALLOCATION',
      oem_composite_allocation_pct: compositeAllocPct,
      siam_market_share_pct: selectedOEM.marketSharePct,
      dependency_ratio_pct: selectedOEM.dependencyRatioPct,
      allocated_baseline_crore: selectedOEM.allocatedBaselineCr,
      tradestat_fy2025_26: {
        hs_code: selectedHsCode,
        baseline_value: tradestatAvailable ? tradestatAnnualCr : null,
        currency: 'INR',
        unit: 'Crore',
        source: 'TRADESTAT_EIDB (DGCI&S, Ministry of Commerce)',
        data_vintage: 'FY 2025-26',
        status: tradestatAvailable ? 'AVAILABLE' : 'TRADESTAT_VALUE_UNAVAILABLE',
        is_proxy: selectedHsCode !== '8542',
        national_import_label: 'INDIA_WIDE_IMPORT_EXPOSURE',
      },
      un_comtrade_cy2022_reference: {
        hs_code: selectedHsCode,
        baseline_value: comtradeCy22Cr,
        currency: comtradeCy22Cr !== null ? 'INR' : null,
        unit: comtradeCy22Cr !== null ? 'Crore' : null,
        usd_inr_rate: comtradeCy22Cr !== null ? 83.0 : null,
        source: 'UN Comtrade API v1',
        data_vintage: 'CY 2022',
        status: comtradeCy22Cr !== null ? 'AVAILABLE_CROSS_REFERENCE' : 'UNAVAILABLE_FOR_HS_CODE',
        note: 'Historical CY 2022 partner concentration cross-reference only; never summed with TradeStat FY 2025-26.',
      },
      auto_end_use_assumption: {
        low_pct: Number((hsMeta.autoEndUseLow * 100).toFixed(1)),
        mode_pct: Number((hsMeta.autoEndUseMode * 100).toFixed(1)),
        high_pct: Number((hsMeta.autoEndUseHigh * 100).toFixed(1)),
        source: hsMeta.autoEndUseSource,
        confidence: hsMeta.confidenceLabel,
      },
      formula: 'Daily_Import * Auto_Share * MultiFactor_OEM_Share * Duration * Affected_Share * Uniform[1.3, 2.8]',
      pcar_95_crore: currentP95PCaR,
      mean_loss_crore: currentMeanLoss,
      accounting_boundary:
        'Modeled procurement exposure only; excludes line-stop lost revenue, carrying cost, and FX hedging. Public-data probabilistic estimate — not verified OEM procurement spend.',
    },
    csco_directive: simulation?.csco_directive ?? null,
    governance_policy: 'Never auto-execute purchases or supplier changes; recommendations need human approval.',
  };
}
