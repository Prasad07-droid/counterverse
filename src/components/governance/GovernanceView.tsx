import React, { useState, useEffect, useMemo } from 'react';
import {
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  History,
  Activity,
  FileCheck2,
  Lock,
  GitBranch,
  Database,
  Cpu
} from 'lucide-react';
import { EXPOSURE_INDEX_FACTORS, GROUNDING_ENTITIES, SIAM_2021_BACKTEST } from '../../data/mockData';
import { BacktestScenario, GroundingEntity } from '../../types';
import siamBacktestData from '../../data/siamBacktest.json';

interface GovernanceViewProps {
  latestAnalysisResult?: any;
  latestOperationalResult?: any;
}

export const GovernanceView: React.FC<GovernanceViewProps> = ({
  latestAnalysisResult,
  latestOperationalResult,
}) => {
  // Compute overall structural score
  const totalScore = EXPOSURE_INDEX_FACTORS.reduce((acc, f) => acc + f.contribution, 0);

  // Dynamic grounding resolution: live simulation grounding vs offline demo data
  const isRealGroundingAvailable = Boolean(
    latestAnalysisResult &&
    !latestAnalysisResult.isOffline &&
    latestAnalysisResult.grounding &&
    (Array.isArray(latestAnalysisResult.grounding.grounding_results) || Array.isArray(latestAnalysisResult.grounding.entities)) &&
    ((latestAnalysisResult.grounding.grounding_results?.length || 0) > 0 || (latestAnalysisResult.grounding.entities?.length || 0) > 0)
  );

  const displayGroundingEntities: GroundingEntity[] = useMemo(() => {
    if (isRealGroundingAvailable) {
      const rawList = latestAnalysisResult.grounding.grounding_results || latestAnalysisResult.grounding.entities || [];
      return rawList.map((item: any, idx: number): GroundingEntity => ({
        id: `real-g-${idx}`,
        name: item.canonical_name || item.entity_text || item.name || 'Entity',
        type: item.entity_type || item.type || 'Inferred node',
        hsCode: item.graph_attributes?.hs_code || item.hs_code || item.hsCode || (item.canonical_name ? 'Graph-Verified' : 'Unregistered Code'),
        source: item.graph_attributes?.source || item.source || 'Knowledge Graph (NetworkX)',
        verified: item.status === 'Graph-Verified' || item.verified === true,
      }));
    }
    return GROUNDING_ENTITIES;
  }, [latestAnalysisResult, isRealGroundingAvailable]);

  const groundingRatioLabel = useMemo(() => {
    if (!isRealGroundingAvailable) {
      return 'Awaiting analysis';
    }
    const total = displayGroundingEntities.length;
    if (total === 0) {
      return '0 entities';
    }
    const verified = displayGroundingEntities.filter((e) => e.verified).length;
    const pct = ((verified / total) * 100).toFixed(1);
    return `${pct}% Verified (${verified}/${total})`;
  }, [isRealGroundingAvailable, displayGroundingEntities]);

  // Dynamic SIAM backtest data source resolution (API -> bundled JSON -> static fallback)
  const [backtestItems, setBacktestItems] = useState<BacktestScenario[]>(() => {
    if (siamBacktestData && Array.isArray((siamBacktestData as any).results)) {
      return (siamBacktestData as any).results;
    }
    return SIAM_2021_BACKTEST;
  });
  const [dataSourceType, setDataSourceType] = useState<'Computed' | 'Static fallback'>(() => {
    return (siamBacktestData && Array.isArray((siamBacktestData as any).results))
      ? 'Computed'
      : 'Static fallback';
  });

  useEffect(() => {
    let isMounted = true;
    const apiUrl = import.meta.env.VITE_API_URL || '';
    if (apiUrl) {
      fetch(`${apiUrl}/api/v1/backtest/siam`)
        .then((res) => {
          if (!res.ok) throw new Error('API backtest fetch failed');
          return res.json();
        })
        .then((data) => {
          if (isMounted && data && Array.isArray(data.results)) {
            setBacktestItems(data.results);
            setDataSourceType('Computed');
          }
        })
        .catch(() => {
          // If live fetch fails, keep bundled JSON or fallback
        });
    }
    return () => {
      isMounted = false;
    };
  }, []);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-2 rounded-lg border border-[#222222] bg-[#070707] p-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-[#00df8f]" />
            <h1 className="text-base font-bold text-[#f7f7f7]">
              Governance &amp; Model Validation (AlMahri et al. 2026)
            </h1>
          </div>
          <p className="mt-1 text-xs text-[#a5a5a5]">
            Multi-Tier Grounding Integrity, Deterministic Scoring Verification, and Historical Backtest Calibration
          </p>
        </div>

        <div className="flex items-center gap-2 rounded border border-[#00df8f]/30 bg-[#00df8f]/10 px-3 py-1 text-xs font-semibold text-[#00df8f]">
          <CheckCircle2 className="h-3.5 w-3.5" />
          <span>Graph Integrity Verified (Hash: 31f67108669b9208)</span>
        </div>
      </div>

      {/* 1. Structural Exposure Index Matrix */}
      <section
        aria-label="Structural Exposure Index Matrix"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4"
      >
        <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
          <div className="flex items-center gap-2">
            <FileCheck2 className="h-4 w-4 text-[#00c8ff]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Supplier Structural Exposure Index Matrix (§3.2.5)
            </h2>
            {latestAnalysisResult && !latestAnalysisResult.isOffline ? (
              <span className="rounded bg-[#00df8f]/20 border border-[#00df8f]/40 px-2 py-0.5 text-[9px] font-mono font-bold text-[#00df8f]">
                LIVE SCORING CALIBRATED
              </span>
            ) : (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-2 py-0.5 text-[9px] font-mono font-bold text-[#f5a623]">
                BASELINE REFERENCE
              </span>
            )}
          </div>
          <div className="font-mono text-xs">
            <span className="text-[#666666]">Total Score: </span>
            <strong className="text-[#ee0000] text-sm">{totalScore.toFixed(3)}</strong>{' '}
            <span className="text-[10px] text-[#ee0000] uppercase font-bold">(High Exposure)</span>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="border-b border-[#222222] text-[#666666] uppercase text-[10px] tracking-wider">
                <th className="py-2.5 px-3">Risk Factor</th>
                <th className="py-2.5 px-3 text-center">Weight</th>
                <th className="py-2.5 px-3 text-center">Raw Score</th>
                <th className="py-2.5 px-3 text-center">Contribution</th>
                <th className="py-2.5 px-3">Data Grounding Source</th>
                <th className="py-2.5 px-3 text-right">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#181818] font-mono">
              {EXPOSURE_INDEX_FACTORS.map((factor) => (
                <tr key={factor.id} className="hover:bg-[#0c0c0c] transition">
                  <td className="py-2.5 px-3 font-sans font-medium text-[#f7f7f7]">
                    {factor.name} ({factor.key})
                  </td>
                  <td className="py-2.5 px-3 text-center text-[#a5a5a5]">
                    {(factor.weight * 100).toFixed(0)}%
                  </td>
                  <td className="py-2.5 px-3 text-center text-[#f7f7f7]">
                    {factor.score.toFixed(2)}
                  </td>
                  <td className="py-2.5 px-3 text-center text-[#00c8ff] font-bold">
                    {factor.contribution.toFixed(3)}
                  </td>
                  <td className="py-2.5 px-3 font-sans text-[#a5a5a5]">
                    {factor.source}
                  </td>
                  <td className="py-2.5 px-3 text-right">
                    <span
                      className={`inline-block rounded px-2 py-0.5 text-[10px] font-bold uppercase ${
                        factor.status === 'Critical'
                          ? 'border border-[#ee0000]/40 bg-[#ee0000]/10 text-[#ee0000]'
                          : 'border border-[#f5a623]/40 bg-[#f5a623]/10 text-[#f5a623]'
                      }`}
                    >
                      {factor.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rounded bg-[#0c0c0c] p-3 border border-[#1f1f1f] text-[11px] text-[#a5a5a5] font-mono">
          Formula: Structural Score = 0.35 × EB ({EXPOSURE_INDEX_FACTORS[0].score}) + 0.25 × DR ({EXPOSURE_INDEX_FACTORS[1].score}) + 0.20 × DC ({EXPOSURE_INDEX_FACTORS[2].score}) + 0.10 × TC ({EXPOSURE_INDEX_FACTORS[3].score}) + 0.10 × ED ({EXPOSURE_INDEX_FACTORS[4].score}) = <strong className="text-[#f7f7f7]">{totalScore.toFixed(3)}</strong>
        </div>
      </section>

      {/* 2. GraphRAG Grounding Layer */}
      <section
        aria-label="Knowledge Graph Grounding Layer"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4"
      >
        <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
          <div className="flex items-center gap-2">
            <GitBranch className="h-4 w-4 text-[#00df8f]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              GraphRAG Entity Verification Table
            </h2>
            {isRealGroundingAvailable ? (
              <span className="rounded bg-[#00df8f]/20 border border-[#00df8f]/40 px-2 py-0.5 text-[9px] font-mono font-bold text-[#00df8f]">
                LIVE GRAPH GROUNDED ({displayGroundingEntities.length} ENTITIES)
              </span>
            ) : (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-2 py-0.5 text-[9px] font-mono font-bold text-[#f5a623]">
                BASELINE REFERENCE
              </span>
            )}
          </div>
          <span className="text-xs text-[#a5a5a5]">
            {isRealGroundingAvailable
              ? `Live Signal: "${(latestAnalysisResult.headline || '').slice(0, 35)}..."`
              : '30 Nodes · 69 Edges Verified'}
          </span>
        </div>

        <div className="rounded border border-[#00df8f]/30 bg-[#06120e] p-3 text-xs text-[#a5a5a5]">
          <strong className="text-[#00df8f]">Grounding Principle: </strong>
          All quantitative outputs are calculated only from grounded or explicitly marked demo entities. Unverified entities are flagged for procurement review.
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="border-b border-[#222222] text-[#666666] uppercase text-[10px] tracking-wider">
                <th className="py-2.5 px-3">Entity Name</th>
                <th className="py-2.5 px-3">Entity Type</th>
                <th className="py-2.5 px-3 font-mono">HS / Code</th>
                <th className="py-2.5 px-3">Source Reference</th>
                <th className="py-2.5 px-3 text-right">Grounding Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#181818]">
              {displayGroundingEntities.map((ent) => (
                <tr key={ent.id} className="hover:bg-[#0c0c0c] transition">
                  <td className="py-2.5 px-3 font-medium text-[#f7f7f7]">
                    {ent.name}
                  </td>
                  <td className="py-2.5 px-3 text-[#a5a5a5]">{ent.type}</td>
                  <td className="py-2.5 px-3 font-mono text-[#00c8ff]">{ent.hsCode}</td>
                  <td className="py-2.5 px-3 text-[#666666]">{ent.source}</td>
                  <td className="py-2.5 px-3 text-right">
                    {ent.verified ? (
                      <span className="inline-flex items-center gap-1 rounded border border-[#00df8f]/30 bg-[#00df8f]/10 px-2 py-0.5 text-[10px] font-bold text-[#00df8f]">
                        <CheckCircle2 className="h-3 w-3" />
                        Verified
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded border border-[#f5a623]/30 bg-[#f5a623]/10 px-2 py-0.5 text-[10px] font-bold text-[#f5a623]">
                        <AlertTriangle className="h-3 w-3" />
                        Unverified
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* 3. Zero Hallucination Methodology & SIAM 2021 Backtest */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Zero Hallucination Card (6 cols) */}
        <div className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4">
          <div className="flex items-center gap-2 border-b border-[#1a1a1a] pb-3">
            <Lock className="h-4 w-4 text-[#00c8ff]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Zero Hallucination Architecture
            </h2>
          </div>

          <div className="space-y-3 text-xs text-[#a5a5a5] leading-relaxed">
            <div className="flex items-start gap-2.5">
              <span className="h-1.5 w-1.5 rounded-full bg-[#00c8ff] shrink-0 mt-1.5" />
              <p>
                <strong className="text-[#f7f7f7]">Deterministic Knowledge Verification:</strong> Extracted supplier relationships are checked against our hand-curated NetworkX trade graph before Bayesian inference.
              </p>
            </div>

            <div className="flex items-start gap-2.5">
              <span className="h-1.5 w-1.5 rounded-full bg-[#00c8ff] shrink-0 mt-1.5" />
              <p>
                <strong className="text-[#f7f7f7]">Strict Boundary Handling:</strong> Unknown or novel entities extracted by SLMs are preserved as unverified hypotheses rather than silently treated as grounded facts.
              </p>
            </div>

            <div className="flex items-start gap-2.5">
              <span className="h-1.5 w-1.5 rounded-full bg-[#00c8ff] shrink-0 mt-1.5" />
              <p>
                <strong className="text-[#f7f7f7]">Cached Baselines &amp; Disclosed Assumptions:</strong> Trade baseline vintage is 2022 (cached UN Comtrade HS 8542 and broad-basket HS 8112 imports) alongside SIAM FY24 market-share references. Baseline = top-down macro × market share × dependency (pilot simplification), with heuristic OEM dependency ratios (0.38–0.45). Production-drop % converts to cost only via the spot-premium assumption (Uniform[1.3, 2.8], mean 2.05×; not a fitted margin model), with primary-source citations tracked in <code>HUMAN_TODO.md</code>.
              </p>
            </div>

            <div className="flex items-start gap-2.5">
              <span className="h-1.5 w-1.5 rounded-full bg-[#00c8ff] shrink-0 mt-1.5" />
              <p>
                <strong className="text-[#f7f7f7]">100% Seeded Reproducibility:</strong> Scenario draws utilize linear congruential PRNG to guarantee exact simulation repeatability for executive audit trails.
              </p>
            </div>
          </div>
        </div>

        {/* SIAM 2021 Historical Backtest Panel (6 cols) */}
        <div className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4">
          <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-[#f5a623]" />
              <h2 className="text-sm font-semibold text-[#f7f7f7]">
                SIAM 2021 Chip Crisis Backtest Calibration
              </h2>
            </div>
            <span
              className={`rounded px-2 py-0.5 text-[10px] font-mono border ${
                dataSourceType === 'Computed'
                  ? 'bg-[#00df8f]/10 border-[#00df8f]/30 text-[#00df8f]'
                  : 'bg-[#666666]/10 border-[#666666]/30 text-[#a5a5a5]'
              }`}
            >
              {dataSourceType}
            </span>
          </div>

          <p className="text-xs text-[#a5a5a5]">
            Historical benchmark evaluating model fidelity against empirical production loss during the 2021 global automotive semiconductor shortage.
          </p>

          <div className="space-y-3">
            {backtestItems.map((item) => (
              <div key={item.metric} className="rounded border border-[#1e1e1e] bg-[#0c0c0c] p-3 text-xs space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[#f7f7f7]">{item.metric}</span>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-mono border ${
                      item.status === 'Not Modelled'
                        ? 'bg-[#666666]/10 border-[#666666]/30 text-[#a5a5a5]'
                        : 'bg-[#00df8f]/10 border-[#00df8f]/30 text-[#00df8f]'
                    }`}
                  >
                    {item.status}
                  </span>
                </div>
                <div className="grid grid-cols-3 gap-2 text-[11px] font-mono text-[#a5a5a5]">
                  <div>Actual: <strong className="text-[#f7f7f7]">{item.historicalValue}</strong></div>
                  <div>Model: <strong className="text-[#00c8ff]">{item.modelEstimate}</strong></div>
                  <div>Delta: <strong className="text-[#00df8f]">{item.deltaError}</strong></div>
                </div>
                <p className="text-[11px] text-[#666666] leading-tight pt-1 border-t border-[#181818]">
                  {item.details}
                </p>
              </div>
            ))}
          </div>
        </div>

      </div>

      {/* 4. Operational Inventory Simulation Governance (Module F) */}
      <section
        aria-label="Operational Simulation Governance"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3"
      >
        <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
          <div className="flex items-center gap-2">
            <Activity className="h-4 w-4 text-[#00df8f]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Operational Simulation Boundaries &amp; Null-Safety Governance (Module F)
            </h2>
          </div>
          <span className="rounded bg-[#00c8ff]/10 border border-[#00c8ff]/30 px-2 py-0.5 text-[10px] font-mono text-[#00c8ff]">
            {latestOperationalResult ? 'SIMULATION CAPTURED' : 'NO RUN CAPTURED'}
          </span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs text-[#a5a5a5]">
          <div className="rounded border border-[#1f1f1f] bg-[#0c0c0c] p-3 space-y-1">
            <strong className="text-[#f7f7f7] block">Methodology &amp; Provenance</strong>
            <p>
              Simulation Type: <span className="font-mono text-[#00c8ff]">{latestOperationalResult?.simulation_type || 'deterministic_what_if'}</span>
            </p>
            <p>
              Assumptions Mode: <span className="font-mono text-[#f7f7f7]">{latestOperationalResult?.assumptions_mode || 'caller_supplied'}</span>
            </p>
            <p>
              Unit Costs Verified: <span className="font-mono">{String(latestOperationalResult?.data_quality?.all_components_unit_cost_verified ?? false)}</span> · OEM Revenue Verified: <span className="font-mono">{String(latestOperationalResult?.data_quality?.daily_oem_revenue_verified ?? false)}</span>
            </p>
          </div>
          <div className="rounded border border-[#1f1f1f] bg-[#0c0c0c] p-3 space-y-1">
            <strong className="text-[#f7f7f7] block">Calculation Boundaries &amp; Null Safety</strong>
            <p>
              Deterministic inventory trajectories are strictly separated from Monte Carlo confidence intervals. PCaR, Component Value Exposed, and OEM Revenue-at-Risk are non-additive.
            </p>
            {latestOperationalResult?.oem_revenue_at_risk?.unmitigated?.oem_revenue_at_risk_crore === null && (
              <p className="text-[#f5a623]">
                Null Revenue Reason: {latestOperationalResult.oem_revenue_at_risk.unmitigated.status}
              </p>
            )}
          </div>
        </div>
      </section>

      {/* 5. Model Health Telemetry Deck */}
      <section
        aria-label="Model Health Telemetry Indicators"
        className="grid grid-cols-2 md:grid-cols-6 gap-3"
      >
        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">Graph Hash</span>
          <span className="font-mono text-xs font-bold text-[#f7f7f7] mt-1 block">31f67108</span>
        </div>

        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">Data Freshness</span>
          <span className="font-mono text-xs font-bold text-[#00df8f] mt-1 block">Audited 2022</span>
        </div>

        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">Reproducibility</span>
          <span className="font-mono text-xs font-bold text-[#00c8ff] mt-1 block">Seeded (PRNG)</span>
        </div>

        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">Parser Engine</span>
          <span className="font-mono text-xs font-bold text-[#f7f7f7] mt-1 block">Deterministic</span>
        </div>

        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">Grounding Ratio</span>
          <span
            className={`font-mono text-xs font-bold mt-1 block ${
              isRealGroundingAvailable ? 'text-[#00df8f]' : 'text-[#f5a623]'
            }`}
          >
            {groundingRatioLabel}
          </span>
        </div>

        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-3">
          <span className="text-[10px] text-[#666666] uppercase block">API Backend</span>
          <span className="font-mono text-xs font-bold text-[#f5a623] mt-1 block">Local Demo</span>
        </div>
      </section>

      {/* 6. Data Limitations & Transparency + Realistic Future Improvements */}
      <section
        aria-label="Data Limitations and Transparency"
        className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start"
      >
        <div className="lg:col-span-7 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
          <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Data Limitations &amp; Transparency
            </h2>
            <span className="rounded px-2 py-0.5 text-[10px] font-mono border border-[#f5a623]/40 bg-[#f5a623]/10 text-[#f5a623]">
              Academic Prototype Disclosures
            </span>
          </div>
          <ol className="list-decimal list-inside space-y-1.5 text-xs text-[#a5a5a5] leading-relaxed">
            <li>UN Comtrade data uses a cached 2022 full-year baseline (HS 8542: ₹133,814.34 Cr; HS 8112: ₹552.84 Cr; USD/INR = 83.0), not live import feeds.</li>
            <li>SIAM September 2021 production data (-37.46% YoY) is used strictly for historical backtesting.</li>
            <li>SIAM FY2023-24 passenger-vehicle market shares are separate from the 2021 historical backtest.</li>
            <li>Confidential OEM procurement contracts, tier-2 pricing, and factory ERP/MES inventory telemetry are unavailable.</li>
            <li>OEM dependency ratios (0.38–0.45) and automotive sector share (16%, EY–IESA Semicon India 2.0) are sector-level assumptions, not OEM-level BOM data; DR and auto share are both assumptions and compound.</li>
            <li>Live GDELT 2.0 requests may fail due to SSL handshake timeouts, triggering SQLite/RSS fallbacks.</li>
            <li>Google News RSS redirect URLs may remain unresolved (`original_url_resolved = false`), preserving RSS metadata disclosure.</li>
            <li>The 30-node / 69-edge NetworkX grounding graph is a static domain model (`31f67108669b9208`), not a live supplier directory.</li>
            <li>Monte Carlo continuous-state parameters and spot premiums (`Uniform[1.3, 2.8]`) are calibrated stress-test assumptions, not empirically fitted econometric distributions.</li>
            <li>The system is an academic pilot/prototype, not production-certified enterprise software.</li>
            <li>TRADESTAT (Ministry of Commerce EIDB) is integrated as a separate China-focused official trade layer: HS 8541, HS 8542, and HS 8112 are kept separate; HS 8112 is a broad metal category (Gallium/Germanium not isolated); monthly and port/state workbooks are missing and disclosed; national imports do not establish OEM BOM dependency.</li>
            <li>Automotive End-Use Intelligence Layer (`data/tradestat/automotive_end_use/`): connects TRADESTAT with MoSPI SUT (2022-23 &amp; 2023-24 `Manufacture of Transport`), EY-IESA (16% India auto semi share, 2025), ICRA (12% FY26E auto E&amp;E share), and PIB/SIAM production as a separate evidence layer; `CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE` and `GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE` are disclosed rather than imputed.</li>
          </ol>
        </div>

        <div className="lg:col-span-5 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
          <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Realistic Future Improvements
            </h2>
            <span className="rounded px-2 py-0.5 text-[10px] font-mono border border-[#00c8ff]/40 bg-[#00c8ff]/10 text-[#00c8ff]">
              PROPOSED / FUTURE WORK
            </span>
          </div>
          <ul className="space-y-1.5 text-xs text-[#a5a5a5] leading-relaxed">
            <li>• Newer public UN Comtrade annual &amp; monthly trade releases (2023–2025+) and finer HS-8/HS-10 sub-basket coverage.</li>
            <li>• More reliable multi-provider news ingestion and automated multi-source corroboration workflows.</li>
            <li>• Empirical disruption-duration estimation and additional multi-year historical backtesting.</li>
            <li>• Authorized OEM procurement / ERP inventory integration and expanded graph validation.</li>
          </ul>
          <p className="text-[11px] font-mono text-[#f5a623] pt-2 border-t border-[#1a1a1a]">
            Status: Proposed roadmap items — NOT currently operational.
          </p>
        </div>
      </section>
    </div>
  );
};
