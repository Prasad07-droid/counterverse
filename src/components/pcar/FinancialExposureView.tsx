import React, { useState, useMemo } from 'react';
import {
  TrendingDown,
  RefreshCw,
  UploadCloud,
  FileSpreadsheet,
  AlertCircle,
  CheckCircle2,
  DollarSign,
  BarChart3,
  Layers,
  ArrowDownRight,
  Info,
  Loader2
} from 'lucide-react';
import { OEMKey, OEMProfile, Currency, ParsedBOM, CustomBOMApiResponse } from '../../types';
import { OEM_PROFILES, CURRENCY_CONFIGS, MACRO_BASELINE_CRORE } from '../../data/mockData';
import { simulateMonteCarlo, formatCurrencyValue, formatPercentage } from '../../utils/formatters';
import {
  AUTO_SECTOR_SHARE,
  computePcarChain,
  computeSafePcarState,
  effectiveCurtailment,
  NATIONAL_IMPORT_LABEL,
  SCENARIO_WARNING_LABEL,
  SPOT_PREMIUM_MEAN,
} from '../../utils/pcarMath';
import { parseBomFileContent, CustomBOMComponentInput } from '../../utils/bomParser';
import { postCalculatePcar, postCalculateCustomBom, postDurationImpact } from '../../api/client';

interface FinancialExposureViewProps {
  selectedOEM: OEMProfile;
  onSelectOEM: (key: OEMKey) => void;
  simulationSeed: number;
  latestAnalysisResult?: any;
}

export const FinancialExposureView: React.FC<FinancialExposureViewProps> = ({
  selectedOEM,
  onSelectOEM,
  simulationSeed,
  latestAnalysisResult,
}) => {
  // Scenario Controls
  const [curtailmentPct, setCurtailmentPct] = useState<number>(35);
  const [recoveryDays, setRecoveryDays] = useState<number>(45);
  const [substitutionPct, setSubstitutionPct] = useState<number>(20);
  const [dependencyPct, setDependencyPct] = useState<number>(selectedOEM.dependencyRatioPct);
  const [sampleSize, setSampleSize] = useState<number>(10000);
  const [activeSeed, setActiveSeed] = useState<number>(simulationSeed);
  const [currency, setCurrency] = useState<Currency>('INR');
  const [scenarioModeEnabled, setScenarioModeEnabled] = useState<boolean>(false);

  // Backend PCaR Comparison State
  const [backendPcar, setBackendPcar] = useState<any | null>(null);
  const [isLoadingBackend, setIsLoadingBackend] = useState<boolean>(false);
  const [backendError, setBackendError] = useState<string | null>(null);

  const handleCompareWithBackend = async () => {
    setIsLoadingBackend(true);
    setBackendError(null);
    try {
      const res = await postCalculatePcar({
        company: selectedOEM.name,
        risk_score: 0.65,
        mc_samples: sampleSize,
        risk_state: 'unconfirmed_standalone_scenario',
        calculation_mode: scenarioModeEnabled ? 'SCENARIO' : 'PROBABILISTIC_PUBLIC_ESTIMATE',
      } as any);
      if (res) {
        setBackendPcar(res);
      } else {
        setBackendError('Backend PCaR endpoint returned null or offline');
      }
    } catch (err: any) {
      setBackendError(err?.message || 'Failed to fetch backend PCaR');
    } finally {
      setIsLoadingBackend(false);
    }
  };

  // Custom BOM state (real backend integration)
  const [bomFile, setBomFile] = useState<ParsedBOM | null>(null);
  const [bomComponents, setBomComponents] = useState<CustomBOMComponentInput[]>([]);
  const [bomBackendResult, setBomBackendResult] = useState<CustomBOMApiResponse | null>(null);
  const [isSubmittingBom, setIsSubmittingBom] = useState<boolean>(false);
  const [bomError, setBomError] = useState<string | null>(null);

  // Disruption Duration Impact & Temporal Context State
  const [selectedDurationDays, setSelectedDurationDays] = useState<number>(30);
  const [freshnessThresholdDays, setFreshnessThresholdDays] = useState<number>(7);
  const [durationBackendData, setDurationBackendData] = useState<any | null>(null);
  const [isLoadingDuration, setIsLoadingDuration] = useState<boolean>(false);
  const [durationError, setDurationError] = useState<string | null>(null);

  // Compute Monte Carlo dynamically
  const simulationResult = useMemo(() => {
    return simulateMonteCarlo(
      selectedOEM,
      curtailmentPct,
      recoveryDays,
      substitutionPct,
      dependencyPct,
      sampleSize,
      activeSeed
    );
  }, [selectedOEM, curtailmentPct, recoveryDays, substitutionPct, dependencyPct, sampleSize, activeSeed]);

  const handleRecalculate = () => {
    setActiveSeed((prev) => prev + 7);
  };

  const submitCustomBomToBackend = async (components: CustomBOMComponentInput[]) => {
    setIsSubmittingBom(true);
    setBomError(null);
    setBomBackendResult(null);

    const derivedRiskScore = Math.min(
      1,
      Math.max(0.05, Number(((curtailmentPct / 100) * 0.55 + (dependencyPct / 100) * 0.45).toFixed(3)))
    );

    const res = await postCalculateCustomBom({
      company_name: selectedOEM.name,
      components,
      risk_score: derivedRiskScore,
      mc_samples: sampleSize,
      ground_against_graph: true,
    });

    setIsSubmittingBom(false);

    if (!res.ok) {
      setBomError(`Backend Custom BOM API failed: ${res.error}`);
      return;
    }

    setBomBackendResult(res.data as CustomBOMApiResponse);
  };

  // Handle Drag & Drop / File Input — parses CSV/JSON and calls POST /api/v1/calculate-custom-bom
  const handleFileUpload = async (file: File) => {
    setBomError(null);
    setBomBackendResult(null);

    let text = '';
    try {
      text = await file.text();
    } catch {
      setBomFile(null);
      setBomComponents([]);
      setBomError('Failed to read uploaded file.');
      return;
    }

    const parsed = parseBomFileContent(file.name, text);
    const sizeKb = Number((file.size / 1024).toFixed(1));

    if (!parsed.ok) {
      setBomFile(null);
      setBomComponents([]);
      setBomError(parsed.error);
      return;
    }

    setBomComponents(parsed.components);
    setBomFile({
      fileName: file.name,
      fileSizeKb: sizeKb,
      isValid: true,
      componentCount: parsed.components.length,
      totalAnnualSpendCrore: Number(parsed.totalSpendCrore.toFixed(2)),
      parsedAt: new Date().toLocaleTimeString(),
    });

    await submitCustomBomToBackend(parsed.components);
  };

  const pcarChain = useMemo(() => {
    return computePcarChain({
      macroBaseline: MACRO_BASELINE_CRORE,
      share: selectedOEM.marketShare,
      dependency: dependencyPct / 100,
      meanDrop: simulationResult.meanDropPct / 100,
      p95Drop: simulationResult.p95DropPct / 100,
      premium: SPOT_PREMIUM_MEAN,
    });
  }, [selectedOEM, dependencyPct, simulationResult]);

  const safePcarState = useMemo(() => {
    return computeSafePcarState({
      mode: scenarioModeEnabled ? 'SCENARIO' : 'UNAVAILABLE',
      oemId: selectedOEM.id,
      macroBaseline: MACRO_BASELINE_CRORE,
      share: selectedOEM.marketShare,
      dependency: dependencyPct / 100,
      meanDrop: simulationResult.meanDropPct / 100,
      p95Drop: simulationResult.p95DropPct / 100,
      premium: SPOT_PREMIUM_MEAN,
    });
  }, [scenarioModeEnabled, selectedOEM, dependencyPct, simulationResult]);

  // Waterfall steps (1-indexed, shown only in explicit SCENARIO mode)
  const waterfallSteps = useMemo(() => {
    return [
      { label: `${NATIONAL_IMPORT_LABEL} (HS 8542)`, value: MACRO_BASELINE_CRORE, type: 'base' },
      { label: `× Auto Benchmark (${(AUTO_SECTOR_SHARE * 100).toFixed(0)}%) × Share (${selectedOEM.marketSharePct}%)`, value: pcarChain.allocated, type: 'scale' },
      { label: `× Import Dependency (${dependencyPct}%)`, value: pcarChain.exposedSpend, type: 'scale' },
      { label: `× Mean Drop (${simulationResult.meanDropPct}%) — Exp. Vol Loss`, value: pcarChain.expVolLoss, type: 'erosion' },
      { label: `× Spot-Premium Uplift (×${SPOT_PREMIUM_MEAN}, mean of Uniform[1.3,2.8])`, value: pcarChain.expectedCost, type: 'scale' },
      { label: `P95 Path (${simulationResult.p95DropPct}% × ${SPOT_PREMIUM_MEAN}) = Scenario 95% PCaR`, value: pcarChain.pcar95, type: 'total' },
    ];
  }, [selectedOEM, dependencyPct, simulationResult, pcarChain]);

  // Local deterministic 7/14/30/60/90-day inventory-buffered duration scenarios (matches Module F logic)
  const localDurationScenarios = useMemo(() => {
    const durations = [7, 14, 30, 60, 90];
    const horizon = 90;
    const openingInv = 2400;
    const dailyDemand = 400;
    const baselineSupply = 400;
    const reductionFrac = curtailmentPct / 100;
    const altCap = Math.round((substitutionPct / 100) * dailyDemand);
    const altLead = 5;
    const unitCostInr = 1850;
    const totalHorizonDemand = dailyDemand * horizon;
    let base7d: number | null = null;

    return durations.map((dur) => {
      let invUnmit = openingInv;
      let invMit = openingInv;
      let unmetUnmit = 0;
      let unmetMit = 0;
      let firstStockoutUnmit: number | null = null;
      let firstStockoutMit: number | null = null;
      let bufferConsumed = 0;

      for (let t = 1; t <= horizon; t++) {
        const regularSupply = t <= dur ? baselineSupply * (1 - reductionFrac) : baselineSupply;
        const availUnmit = invUnmit + regularSupply;
        const consumedUnmit = Math.min(availUnmit, dailyDemand);
        const dayUnmetUnmit = dailyDemand - consumedUnmit;
        invUnmit = availUnmit - consumedUnmit;
        unmetUnmit += dayUnmetUnmit;
        if (dayUnmetUnmit > 0 && firstStockoutUnmit === null) firstStockoutUnmit = t;
        if (t === dur) bufferConsumed = Math.max(0, openingInv - invUnmit);

        const altArrival = t <= dur && t > altLead ? altCap : 0;
        const availMit = invMit + regularSupply + altArrival;
        const consumedMit = Math.min(availMit, dailyDemand);
        const dayUnmetMit = dailyDemand - consumedMit;
        invMit = availMit - consumedMit;
        unmetMit += dayUnmetMit;
        if (dayUnmetMit > 0 && firstStockoutMit === null) firstStockoutMit = t;
      }

      const ratioUnmit = totalHorizonDemand > 0 ? unmetUnmit / totalHorizonDemand : 0;
      const ratioMit = totalHorizonDemand > 0 ? unmetMit / totalHorizonDemand : 0;
      const estExposure = Number((pcarChain.exposedSpend * ratioUnmit * SPOT_PREMIUM_MEAN).toFixed(2));
      const mitExposure = Number((pcarChain.exposedSpend * ratioMit * SPOT_PREMIUM_MEAN).toFixed(2));
      if (base7d === null) base7d = estExposure;

      return {
        duration_days: dur,
        evaluation_horizon_days: horizon,
        estimated_procurement_exposure_crore: estExposure,
        mitigated_procurement_exposure_crore: mitExposure,
        incremental_exposure_vs_baseline_duration_crore: Number(Math.max(0, estExposure - base7d).toFixed(2)),
        mitigation_savings_crore: Number(Math.max(0, estExposure - mitExposure).toFixed(2)),
        production_curtailment_pct: Number((ratioUnmit * 100).toFixed(2)),
        mitigated_curtailment_pct: Number((ratioMit * 100).toFixed(2)),
        inventory_buffer_consumed_units: Number(bufferConsumed.toFixed(0)),
        first_stockout_day: firstStockoutUnmit,
        mitigated_first_stockout_day: firstStockoutMit,
        unmitigated_unmet_units: Number(unmetUnmit.toFixed(0)),
        mitigated_unmet_units: Number(unmetMit.toFixed(0)),
        alternative_sourcing_units_recovered: Number(Math.max(0, unmetUnmit - unmetMit).toFixed(0)),
        alternative_sourcing_recovery_pct: unmetUnmit > 0 ? Number((((unmetUnmit - unmetMit) / unmetUnmit) * 100).toFixed(1)) : 0,
        component_value_exposed_unmitigated_crore: Number(((unmetUnmit * unitCostInr) / 1e7).toFixed(2)),
        component_value_exposed_mitigated_crore: Number(((unmetMit * unitCostInr) / 1e7).toFixed(2)),
        portfolio_pcar_95_crore: Number(pcarChain.pcar95.toFixed(2)),
      };
    });
  }, [curtailmentPct, substitutionPct, pcarChain]);

  const activeDurationScenarios =
    durationBackendData && Array.isArray(durationBackendData.scenarios)
      ? durationBackendData.scenarios
      : localDurationScenarios;

  const selectedDurationRow =
    activeDurationScenarios.find((s: any) => s.duration_days === selectedDurationDays) ||
    activeDurationScenarios[2] ||
    activeDurationScenarios[0];

  const handleRunBackendDuration = async () => {
    setIsLoadingDuration(true);
    setDurationError(null);
    const res = await postDurationImpact({
      target_oem: selectedOEM.name,
      durations: [7, 14, 30, 60, 90],
      evaluation_horizon_days: 90,
      supply_reduction_pct: curtailmentPct,
      risk_score: 0.65,
      opening_inventory_units: 2400,
      daily_demand_units: 400,
      baseline_daily_supply_units: 400,
      affected_supply_share: 1.0,
      unit_cost_inr: 1850,
      unit_cost_verified: true,
      alternative_spare_daily_capacity_units: Math.round((substitutionPct / 100) * 400),
      alternative_lead_time_days: 5,
      assumptions_mode: 'illustrative_corridor_default',
      mc_samples: sampleSize,
      random_seed: simulationSeed,
    });
    setIsLoadingDuration(false);
    if (res.ok) {
      setDurationBackendData(res.data);
    } else {
      setDurationError(res.error || 'Failed to compute backend duration impact');
    }
  };

  // Temporal Context Metadata (strictly actual timestamps, never fabricated)
  const temporalMeta = useMemo(() => {
    const rawPubAt: string | null =
      latestAnalysisResult?.article_context?.published_at ||
      latestAnalysisResult?.signal?.claim_grounding?.source_metadata?.published_at ||
      null;
    const detectedAt: string | null = latestAnalysisResult?.timestamp || null;
    const nowUtc = new Date();
    const asOfDate = nowUtc.toISOString().slice(0, 10);

    let ageDays: number | null = null;
    let freshnessLabel = 'Unverified Date';
    let isHistorical: boolean | null = null;
    if (rawPubAt) {
      const parsed = Date.parse(rawPubAt);
      if (!Number.isNaN(parsed) && parsed <= nowUtc.getTime() + 300000) {
        ageDays = Math.max(0, Math.floor((nowUtc.getTime() - parsed) / 86400000));
        if (ageDays <= freshnessThresholdDays) {
          freshnessLabel = 'Fresh Signal';
          isHistorical = false;
        } else if (ageDays <= 30) {
          freshnessLabel = 'Aging Signal';
          isHistorical = false;
        } else {
          freshnessLabel = 'Historical Signal';
          isHistorical = true;
        }
      }
    }

    return {
      publicationDate: rawPubAt || 'Unavailable (no live article selected)',
      detectionDate: detectedAt || 'Unavailable (awaiting analysis)',
      asOfDate,
      tradeVintage: 'UN Comtrade 2022 Full Year (HS 8542: ₹133,814.34 Cr | HS 8112: ₹552.84 Cr | USD/INR 83.0)',
      backtestPeriod: 'SIAM Sep 2021 PV Drop (-37.46% YoY) | SIAM FY2023-24 Market Shares',
      forecastStartDate: asOfDate,
      forecastHorizon: '90 Days',
      ageDays,
      freshnessLabel,
      isHistorical,
    };
  }, [latestAnalysisResult, freshnessThresholdDays]);

  const handleExportDurationCsv = () => {
    const headers = [
      'duration_days',
      'estimated_procurement_exposure_crore',
      'mitigated_procurement_exposure_crore',
      'incremental_exposure_vs_7d_crore',
      'production_curtailment_pct',
      'inventory_buffer_consumed_units',
      'alternative_sourcing_units_recovered',
      'component_value_exposed_unmitigated_crore',
      'portfolio_pcar_95_crore',
      'scenario_date_utc',
      'data_vintage',
    ];
    const rows = activeDurationScenarios.map((r: any) =>
      [
        r.duration_days,
        r.estimated_procurement_exposure_crore,
        r.mitigated_procurement_exposure_crore,
        r.incremental_exposure_vs_baseline_duration_crore,
        r.production_curtailment_pct,
        r.inventory_buffer_consumed_units,
        r.alternative_sourcing_units_recovered,
        r.component_value_exposed_unmitigated_crore ?? '',
        r.portfolio_pcar_95_crore,
        temporalMeta.asOfDate,
        'UN Comtrade 2022',
      ].join(',')
    );
    const blob = new Blob([[headers.join(','), ...rows].join('\n')], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `duration_impact_${selectedOEM.id}_${temporalMeta.asOfDate}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleExportDurationJson = () => {
    const payload = {
      target_oem: selectedOEM.name,
      selected_duration_days: selectedDurationDays,
      forecast_label: 'Scenario-Based Financial Forecast — Not a Guaranteed Prediction.',
      temporal_metadata: temporalMeta,
      scenarios: activeDurationScenarios,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `duration_impact_${selectedOEM.id}_${temporalMeta.asOfDate}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      {/* Header Bar */}
      <div className="flex flex-col gap-3 rounded-lg border border-[#222222] bg-[#070707] p-5 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <TrendingDown className="h-5 w-5 text-[#00c8ff]" />
            <h1 className="text-base font-bold text-[#f7f7f7]">
              Financial Exposure &amp; Procurement Cost-at-Risk (PCaR)
            </h1>
          </div>
          <p className="mt-1 text-xs text-[#a5a5a5]">
            Target OEM:{' '}
            <strong className="text-[#f7f7f7]">{selectedOEM.name}</strong> · OEM Procurement Baseline:{' '}
            {scenarioModeEnabled ? (
              <span className="font-mono text-[#f5a623]">
                {formatCurrencyValue(safePcarState.exposedSpend, currency)} ({SCENARIO_WARNING_LABEL})
              </span>
            ) : (
              <span className="font-mono text-[#f5a623]">
                UNAVAILABLE — procurement/BOM evidence required
              </span>
            )}
            {' · '}
            <span className="text-[#94a3b8]">
              India HS 8542 ({NATIONAL_IMPORT_LABEL}): {formatCurrencyValue(MACRO_BASELINE_CRORE, currency)}
            </span>
          </p>
        </div>

        {/* Currency Selector & Recalculate */}
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={() => setScenarioModeEnabled((prev) => !prev)}
            className={`rounded-md border px-3 py-1.5 text-xs font-bold transition cursor-pointer ${
              scenarioModeEnabled
                ? 'border-[#f5a623] bg-[#f5a623]/20 text-[#f5a623]'
                : 'border-[#333333] bg-[#121212] text-[#a5a5a5] hover:text-white'
            }`}
          >
            {scenarioModeEnabled ? 'Scenario Mode: ON (Unverified)' : 'Enable Unverified Scenario Mode'}
          </button>
          <div className="flex items-center rounded border border-[#222222] bg-[#0c0c0c] p-0.5 text-xs font-mono">
            {(['INR', 'USD', 'EUR'] as Currency[]).map((cur) => (
              <button
                key={cur}
                onClick={() => setCurrency(cur)}
                className={`rounded px-2.5 py-1 text-xs font-semibold transition ${
                  currency === cur
                    ? 'bg-[#1787ff] text-white shadow-sm'
                    : 'text-[#666666] hover:text-[#f7f7f7]'
                }`}
              >
                {cur}
              </button>
            ))}
          </div>

          <button
            onClick={handleRecalculate}
            className="flex items-center gap-1.5 rounded-md border border-[#222222] bg-[#ffffff] px-3.5 py-1.5 text-xs font-bold text-black hover:bg-[#eaeaea] transition shadow-md cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5 text-black" />
            <span>Recalculate Exposure</span>
          </button>

          <button
            onClick={handleCompareWithBackend}
            disabled={isLoadingBackend}
            className="flex items-center gap-1.5 rounded-md border border-[#00df8f]/50 bg-[#00df8f]/10 px-3.5 py-1.5 text-xs font-bold text-[#00df8f] hover:bg-[#00df8f]/20 transition shadow-md disabled:opacity-50 cursor-pointer"
          >
            {isLoadingBackend ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin text-[#00df8f]" />
            ) : (
              <CheckCircle2 className="h-3.5 w-3.5 text-[#00df8f]" />
            )}
            <span>Compare with Backend</span>
          </button>
        </div>
      </div>

      {/* Backend Comparison Banner / Panel */}
      {backendPcar && (
        <section
          aria-label="Backend PCaR Comparison"
          className="rounded-lg border border-[#00df8f]/40 bg-[#06120e] p-5 shadow-lg space-y-4"
        >
          <div className="flex flex-col sm:flex-row sm:items-center justify-between border-b border-[#00df8f]/20 pb-3 gap-2">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-5 w-5 text-[#00df8f]" />
              <h2 className="text-sm font-bold text-[#f7f7f7]">
                Backend PCaR Engine Comparison ({backendPcar.company_name})
              </h2>
              <span className="rounded bg-[#00df8f]/20 border border-[#00df8f]/40 px-2 py-0.5 text-[9px] font-mono font-bold text-[#00df8f]">
                FASTAPI LIVE PCAR
              </span>
            </div>
            <div className="text-xs font-mono text-[#a5a5a5]">
              Metric Version: <strong className="text-[#00df8f]">{backendPcar.metric_version || '2.0.0'}</strong> · Compute Time: {backendPcar.pipeline_time_ms}ms
            </div>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {/* Local Illustrative Estimate */}
            <div className="rounded-lg border border-[#f5a623]/30 bg-[#0c0c0c] p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold tracking-wider text-[#f5a623] uppercase">
                  LOCAL FRONTEND SLIDER ESTIMATE
                </span>
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  Illustrative UI
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 font-mono pt-1">
                <div>
                  <span className="text-[10px] text-[#666666] block">95% PCaR:</span>
                  <span className="text-base font-bold text-[#f5a623]">
                    {scenarioModeEnabled
                      ? formatCurrencyValue(simulationResult.pcarCrores, currency)
                      : 'UNAVAILABLE'}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block">Mean Loss:</span>
                  <span className="text-base font-bold text-[#f7f7f7]">
                    {scenarioModeEnabled
                      ? formatCurrencyValue(simulationResult.meanLossCrores, currency)
                      : 'UNAVAILABLE'}
                  </span>
                </div>
              </div>
              <p className="text-[10px] text-[#a5a5a5] pt-1">
                Parameters: Curtailment {curtailmentPct}%, Recovery {recoveryDays}d, Import Dependency {dependencyPct}%
              </p>
            </div>

            {/* Backend PCaR Result */}
            <div className="rounded-lg border border-[#00df8f]/30 bg-[#06120e] p-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold tracking-wider text-[#00df8f] uppercase">
                  BACKEND PCAR ENGINE (STOCHASTIC)
                </span>
                <span className="rounded bg-[#00df8f]/20 border border-[#00df8f]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#00df8f]">
                  Server Verified
                </span>
              </div>
              <div className="grid grid-cols-3 gap-2 font-mono pt-1">
                <div>
                  <span className="text-[10px] text-[#666666] block">95% PCaR:</span>
                  <span className="text-base font-bold text-[#00df8f]">
                    {formatCurrencyValue(backendPcar.pcar_95_crore, currency)}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block">Mean Loss:</span>
                  <span className="text-base font-bold text-[#f7f7f7]">
                    {formatCurrencyValue(backendPcar.mean_loss_crore, currency)}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block">P99 PCaR:</span>
                  <span className="text-base font-bold text-[#00c8ff]">
                    {formatCurrencyValue(backendPcar.pcar_99_crore, currency)}
                  </span>
                </div>
              </div>
              <div className="text-[10px] text-[#a5a5a5] pt-1 flex flex-col gap-0.5">
                <span>
                  Mode: <strong className="text-[#00df8f]">{backendPcar.pcar_mode || 'UNAVAILABLE'}</strong> · Status: {backendPcar.allocation_status || 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE'}
                </span>
                <span>
                  Provenance: <strong className="text-[#00df8f]">{backendPcar.data_provenance?.source || 'UN Comtrade (HS 8542)'}</strong> ({backendPcar.national_import_label || NATIONAL_IMPORT_LABEL}) · OEM Base: {backendPcar.effective_base_crore != null ? `₹${backendPcar.effective_base_crore} Cr` : 'UNAVAILABLE'}
                </span>
                <span>
                  Share: {backendPcar.market_share_pct}% · Dependency: {backendPcar.dependency_ratio_pct}% · Samples: {sampleSize.toLocaleString()}
                </span>
              </div>
            </div>
          </div>
        </section>
      )}

      {backendError && (
        <div className="rounded border border-[#ee0000]/30 bg-[#ee0000]/10 p-3 text-xs text-[#ee0000] flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{backendError}</span>
          </div>
          <button
            onClick={() => setBackendError(null)}
            className="text-[10px] underline hover:text-white cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Grid: Scenario Controls (Left) + Monte Carlo Chart (Right) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        {/* Controls Column (5 cols) */}
        <div className="lg:col-span-5 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-5">
          <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
            <h2 className="text-xs font-bold tracking-widest text-[#666666] uppercase">
              SCENARIO STRESS CONTROLS
            </h2>
            <span className="font-mono text-[11px] text-[#00c8ff]">Seed: {activeSeed}</span>
          </div>

          {/* OEM Selection dropdown */}
          <div>
            <label htmlFor="pcar-oem-select" className="text-xs text-[#a5a5a5] font-medium block mb-1.5">
              Select Enterprise OEM Profile
            </label>
            <select
              id="pcar-oem-select"
              value={selectedOEM.id}
              onChange={(e) => {
                const key = e.target.value as OEMKey;
                onSelectOEM(key);
                setDependencyPct(OEM_PROFILES[key].dependencyRatioPct);
              }}
              className="w-full rounded border border-[#222222] bg-[#0b0b0b] px-3 py-2 text-xs text-[#f7f7f7] focus:border-[#00c8ff] focus:outline-none cursor-pointer"
            >
              {Object.values(OEM_PROFILES).map((prof) => (
                <option key={prof.id} value={prof.id}>
                  {prof.name} ({prof.marketSharePct}% Share · {prof.dependencyRatioPct}% Dependency)
                </option>
              ))}
            </select>
          </div>

          {/* Sliders */}
          <div className="space-y-4 text-xs">
            <div>
              <div className="flex justify-between mb-1">
                <span className="text-[#a5a5a5]">Assembly Curtailment:</span>
                <span className="font-mono font-bold text-[#f7f7f7]">{curtailmentPct}%</span>
              </div>
              <input
                type="range"
                min="5"
                max="85"
                value={curtailmentPct}
                onChange={(e) => setCurtailmentPct(Number(e.target.value))}
                className="w-full accent-[#00c8ff] cursor-pointer"
              />
            </div>

            <div>
              <div className="flex justify-between mb-1">
                <span className="text-[#a5a5a5]">Recovery Duration:</span>
                <span className="font-mono font-bold text-[#f7f7f7]">{recoveryDays} Days</span>
              </div>
              <input
                type="range"
                min="10"
                max="120"
                value={recoveryDays}
                onChange={(e) => setRecoveryDays(Number(e.target.value))}
                className="w-full accent-[#00c8ff] cursor-pointer"
              />
            </div>

            <div>
              <div className="flex justify-between mb-1">
                <span className="text-[#a5a5a5]">Supplier Substitution Capacity:</span>
                <span className="font-mono font-bold text-[#00df8f]">{substitutionPct}%</span>
              </div>
              <input
                type="range"
                min="0"
                max="60"
                value={substitutionPct}
                onChange={(e) => setSubstitutionPct(Number(e.target.value))}
                className="w-full accent-[#00df8f] cursor-pointer"
              />
            </div>

            <div>
              <div className="flex justify-between mb-1">
                <span className="text-[#a5a5a5]">Import Dependency:</span>
                <span className="font-mono font-bold text-[#f5a623]">{dependencyPct}%</span>
              </div>
              <input
                type="range"
                min="10"
                max="100"
                value={dependencyPct}
                onChange={(e) => setDependencyPct(Number(e.target.value))}
                className="w-full accent-[#f5a623] cursor-pointer"
              />
            </div>
          </div>

          {/* Sample Size Toggle */}
          <div className="border-t border-[#1a1a1a] pt-4">
            <span className="text-[10px] font-bold tracking-widest text-[#666666] uppercase block mb-2">
              SIMULATION SAMPLE SIZE
            </span>
            <div className="grid grid-cols-5 gap-1 text-[11px] font-mono">
              {[500, 1000, 10000, 25000, 50000].map((sz) => (
                <button
                  key={sz}
                  onClick={() => setSampleSize(sz)}
                  className={`rounded border py-1.5 transition ${
                    sampleSize === sz
                      ? 'border-[#00c8ff] bg-[#00c8ff]/15 text-[#00c8ff] font-bold'
                      : 'border-[#222222] bg-[#0b0b0b] text-[#666666] hover:text-[#f7f7f7]'
                  }`}
                >
                  {sz >= 1000 ? `${sz / 1000}k` : sz}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Monte Carlo Histogram (7 cols) */}
        <div className="lg:col-span-7 rounded-lg border border-[#222222] bg-[#070707] p-5 flex flex-col justify-between">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1a1a1a] pb-3">
            <div>
              <div className="flex items-center gap-2">
                <BarChart3 className="h-4 w-4 text-[#00df8f]" />
                <h2 className="text-sm font-semibold text-[#f7f7f7]">
                  Monte Carlo Output Drop Distribution
                </h2>
              </div>
              <p className="mt-1 text-[11px] font-mono text-[#a5a5a5]">
                Effective curtailment = curtailment × (1 − substitution) = {curtailmentPct}% × (1 − {substitutionPct}%) ={' '}
                <strong className="text-[#00df8f]">
                  {effectiveCurtailment(curtailmentPct, substitutionPct / 100).toFixed(1)}%
                </strong>
              </p>
            </div>
            <div className="flex items-center gap-3 text-xs font-mono">
              <span className="text-[#00df8f]">Mean: {simulationResult.meanDropPct}%</span>
              <span className="text-[#f5a623]">P95: {simulationResult.p95DropPct}%</span>
              <span className="text-[#ee0000]">P99: {simulationResult.p99DropPct}%</span>
            </div>
          </div>

          {/* SVG Histogram */}
          <div className="my-4 h-64 w-full">
            <svg viewBox="0 0 600 220" className="w-full h-full" role="img" aria-label="Monte Carlo Distribution Histogram">
              {/* Axes lines */}
              <line x1="40" y1="180" x2="580" y2="180" stroke="#222222" strokeWidth="1" />
              <line x1="40" y1="20" x2="40" y2="180" stroke="#222222" strokeWidth="1" />

              {/* Bars */}
              {simulationResult.distributionBars.map((bar, idx) => {
                const maxPercent = 25;
                const barHeight = Math.min(150, (bar.percentage / maxPercent) * 150);
                const x = 50 + idx * 32;
                const y = 180 - barHeight;

                const isP95 = bar.isP95;
                const isP99 = bar.isP99;

                return (
                  <g key={`bar-${idx}`} className="group cursor-pointer">
                    <rect
                      x={x}
                      y={y}
                      width="26"
                      height={barHeight}
                      rx="3"
                      fill={isP99 ? '#ee0000' : isP95 ? '#f5a623' : '#1787ff'}
                      fillOpacity={isP99 || isP95 ? 0.9 : 0.65}
                      className="transition-all hover:fill-opacity-100"
                    />

                    {/* Tooltip on hover */}
                    <text
                      x={x + 13}
                      y={y - 6}
                      textAnchor="middle"
                      fill="#ffffff"
                      fontSize="9"
                      fontFamily="Geist Mono"
                      className="opacity-0 group-hover:opacity-100 transition-opacity font-bold"
                    >
                      {bar.displayPercentage.toFixed(1)}%
                    </text>

                    {/* X-axis label */}
                    <text
                      x={x + 13}
                      y="196"
                      textAnchor="middle"
                      fill="#666666"
                      fontSize="8"
                      fontFamily="Geist Mono"
                    >
                      {bar.binLabel.split('-')[0]}%
                    </text>
                  </g>
                );
              })}

              {/* Vertical Markers */}
              <text x="310" y="215" textAnchor="middle" fill="#a5a5a5" fontSize="10">
                Assembly Production Drop (%)
              </text>
            </svg>
            <p className="mt-2 text-[10px] text-[#94a3b8]">
              Percentile Basis: Backend PCaR uses joint 10,000-draw simulated loss samples (Drop% × Base × U[1.3, 2.8], seed=42); frontend quick-estimate uses marginal P95 Drop × 2.05. P95/P99 are conditional scenario percentiles, not absolute worst-case bounds or future forecasts.
            </p>
          </div>

          {/* Metric Summary Footnote */}
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 border-t border-[#1a1a1a] pt-3 text-xs">
            <div className="rounded bg-[#0c0c0c] p-2.5 border border-[#1f1f1f] min-h-[82px]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[#666666] block text-[11px]">95% Procurement Cost-at-Risk:</span>
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  {scenarioModeEnabled ? SCENARIO_WARNING_LABEL : 'UNAVAILABLE'}
                </span>
              </div>
              <span className="font-mono text-base font-bold text-[#00c8ff] block">
                {scenarioModeEnabled
                  ? formatCurrencyValue(safePcarState.pcar95, currency)
                  : 'UNAVAILABLE — procurement/BOM evidence required'}
              </span>
              <p className="text-[10px] text-[#a5a5a5] mt-1">
                {scenarioModeEnabled
                  ? `Unverified scenario assumptions: 16% auto share × ${selectedOEM.marketSharePct}% share × ${dependencyPct}% dep × U[1.3, 2.8]`
                  : `${selectedOEM.allocationStatus || 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE'}. Upload a Custom BOM below or enable Scenario Mode.`}
              </p>
            </div>
            <div className="rounded bg-[#0c0c0c] p-2.5 border border-[#1f1f1f] min-h-[82px]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[#666666] block text-[11px]">Expected Baseline Loss:</span>
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  {scenarioModeEnabled ? SCENARIO_WARNING_LABEL : 'UNAVAILABLE'}
                </span>
              </div>
              <span className="font-mono text-base font-bold text-[#f7f7f7] block">
                {scenarioModeEnabled
                  ? formatCurrencyValue(safePcarState.expectedCost, currency)
                  : 'UNAVAILABLE — procurement/BOM evidence required'}
              </span>
              <p className="text-[10px] text-[#a5a5a5] mt-1">
                {scenarioModeEnabled
                  ? 'Conditional scenario estimate — not verified OEM procurement'
                  : `National HS 8542 (${formatCurrencyValue(MACRO_BASELINE_CRORE, currency)}) = ${NATIONAL_IMPORT_LABEL}`}
              </p>
            </div>
          </div>
        </div>
      </div>

      {/* PCaR Waterfall Section */}
      <section
        aria-label="PCaR Waterfall Decomposition"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4"
      >
        <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-[#1787ff]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Financial Exposure Waterfall ({scenarioModeEnabled ? SCENARIO_WARNING_LABEL : 'Gated — Procurement Evidence Required'})
            </h2>
          </div>
          <span className="text-xs text-[#a5a5a5] font-mono">
            {NATIONAL_IMPORT_LABEL}: {formatCurrencyValue(MACRO_BASELINE_CRORE, currency)}
          </span>
        </div>

        {!scenarioModeEnabled ? (
          <div className="rounded-md border border-[#f5a623]/40 bg-[#f5a623]/10 p-4 text-xs text-[#f5a623]">
            <strong>{selectedOEM.allocationStatus || 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE'}:</strong> Top-down allocation of India-wide HS 8542 imports (₹1,33,814 Cr) using passenger-vehicle market share ({selectedOEM.marketSharePct}%) is disabled by default because it is not verified OEM procurement. Use <strong>Custom BOM</strong> below for BOM-verified PCaR or click <strong>Enable Unverified Scenario Mode</strong> above to explore conditional what-if assumptions.
          </div>
        ) : (
        /* Waterfall Card Deck */
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
          {waterfallSteps.map((step, idx) => (
            <div
              key={step.label}
              className={`rounded-md border p-3 flex flex-col justify-between min-h-[96px] ${
                step.type === 'total'
                  ? 'border-[#00c8ff]/40 bg-[#00c8ff]/10'
                  : step.type === 'erosion'
                  ? 'border-[#ee0000]/30 bg-[#0c0606]'
                  : 'border-[#222222] bg-[#0b0b0b]'
              }`}
            >
              <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666]">
                <span>STEP {idx + 1}</span>
                {step.type === 'erosion' ? (
                  <ArrowDownRight className="h-3 w-3 text-[#ee0000]" />
                ) : null}
              </div>
              <div className="my-2">
                <span className="text-xs text-[#a5a5a5] block leading-tight">{step.label}</span>
                <span
                  className={`font-mono text-base font-bold mt-1 block ${
                    step.type === 'total'
                      ? 'text-[#00c8ff]'
                      : step.type === 'erosion'
                      ? 'text-[#ee0000]'
                      : 'text-[#f7f7f7]'
                  }`}
                >
                  {formatCurrencyValue(Math.abs(step.value), currency)}
                </span>
              </div>
            </div>
          ))}
        </div>
        )}
      </section>

      {/* Custom BOM Uploader */}
      <section
        aria-label="Custom Bill of Materials Analysis"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4"
      >
        <div className="flex items-center gap-2 border-b border-[#1a1a1a] pb-3">
          <FileSpreadsheet className="h-4 w-4 text-[#00df8f]" />
          <h2 className="text-sm font-semibold text-[#f7f7f7]">
            Custom Bill of Materials (BOM) Enterprise Ingest
          </h2>
        </div>

        {/* Drag & Drop Zone */}
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            if (e.dataTransfer.files && e.dataTransfer.files[0]) {
              handleFileUpload(e.dataTransfer.files[0]);
            }
          }}
          className="flex flex-col items-center justify-center rounded-lg border-2 border-dashed border-[#222222] bg-[#0b0b0b] p-8 text-center hover:border-[#3a3a3a] transition cursor-pointer"
          onClick={() => {
            document.getElementById('bom-file-input')?.click();
          }}
        >
          <UploadCloud className="h-8 w-8 text-[#666666] mb-2" />
          <p className="text-xs font-medium text-[#f7f7f7]">
            Drag and drop custom enterprise BOM <span className="font-mono text-[#00c8ff]">.CSV</span> or{' '}
            <span className="font-mono text-[#00c8ff]">.JSON</span>
          </p>
          <p className="text-[11px] text-[#666666] mt-1">
            Parses .CSV / .JSON locally and computes PCaR via POST /api/v1/calculate-custom-bom
          </p>

          <input
            id="bom-file-input"
            type="file"
            accept=".csv,.json"
            className="hidden"
            onChange={(e) => {
              if (e.target.files && e.target.files[0]) {
                handleFileUpload(e.target.files[0]);
              }
            }}
          />
        </div>

        {/* BOM Validation Error */}
        {bomError && (
          <div className="flex items-center gap-2 rounded border border-[#ee0000]/30 bg-[#ee0000]/10 p-3 text-xs text-[#ee0000]">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{bomError}</span>
          </div>
        )}

        {/* Parsed BOM File Preview & Backend PCaR Result */}
        {bomFile && (
          <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-4 text-xs space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1a1a1a] pb-2">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-[#00df8f]" />
                <span className="font-semibold text-[#f7f7f7]">{bomFile.fileName}</span>
                <span className="rounded bg-[#00df8f]/20 px-2 py-0.5 text-[10px] text-[#00df8f]">
                  Validated ({bomFile.componentCount} items · {formatCurrencyValue(bomFile.totalAnnualSpendCrore, currency)})
                </span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[#666666]">{bomFile.fileSizeKb} KB</span>
                <button
                  type="button"
                  disabled={isSubmittingBom || bomComponents.length === 0}
                  onClick={() => submitCustomBomToBackend(bomComponents)}
                  className="inline-flex items-center gap-1 rounded border border-[#00c8ff]/40 bg-[#00c8ff]/10 px-2.5 py-1 text-[11px] font-medium text-[#00c8ff] hover:bg-[#00c8ff]/20 disabled:opacity-50 transition"
                >
                  {isSubmittingBom ? <Loader2 className="h-3 w-3 animate-spin" /> : <RefreshCw className="h-3 w-3" />}
                  <span>{isSubmittingBom ? 'Calculating...' : 'Recalculate via Backend'}</span>
                </button>
              </div>
            </div>

            {/* Row Preview */}
            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px] border-collapse">
                <thead>
                  <tr className="border-b border-[#1f1f1f] text-[#666666] uppercase">
                    <th className="py-1.5 px-2">Component</th>
                    <th className="py-1.5 px-2">HS Code</th>
                    <th className="py-1.5 px-2 text-right">Annual Spend (Cr)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#181818] font-mono text-[#a5a5a5]">
                  {bomComponents.slice(0, 5).map((item, idx) => (
                    <tr key={`${item.component_name}-${idx}`}>
                      <td className="py-1.5 px-2 text-[#f7f7f7]">{item.component_name}</td>
                      <td className="py-1.5 px-2">{item.hs_code}</td>
                      <td className="py-1.5 px-2 text-right">₹{item.annual_spend_crore.toFixed(2)} Cr</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {bomComponents.length > 5 && (
                <p className="text-[10px] text-[#666666] mt-1">
                  Showing first 5 of {bomComponents.length} validated BOM line items.
                </p>
              )}
            </div>

            {/* Loading State */}
            {isSubmittingBom && (
              <div className="flex items-center gap-2 rounded border border-[#1787ff]/30 bg-[#1787ff]/10 p-3 text-[#00c8ff]">
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Running backend GraphRAG grounding and Monte Carlo PCaR via POST /api/v1/calculate-custom-bom...</span>
              </div>
            )}

            {/* Real Backend Response */}
            {bomBackendResult && !isSubmittingBom && (
              <div className="rounded-lg border border-[#00df8f]/30 bg-[#06120e] p-4 space-y-3">
                <div className="flex items-center justify-between border-b border-[#00df8f]/20 pb-2">
                  <span className="font-semibold text-[#00df8f]">
                    Backend Custom BOM PCaR Result ({bomBackendResult.company_name})
                  </span>
                  <span className="font-mono text-[10px] text-[#a5a5a5]">
                    v{bomBackendResult.metric_version} · {bomBackendResult.pipeline_time_ms} ms
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-[#a5a5a5]">
                  <div>
                    <span>BOM Baseline:</span>
                    <strong className="block text-sm text-[#f7f7f7] font-mono mt-0.5">
                      {formatCurrencyValue(bomBackendResult.effective_base_crore, currency)}
                    </strong>
                  </div>
                  <div>
                    <span>Mean Loss:</span>
                    <strong className="block text-sm text-[#f7f7f7] font-mono mt-0.5">
                      {formatCurrencyValue(bomBackendResult.mean_loss_crore, currency)}
                    </strong>
                  </div>
                  <div>
                    <span>95% PCaR:</span>
                    <strong className="block text-sm text-[#00c8ff] font-mono mt-0.5">
                      {formatCurrencyValue(bomBackendResult.pcar_95_crore, currency)}
                    </strong>
                  </div>
                  <div>
                    <span>99% PCaR:</span>
                    <strong className="block text-sm text-[#ee0000] font-mono mt-0.5">
                      {formatCurrencyValue(bomBackendResult.pcar_99_crore, currency)}
                    </strong>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-[11px] text-[#a5a5a5] pt-2 border-t border-[#00df8f]/10">
                  <div>
                    <span>Extra Procurement Cost (P95): </span>
                    <strong className="font-mono text-[#f5a623]">
                      {formatCurrencyValue(bomBackendResult.extra_procurement_cost_p95_crore, currency)}
                    </strong>
                  </div>
                  <div>
                    <span>Lost Output Value: </span>
                    <strong className="font-mono text-[#f7f7f7]">
                      {bomBackendResult.lost_output_value_p95_crore !== null
                        ? formatCurrencyValue(bomBackendResult.lost_output_value_p95_crore, currency)
                        : 'Unavailable (no output baseline supplied)'}
                    </strong>
                  </div>
                </div>

                {bomBackendResult.pcar_attribution && (
                  <div className="rounded border border-[#223344] bg-[#0a131c] px-3 py-2 text-[11px] text-[#a5a5a5]">
                    <strong className="text-[#f7f7f7]">
                      {bomBackendResult.pcar_attribution.pcar_attribution_label}
                    </strong>
                    {' · '}
                    Baseline Floor: ₹{bomBackendResult.pcar_attribution.baseline_pcar_95_crore} Cr
                    {' · '}
                    Incremental: ₹{bomBackendResult.pcar_attribution.incremental_pcar_95_crore} Cr
                    {' · '}
                    Event-Attributable PCaR: Not Available (Ungrounded Standalone BOM)
                  </div>
                )}

                {bomBackendResult.component_grounding && bomBackendResult.component_grounding.length > 0 && (
                  <div className="pt-2 border-t border-[#00df8f]/10">
                    <span className="text-[10px] uppercase tracking-wider text-[#666666] block mb-1.5">
                      GraphRAG Component Grounding
                    </span>
                    <div className="flex flex-wrap gap-1.5">
                      {bomBackendResult.component_grounding.map((g, idx) => (
                        <span
                          key={`${g.component}-${idx}`}
                          className={`rounded px-2 py-0.5 text-[10px] font-mono border ${
                            g.graph_verified
                              ? 'border-[#00df8f]/30 bg-[#00df8f]/10 text-[#00df8f]'
                              : 'border-[#f5a623]/30 bg-[#f5a623]/10 text-[#f5a623]'
                          }`}
                        >
                          {g.component}: {g.graph_verified ? `Verified (${g.canonical_name})` : 'Unverified'}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Disruption Duration Impact Analysis (7 / 14 / 30 / 60 / 90 Days) */}
      <section
        aria-label="Disruption Duration Impact Analysis"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-5"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1a1a1a] pb-3">
          <div>
            <div className="flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-[#00c8ff]" />
              <h2 className="text-sm font-semibold text-[#f7f7f7]">
                Disruption Duration Impact Analysis (7 / 14 / 30 / 60 / 90 Days)
              </h2>
              <span className="rounded bg-[#f5a623]/15 border border-[#f5a623]/40 px-2 py-0.5 text-[9px] font-mono text-[#f5a623]">
                {durationBackendData ? 'Backend Module F + PCaR API' : 'Local Module F Scenario Estimate'}
              </span>
            </div>
            <p className="text-[11px] text-[#a5a5a5] mt-1">
              Scenario-Based Financial Forecast — Not a Guaranteed Prediction. Inventory depletion &amp; alternative sourcing via Module F; kept non-additive with annual Portfolio PCaR.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleRunBackendDuration}
              disabled={isLoadingDuration}
              className="rounded border border-[#00c8ff]/40 bg-[#00c8ff]/10 px-3 py-1.5 text-xs font-semibold text-[#00c8ff] hover:bg-[#00c8ff]/20 transition cursor-pointer disabled:opacity-50"
            >
              {isLoadingDuration ? 'Computing...' : 'Compute via Backend API'}
            </button>
            <button
              type="button"
              onClick={handleExportDurationCsv}
              className="rounded border border-[#2a2a2a] bg-[#0f0f0f] px-2.5 py-1.5 text-xs font-mono text-[#f7f7f7] hover:bg-[#1a1a1a] cursor-pointer"
            >
              Export CSV
            </button>
            <button
              type="button"
              onClick={handleExportDurationJson}
              className="rounded border border-[#2a2a2a] bg-[#0f0f0f] px-2.5 py-1.5 text-xs font-mono text-[#f7f7f7] hover:bg-[#1a1a1a] cursor-pointer"
            >
              Export JSON
            </button>
          </div>
        </div>

        {durationError && (
          <div className="rounded border border-[#f5a623]/40 bg-[#f5a623]/10 px-3 py-2 text-xs text-[#f5a623]">
            Backend duration call unavailable ({durationError}). Showing local deterministic Module F estimate.
          </div>
        )}

        {/* Duration Selector Pills */}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-[#a5a5a5] mr-1">Select Duration:</span>
          {[7, 14, 30, 60, 90].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setSelectedDurationDays(d)}
              className={`rounded px-3 py-1.5 text-xs font-mono border transition cursor-pointer ${
                selectedDurationDays === d
                  ? 'border-[#00c8ff] bg-[#00c8ff]/15 text-[#00c8ff] font-bold'
                  : 'border-[#222222] bg-[#0c0c0c] text-[#a5a5a5] hover:text-[#f7f7f7]'
              }`}
            >
              {d} Days
            </button>
          ))}
        </div>

        {/* Interactive Line Chart + Breakdown */}
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          <div className="lg:col-span-7 rounded border border-[#1a1a1a] bg-[#0b0b0b] p-4">
            <div className="flex items-center justify-between text-[11px] text-[#a5a5a5] mb-2">
              <span>X-Axis: Disruption Duration (Days) · Y-Axis: Estimated Exposure (₹ Crores)</span>
              <span className="font-mono">
                <span className="text-[#ee0000]">● Unmitigated</span> · <span className="text-[#00df8f]">● Mitigated</span>
              </span>
            </div>
            {(() => {
              const maxExp = Math.max(
                100,
                ...activeDurationScenarios.map((s: any) => s.estimated_procurement_exposure_crore || 0)
              );
              const ptsUnmit = activeDurationScenarios.map((s: any, idx: number) => {
                const x = 65 + idx * 120;
                const y = 165 - ((s.estimated_procurement_exposure_crore || 0) / maxExp) * 130;
                return { x, y, s };
              });
              const ptsMit = activeDurationScenarios.map((s: any, idx: number) => {
                const x = 65 + idx * 120;
                const y = 165 - ((s.mitigated_procurement_exposure_crore || 0) / maxExp) * 130;
                return { x, y, s };
              });
              return (
                <svg viewBox="0 0 600 200" className="w-full h-52" role="img" aria-label="Disruption Duration Exposure Line Chart">
                  <line x1="45" y1="165" x2="575" y2="165" stroke="#222222" strokeWidth="1" />
                  <line x1="45" y1="25" x2="45" y2="165" stroke="#222222" strokeWidth="1" />
                  <polyline
                    fill="none"
                    stroke="#ee0000"
                    strokeWidth="2.5"
                    points={ptsUnmit.map((p: any) => `${p.x},${p.y}`).join(' ')}
                  />
                  <polyline
                    fill="none"
                    stroke="#00df8f"
                    strokeWidth="2"
                    strokeDasharray="4 3"
                    points={ptsMit.map((p: any) => `${p.x},${p.y}`).join(' ')}
                  />
                  {ptsUnmit.map((p: any) => (
                    <g key={p.s.duration_days} onClick={() => setSelectedDurationDays(p.s.duration_days)} className="cursor-pointer">
                      <circle
                        cx={p.x}
                        cy={p.y}
                        r={p.s.duration_days === selectedDurationDays ? 6 : 4}
                        fill={p.s.duration_days === selectedDurationDays ? '#00c8ff' : '#ee0000'}
                      />
                      <text x={p.x} y={p.y - 10} textAnchor="middle" fill="#f7f7f7" fontSize="9" fontFamily="Geist Mono">
                        ₹{Math.round(p.s.estimated_procurement_exposure_crore).toLocaleString('en-IN')}
                      </text>
                      <text x={p.x} y="185" textAnchor="middle" fill="#a5a5a5" fontSize="10" fontFamily="Geist Mono">
                        {p.s.duration_days}d
                      </text>
                    </g>
                  ))}
                  {ptsMit.map((p: any) => (
                    <circle key={`mit-${p.s.duration_days}`} cx={p.x} cy={p.y} r="3.5" fill="#00df8f" />
                  ))}
                </svg>
              );
            })()}
          </div>

          {selectedDurationRow && (
            <div className="lg:col-span-5 rounded border border-[#1a1a1a] bg-[#0b0b0b] p-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-2">
                <strong className="text-[#00c8ff]">{selectedDurationRow.duration_days}-Day Scenario Breakdown</strong>
                <span className="text-[10px] font-mono text-[#a5a5a5]">90d Evaluation Horizon</span>
              </div>
              <div className="grid grid-cols-2 gap-2.5 font-mono">
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Est. Procurement Exposure</span>
                  <strong className="text-[#ee0000]">
                    {formatCurrencyValue(selectedDurationRow.estimated_procurement_exposure_crore, currency)}
                  </strong>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Mitigated Exposure</span>
                  <strong className="text-[#00df8f]">
                    {formatCurrencyValue(selectedDurationRow.mitigated_procurement_exposure_crore, currency)}
                  </strong>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Incremental vs 7d</span>
                  <strong className="text-[#f5a623]">
                    +{formatCurrencyValue(selectedDurationRow.incremental_exposure_vs_baseline_duration_crore, currency)}
                  </strong>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Production Curtailment</span>
                  <strong className="text-[#f7f7f7]">{selectedDurationRow.production_curtailment_pct}%</strong>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Buffer Consumed</span>
                  <strong className="text-[#f7f7f7]">{selectedDurationRow.inventory_buffer_consumed_units} units</strong>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block font-sans">Alt. Sourcing Recovered</span>
                  <strong className="text-[#00df8f]">
                    {selectedDurationRow.alternative_sourcing_units_recovered} units ({selectedDurationRow.alternative_sourcing_recovery_pct}%)
                  </strong>
                </div>
              </div>
              <div className="pt-2 border-t border-[#1a1a1a] text-[10px] text-[#94a3b8] space-y-0.5">
                <div>
                  Portfolio 95% PCaR (annual MC, separate):{' '}
                  <strong className="text-[#f7f7f7] font-mono">
                    {formatCurrencyValue(selectedDurationRow.portfolio_pcar_95_crore, currency)}
                  </strong>
                </div>
                <div>
                  Component Value Exposed (Module F, unmitigated):{' '}
                  <strong className="text-[#f7f7f7] font-mono">
                    ₹{selectedDurationRow.component_value_exposed_unmitigated_crore} Cr
                  </strong>
                </div>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Temporal Context & Forecasting Section */}
      <section
        aria-label="Temporal Context and Forecasting"
        className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1a1a1a] pb-3">
          <div>
            <h2 className="text-sm font-semibold text-[#f7f7f7]">Temporal Context &amp; Forecasting</h2>
            <p className="text-[11px] text-[#a5a5a5]">
              Separates historical baselines, current public news freshness, and hypothetical future duration scenarios.
            </p>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <label htmlFor="freshness-threshold" className="text-[#a5a5a5] text-[11px]">
              Freshness Threshold (days):
            </label>
            <input
              id="freshness-threshold"
              type="number"
              min={1}
              max={30}
              value={freshnessThresholdDays}
              onChange={(e) => setFreshnessThresholdDays(Math.max(1, Math.min(30, Number(e.target.value) || 7)))}
              className="w-14 rounded border border-[#2a2a2a] bg-[#0c0c0c] px-2 py-1 text-xs font-mono text-[#f7f7f7]"
            />
            <span
              className={`rounded px-2 py-0.5 text-[10px] font-mono border ${
                temporalMeta.freshnessLabel === 'Fresh Signal'
                  ? 'border-[#00df8f]/40 bg-[#00df8f]/15 text-[#00df8f]'
                  : temporalMeta.freshnessLabel === 'Aging Signal'
                  ? 'border-[#f5a623]/40 bg-[#f5a623]/15 text-[#f5a623]'
                  : 'border-[#666666]/40 bg-[#666666]/15 text-[#a5a5a5]'
              }`}
            >
              {temporalMeta.freshnessLabel}
              {temporalMeta.ageDays !== null ? ` (${temporalMeta.ageDays}d old)` : ''}
            </span>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3">
            <span className="text-[10px] text-[#666666] uppercase block">1. News Publication Date</span>
            <strong className="font-mono text-[#f7f7f7] mt-1 block">{temporalMeta.publicationDate}</strong>
          </div>
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3">
            <span className="text-[10px] text-[#666666] uppercase block">2. Event Detection Date</span>
            <strong className="font-mono text-[#f7f7f7] mt-1 block">{temporalMeta.detectionDate}</strong>
          </div>
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3">
            <span className="text-[10px] text-[#666666] uppercase block">3. Data As-of Date</span>
            <strong className="font-mono text-[#00c8ff] mt-1 block">{temporalMeta.asOfDate} (UTC)</strong>
          </div>
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3">
            <span className="text-[10px] text-[#666666] uppercase block">4. Selected Duration &amp; Horizon</span>
            <strong className="font-mono text-[#00df8f] mt-1 block">
              {selectedDurationDays}d Disruption / {temporalMeta.forecastHorizon} Horizon
            </strong>
          </div>
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3 sm:col-span-2">
            <span className="text-[10px] text-[#666666] uppercase block">5. Historical Trade Data Vintage</span>
            <strong className="font-mono text-[#f7f7f7] mt-1 block text-[11px]">{temporalMeta.tradeVintage}</strong>
          </div>
          <div className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-3 sm:col-span-2">
            <span className="text-[10px] text-[#666666] uppercase block">6. Backtesting Reference &amp; Market Shares</span>
            <strong className="font-mono text-[#f7f7f7] mt-1 block text-[11px]">{temporalMeta.backtestPeriod}</strong>
          </div>
        </div>
        <p className="text-[11px] font-mono text-[#f5a623]">
          Scenario-Based Financial Forecast — Not a Guaranteed Prediction. Forecast Start Date: {temporalMeta.forecastStartDate}.
        </p>
      </section>
    </div>
  );
};
