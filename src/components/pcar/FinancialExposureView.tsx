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
import { parseBomFileContent, CustomBOMComponentInput } from '../../utils/bomParser';
import { postCalculatePcar, postCalculateCustomBom } from '../../api/client';

interface FinancialExposureViewProps {
  selectedOEM: OEMProfile;
  onSelectOEM: (key: OEMKey) => void;
  simulationSeed: number;
}

export const FinancialExposureView: React.FC<FinancialExposureViewProps> = ({
  selectedOEM,
  onSelectOEM,
  simulationSeed,
}) => {
  // Scenario Controls
  const [curtailmentPct, setCurtailmentPct] = useState<number>(35);
  const [recoveryDays, setRecoveryDays] = useState<number>(45);
  const [substitutionPct, setSubstitutionPct] = useState<number>(20);
  const [dependencyPct, setDependencyPct] = useState<number>(selectedOEM.dependencyRatioPct);
  const [sampleSize, setSampleSize] = useState<number>(10000);
  const [activeSeed, setActiveSeed] = useState<number>(simulationSeed);
  const [currency, setCurrency] = useState<Currency>('INR');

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
      });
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

  // Waterfall steps
  const waterfallSteps = useMemo(() => {
    const baseline = MACRO_BASELINE_CRORE;
    const shareAllocated = Math.round(baseline * selectedOEM.marketShare);
    const dependencyScaled = Math.round(shareAllocated * (dependencyPct / 100));
    const meanDropVal = Math.round(dependencyScaled * (simulationResult.meanDropPct / 100));
    const finalPCaR = simulationResult.pcarCrores;

    return [
      { label: 'Audited Macro Baseline', value: baseline, type: 'base' },
      { label: `Market Share (${selectedOEM.marketSharePct}%)`, value: shareAllocated, type: 'scale' },
      { label: `Dependency Ratio (${dependencyPct}%)`, value: dependencyScaled, type: 'scale' },
      { label: `Assembly Drop (${simulationResult.meanDropPct}%)`, value: -meanDropVal, type: 'erosion' },
      { label: 'Final 95% PCaR Exposure', value: finalPCaR, type: 'total' },
    ];
  }, [selectedOEM, dependencyPct, simulationResult]);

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
            <strong className="text-[#f7f7f7]">{selectedOEM.name}</strong> · Scaled baseline:{' '}
            <span className="font-mono text-[#00c8ff]">
              {formatCurrencyValue(selectedOEM.allocatedBaselineCr, currency)}
            </span>
          </p>
        </div>

        {/* Currency Selector & Recalculate */}
        <div className="flex items-center gap-3">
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
                    {formatCurrencyValue(simulationResult.pcarCrores, currency)}
                  </span>
                </div>
                <div>
                  <span className="text-[10px] text-[#666666] block">Mean Loss:</span>
                  <span className="text-base font-bold text-[#f7f7f7]">
                    {formatCurrencyValue(simulationResult.meanLossCrores, currency)}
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
                  Provenance: <strong className="text-[#00df8f]">{backendPcar.data_provenance?.source || 'UN Comtrade (HS 8542)'}</strong> · Baseline ₹{backendPcar.effective_base_crore} Cr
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
          <div className="flex items-center justify-between border-b border-[#1a1a1a] pb-3">
            <div className="flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-[#00df8f]" />
              <h2 className="text-sm font-semibold text-[#f7f7f7]">
                Monte Carlo Output Drop Distribution
              </h2>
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
                      {bar.percentage.toFixed(1)}%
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
          </div>

          {/* Metric Summary Footnote */}
          <div className="grid grid-cols-2 gap-3 border-t border-[#1a1a1a] pt-3 text-xs">
            <div className="rounded bg-[#0c0c0c] p-2.5 border border-[#1f1f1f]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[#666666] block text-[11px]">95% Procurement Cost-at-Risk:</span>
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  Local illustrative estimate
                </span>
              </div>
              <span className="font-mono text-base font-bold text-[#00c8ff]">
                {formatCurrencyValue(simulationResult.pcarCrores, currency)}
              </span>
              <p className="text-[10px] text-[#a5a5a5] mt-1">Interactive slider-driven projection</p>
            </div>
            <div className="rounded bg-[#0c0c0c] p-2.5 border border-[#1f1f1f]">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[#666666] block text-[11px]">Expected Baseline Loss:</span>
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  Local illustrative estimate
                </span>
              </div>
              <span className="font-mono text-base font-bold text-[#f7f7f7]">
                {formatCurrencyValue(simulationResult.meanLossCrores, currency)}
              </span>
              <p className="text-[10px] text-[#a5a5a5] mt-1">Interactive slider-driven projection</p>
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
              Financial Exposure Waterfall (PCaR Formulation)
            </h2>
          </div>
          <span className="text-xs text-[#a5a5a5] font-mono">
            Demo Currency Conversion: INR 1.0 = USD 0.012 = EUR 0.011
          </span>
        </div>

        {/* Waterfall Card Deck */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          {waterfallSteps.map((step, idx) => (
            <div
              key={step.label}
              className={`rounded-md border p-3 flex flex-col justify-between ${
                step.type === 'total'
                  ? 'border-[#00c8ff]/40 bg-[#00c8ff]/10'
                  : step.type === 'erosion'
                  ? 'border-[#ee0000]/30 bg-[#0c0606]'
                  : 'border-[#222222] bg-[#0b0b0b]'
              }`}
            >
              <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666]">
                <span>STEP 0{idx + 1}</span>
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
    </div>
  );
};
