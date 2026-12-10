import React, { useState, useEffect } from 'react';
import {
  AlertTriangle,
  FileText,
  Activity,
  CheckCircle2,
  Loader2,
  Compass,
  TrendingUp,
  Percent,
  Cpu,
  Globe,
  Sparkles,
  RefreshCw,
  ChevronDown,
  ChevronUp,
  Radio
} from 'lucide-react';
import { OEMProfile, IncidentData, AppMode } from '../../types';
import { SupplyChainFlow } from './SupplyChainFlow';
import { DecisionModeView } from './DecisionModeView';
import { AnalystModeView } from './AnalystModeView';
import { OperationalSimulationPanel } from './OperationalSimulationPanel';
import {
  PREDEFINED_SAMPLES,
  STRESS_VECTORS,
  INITIAL_INCIDENT,
  LIVE_SCRAPED_NEWS,
  MACRO_BASELINE_CRORE,
  ScrapedNewsArticle
} from '../../data/mockData';
import { computeSafePcarState, NATIONAL_IMPORT_LABEL, SPOT_PREMIUM_MEAN } from '../../utils/pcarMath';
import { formatCurrencyValue, simulateMonteCarlo } from '../../utils/formatters';
import { createClientPdfBlob } from '../../utils/generatePdfReport';
import { postSignal, postSimulate, isLiveApiConfigured, postReport, getLiveScrapedNews } from '../../api/client';

interface ExecutiveWarRoomProps {
  selectedOEM: OEMProfile;
  simulationSeed?: number;
  onAnalysisComplete?: (result: any) => void;
  latestAnalysisResult?: any;
  onOperationalSimComplete?: (result: any) => void;
  appMode?: AppMode;
  onToggleMode?: (mode: AppMode) => void;
}

export const ExecutiveWarRoom: React.FC<ExecutiveWarRoomProps> = ({
  selectedOEM,
  simulationSeed = 42,
  onAnalysisComplete,
  latestAnalysisResult,
  onOperationalSimComplete,
  appMode = 'decision',
  onToggleMode,
}) => {
  const [incidentText, setIncidentText] = useState<string>(
    latestAnalysisResult?.headline || INITIAL_INCIDENT.headline
  );
  const [activeVector, setActiveVector] = useState<string>(
    latestAnalysisResult?.vector || 'Export restriction'
  );
  const [isAnalyzing, setIsAnalyzing] = useState<boolean>(false);
  const [analysisStatus, setAnalysisStatus] = useState<'idle' | 'success' | 'error'>('idle');
  const [statusMessage, setStatusMessage] = useState<string>('');
  const [apiMode, setApiMode] = useState<'Live API' | 'Offline demo data'>(() =>
    latestAnalysisResult
      ? latestAnalysisResult.isOffline
        ? 'Offline demo data'
        : 'Live API'
      : isLiveApiConfigured()
      ? 'Live API'
      : 'Offline demo data'
  );
  const [hasAnalyzed, setHasAnalyzed] = useState<boolean>(Boolean(latestAnalysisResult));
  const [activeAnalysis, setActiveAnalysis] = useState<any | null>(latestAnalysisResult || null);
  const [reportUrl, setReportUrl] = useState<string | null>(null);
  const [isGeneratingReport, setIsGeneratingReport] = useState<boolean>(false);

  // Real-Time Web Scraper State (never pre-populated with synthetic mock headlines)
  const [isScraping, setIsScraping] = useState<boolean>(false);
  const [scrapedFeed, setScrapedFeed] = useState<ScrapedNewsArticle[]>([]);
  const [selectedArticleContext, setSelectedArticleContext] = useState<Record<string, any> | null>(null);
  const [showScrapedDrawer, setShowScrapedDrawer] = useState<boolean>(false);
  const [scrapeNotification, setScrapeNotification] = useState<string | null>(null);

  // Dynamically scaled PCaR values based on selected OEM
  const [p95DropPct, setP95DropPct] = useState<number>(() => {
    return latestAnalysisResult?.simulation?.mc_stats?.p95_drop ?? 41.3;
  });
  const [meanDropPct, setMeanDropPct] = useState<number>(() => {
    return latestAnalysisResult?.simulation?.mc_stats?.mean_drop ?? 29.0;
  });

  // Shared portfolio Monte Carlo selector (identical to FinancialExposureView defaults for selectedOEM)
  const portfolioMC = React.useMemo(
    () =>
      simulateMonteCarlo(
        selectedOEM,
        35,
        45,
        20,
        selectedOEM.dependencyRatio * 100,
        10000,
        simulationSeed
      ),
    [selectedOEM, simulationSeed]
  );

  // Portfolio PCaR state: UNAVAILABLE by default when OEM procurement allocation is unverified
  const safeQuickState = computeSafePcarState({
    mode: selectedOEM.allocatedBaselineCr != null ? 'SCENARIO' : 'UNAVAILABLE',
    oemId: selectedOEM.id,
    macroBaseline: MACRO_BASELINE_CRORE,
    share: selectedOEM.marketShare,
    dependency: selectedOEM.dependencyRatio,
    meanDrop: portfolioMC.meanDropPct / 100,
    p95Drop: portfolioMC.p95DropPct / 100,
    premium: SPOT_PREMIUM_MEAN,
  });
  const currentP95PCaR = safeQuickState.pcar95 != null ? Math.round(safeQuickState.pcar95) : null;
  const currentMeanLoss = safeQuickState.expectedCost != null ? Math.round(safeQuickState.expectedCost) : null;

  const handleSelectSample = (sample: typeof PREDEFINED_SAMPLES[0]) => {
    setIncidentText(sample.text);
    setActiveVector(sample.vector);
    setAnalysisStatus('idle');
  };

  const handleScrapeLiveWeb = async () => {
    setIsScraping(true);
    setScrapeNotification('Fetching and verifying live articles from Google News RSS & GDELT 2.0...');
    try {
      const res = await getLiveScrapedNews(6);
      if (res && Array.isArray(res.articles) && res.articles.length > 0) {
        setScrapedFeed(res.articles);
        setShowScrapedDrawer(true);
        const modeLabel =
          res.feed_mode === 'cached_verified'
            ? 'Cached Verified (<= 365d)'
            : res.feed_mode === 'live_rss_metadata_validated'
            ? 'RSS Metadata & Date Validated (Original URLs Unresolved)'
            : 'Verified Live';
        setScrapeNotification(
          `${res.articles.length} ${modeLabel} articles retrieved (${res.scrape_timestamp_utc || 'UTC'})`
        );
      } else {
        setScrapedFeed([]);
        setShowScrapedDrawer(true);
        setScrapeNotification(
          res?.message || 'No verified live news articles are currently available. Please retry later.'
        );
      }
    } catch {
      setScrapedFeed([]);
      setShowScrapedDrawer(true);
      setScrapeNotification('No verified live news articles are currently available. Please retry later.');
    } finally {
      setIsScraping(false);
    }
  };

  const handleAutoExtractTopNews = async () => {
    setIsScraping(true);
    setScrapeNotification('Fetching verified live articles and selecting top candidate...');

    let currentFeed: ScrapedNewsArticle[] = [];
    try {
      const res = await getLiveScrapedNews(6);
      if (res && Array.isArray(res.articles) && res.articles.length > 0) {
        currentFeed = res.articles;
        setScrapedFeed(res.articles);
      } else {
        setScrapedFeed([]);
      }
    } catch {
      setScrapedFeed([]);
    }

    const top = currentFeed[0];
    if (!top) {
      setIsScraping(false);
      setShowScrapedDrawer(true);
      setScrapeNotification('No verified live news articles are currently available. Please retry later.');
      return;
    }

    const headline = top.title;
    const articleCtx = {
      title: top.title,
      article_snippet: top.article_snippet || '',
      publisher: top.publisher || top.source,
      published_at: top.published_at || null,
      original_url: top.original_url || top.url || null,
      original_url_resolved: (top as any).original_url_resolved,
      trusted_provenance_id: (top as any).trusted_provenance_id || null,
    };

    if (isLiveApiConfigured()) {
      try {
        const signalRes = await postSignal(headline, 'fast', articleCtx, articleCtx.trusted_provenance_id);
        if (signalRes && signalRes.signal) {
          const simRes = await postSimulate(signalRes.signal, {
            company: selectedOEM.name,
            trusted_provenance_id: signalRes.trusted_provenance_id || articleCtx.trusted_provenance_id,
          });
          if (simRes) {
            setIsScraping(false);
            setIncidentText(headline);
            setSelectedArticleContext(articleCtx);
            setActiveVector(top.vector);
            setScrapeNotification(`Verified Ingested: "${headline.slice(0, 55)}..."`);
            setApiMode('Live API');
            setHasAnalyzed(true);

            setIsAnalyzing(false);
            setAnalysisStatus('success');
            const stateTag = simRes.risk_state_label ? ` [${simRes.risk_state_label}]` : '';
            setStatusMessage(`Live API propagation complete${stateTag}: Risk ${(simRes.risk_score * 100).toFixed(1)}% (${simRes.risk_label}), Directive: ${simRes.csco_directive}.`);
            if (simRes.mc_stats) {
              setP95DropPct(simRes.mc_stats.p95_drop || 41.2);
              setMeanDropPct(simRes.mc_stats.mean_drop || 28.2);
            }

            const analysisData = {
              headline,
              vector: top.vector,
              article_context: articleCtx,
              signal: signalRes.signal,
              grounding: signalRes.grounding,
              simulation: simRes,
              factor_breakdown: simRes.factor_breakdown || simRes.risk_result?.breakdown,
              isOffline: false,
              timestamp: new Date().toISOString()
            };
            setActiveAnalysis(analysisData);
            if (onAnalysisComplete) onAnalysisComplete(analysisData);
            return;
          }
        }
      } catch {
        // Do not fabricate offline results for live scraping
      }
    }

    setIsScraping(false);
    setScrapeNotification('Backend API unavailable for live signal extraction. Please retry when FastAPI is running.');
  };

  const handleRunAnalysis = async () => {
    if (!incidentText.trim()) {
      setAnalysisStatus('error');
      setStatusMessage('Input text cannot be empty. Please enter disruption event intelligence.');
      return;
    }

    setIsAnalyzing(true);
    setAnalysisStatus('idle');

    if (isLiveApiConfigured()) {
      try {
        const provId = selectedArticleContext?.trusted_provenance_id || null;
        const signalRes = await postSignal(incidentText, 'fast', selectedArticleContext, provId);
        if (signalRes && signalRes.signal) {
          const simRes = await postSimulate(signalRes.signal, {
            company: selectedOEM.name,
            trusted_provenance_id: signalRes.trusted_provenance_id || provId,
          });
          if (simRes) {
            setApiMode('Live API');
            setHasAnalyzed(true);
            setIsAnalyzing(false);
            setAnalysisStatus('success');
            const stateTag = simRes.risk_state_label ? ` [${simRes.risk_state_label}]` : '';
            setStatusMessage(`Live API propagation complete${stateTag}: Risk ${(simRes.risk_score * 100).toFixed(1)}% (${simRes.risk_label}), Directive: ${simRes.csco_directive}.`);

            if (simRes.mc_stats) {
              setP95DropPct(simRes.mc_stats.p95_drop || 41.2);
              setMeanDropPct(simRes.mc_stats.mean_drop || 28.2);
            }

            const analysisData = {
              headline: incidentText,
              vector: activeVector,
              signal: signalRes.signal,
              grounding: signalRes.grounding,
              simulation: simRes,
              factor_breakdown: simRes.factor_breakdown || simRes.risk_result?.breakdown,
              isOffline: false,
              timestamp: new Date().toISOString()
            };
            setActiveAnalysis(analysisData);
            if (onAnalysisComplete) onAnalysisComplete(analysisData);
            return;
          }
        }
      } catch (err) {
        console.warn('Live API analysis failed, falling back to offline demo data', err);
      }
    }

    // Offline / fallback execution
    setApiMode('Offline demo data');
    setHasAnalyzed(true);
    setIsAnalyzing(false);
    setAnalysisStatus('success');
    setStatusMessage('Disruption signal processed in offline demo mode (DAG mock fallback).');

    let p95 = 32.4;
    let mean = 21.2;
    if (incidentText.includes('gallium') || incidentText.includes('China')) {
      p95 = 41.3;
      mean = 29.0;
    } else if (incidentText.includes('TSMC') || incidentText.includes('Hsinchu')) {
      p95 = 37.6;
      mean = 24.8;
    }
    setP95DropPct(p95);
    setMeanDropPct(mean);

    const offlineData = {
      headline: incidentText,
      vector: activeVector,
      signal: {
        choke_point: incidentText.includes('gallium') ? 'Raw Material Supplier' : 'Foundry Fab',
        component: incidentText.includes('gallium') ? 'Gallium / Germanium' : 'MCU / ECU',
        confidence: 0.947,
        severity_label: 'Severe',
        severity_score: 0.95,
        region: 'India'
      },
      simulation: {
        risk_score: 0.65,
        risk_label: 'High',
        csco_directive: 'Qualify Dual Source: Reduce single-origin dependency for critical inputs.',
        mc_stats: { p95_drop: p95, mean_drop: mean }
      },
      isOffline: true,
      timestamp: new Date().toISOString()
    };
    setActiveAnalysis(offlineData);
    if (onAnalysisComplete) onAnalysisComplete(offlineData);
  };

  return (
    <div className="space-y-6">
      {/* 1. Incident Alert Banner */}
      <section
        aria-label="Active Disruption Alert"
        className="relative overflow-hidden rounded-lg border border-[#ee0000]/40 bg-[#0d0606] p-4 shadow-[0_0_20px_rgba(238,0,0,0.15)] border-l-4 border-l-[#ee0000]"
      >
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-start gap-3">
            <div className={`rounded px-2 py-0.5 text-[10px] font-extrabold tracking-wider text-white uppercase shrink-0 mt-0.5 ${
              activeAnalysis?.simulation?.risk_state === 'suppressed_signal'
                ? 'bg-[#475569]'
                : activeAnalysis?.simulation?.risk_state === 'potential_scenario'
                ? 'bg-[#d97706]'
                : 'bg-[#ee0000]'
            }`}>
              {activeAnalysis?.simulation?.risk_state === 'suppressed_signal'
                ? 'SUPPRESSED SIGNAL — NO DISRUPTION'
                : activeAnalysis?.simulation?.risk_state === 'potential_scenario'
                ? 'POTENTIAL SCENARIO — CONFIRMATION REQUIRED'
                : hasAnalyzed && activeAnalysis?.simulation?.risk_state === 'confirmed_observed_disruption'
                ? 'CONFIRMED OBSERVED DISRUPTION'
                : 'ACTIVE INCIDENT'}
            </div>
            <p className="text-xs sm:text-sm font-medium text-[#f7f7f7] leading-relaxed">
              &ldquo;{incidentText}&rdquo;
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs shrink-0 border-t border-[#ee0000]/20 pt-2 lg:border-t-0 lg:pt-0">
            <div>
              <span className="text-[#666666]">Target:</span>{' '}
              <strong className="text-[#f7f7f7]">{selectedOEM.name}</strong>
            </div>
            <div className="hidden sm:block text-[#3a3a3a]">|</div>
            <div className="flex items-center gap-1.5">
              <span className="text-[#666666]">Choke:</span>{' '}
              <strong className="text-[#00c8ff]">
                {hasAnalyzed && activeAnalysis
                  ? activeAnalysis.signal?.choke_point || activeAnalysis.signal?.target || 'Raw Material Supplier'
                  : 'N/A (offline demo)'}
              </strong>
              {(!hasAnalyzed || activeAnalysis?.isOffline) && (
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.2 text-[8px] font-mono font-bold text-[#f5a623]">
                  OFFLINE DEMO DATA
                </span>
              )}
            </div>
            <div className="hidden sm:block text-[#3a3a3a]">|</div>
            <div className="flex items-center gap-1.5">
              <span className="text-[#666666]">Impact:</span>{' '}
              <strong className="text-[#ee0000]">
                {hasAnalyzed && activeAnalysis
                  ? `${activeAnalysis.signal?.severity_label || activeAnalysis.simulation?.risk_label || 'High'} (${Math.round((activeAnalysis.signal?.severity_score ?? activeAnalysis.simulation?.risk_score ?? 0.65) * 100)}%)`
                  : 'N/A (offline demo)'}
              </strong>
              {(!hasAnalyzed || activeAnalysis?.isOffline) && (
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.2 text-[8px] font-mono font-bold text-[#f5a623]">
                  OFFLINE DEMO DATA
                </span>
              )}
            </div>
          </div>
        </div>
        {hasAnalyzed && activeAnalysis?.signal?.claim_grounding && (
          <div className="mt-2 pt-2 border-t border-[#222222] flex flex-wrap items-center gap-2 text-[10px] font-mono text-[#a5a5a5]">
            <span className="text-[#888888] uppercase">Grounding:</span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#f7f7f7]">
              Polarity: {activeAnalysis.signal.claim_grounding.event_polarity || 'uncertain'}
            </span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#f7f7f7]">
              Occurrence: {activeAnalysis.signal.claim_grounding.occurrence_type || 'unknown'}
            </span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#00c8ff]">
              Scope: {activeAnalysis.signal.claim_grounding.counterverse_scope_relevance || 'Unknown'}
            </span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#f7f7f7]">
              Evidence: {activeAnalysis.simulation?.signal_provenance === 'human_officer_confirmed'
                ? 'Human-Confirmed'
                : activeAnalysis.simulation?.signal_provenance === 'server_ingested_rss_gdelt'
                ? 'RSS/GDELT Metadata Validated (Unconfirmed)'
                : 'Caller Text (Unverified)'}
            </span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#f7f7f7]">
              {activeAnalysis.signal.claim_grounding.claim_grounding_verified ? 'Claim Grounded' : 'Ungrounded Claims'}
              {' · '}
              {activeAnalysis.simulation?.independently_corroborated ? 'Corroborated' : 'Uncorroborated'}
            </span>
            {activeAnalysis.signal.propagation_status && (
              <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#f5a623]">
                Propagation: {activeAnalysis.signal.propagation_status}
              </span>
            )}
            {Array.isArray(activeAnalysis.signal.claim_grounding.unsupported_claims) &&
              activeAnalysis.signal.claim_grounding.unsupported_claims.length > 0 && (
                <span className="rounded bg-[#ee0000]/15 border border-[#ee0000]/40 px-1.5 py-0.5 text-[#ff7b7b]">
                  Unsupported Claims: {activeAnalysis.signal.claim_grounding.unsupported_claims.length}
                </span>
              )}
            {selectedArticleContext && selectedArticleContext.original_url_resolved === false && (
              <span className="rounded bg-[#f5a623]/15 border border-[#f5a623]/40 px-1.5 py-0.5 text-[#f5a623]">
                Original Publisher URL Unresolved (RSS Metadata Only)
              </span>
            )}
            {activeAnalysis.simulation?.event_verification_status && (
              <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1.5 py-0.5 text-[#00c8ff]">
                Verification: {activeAnalysis.simulation.event_verification_status} · Confidence: {activeAnalysis.simulation.evidence_confidence || 'LOW'}
              </span>
            )}
            {activeAnalysis.signal.claim_grounding.rubric_parameters_are_model_assumptions && (
              <span className="text-[#777777]">
                · Severity/Duration/PCaR = CounterVerse Model Assumptions (Scenario Simulation, Not Future Forecasting)
              </span>
            )}
          </div>
        )}
      </section>

      {/* 2. Decision Ribbon (4 Connected Cards) */}
      <section
        aria-label="Causal Decision Ribbon"
        className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-px bg-[#222222] rounded-lg overflow-hidden border border-[#222222] shadow-lg"
      >
        {/* Tier 1 */}
        <div className="bg-[#0b0b0b] p-4 flex flex-col justify-between hover:bg-[#101010] transition">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] tracking-wider uppercase">
            <span>01 — SIGNAL INGESTION</span>
            <span className="h-2 w-2 rounded-full bg-[#ee0000] cv-pulse-red" />
          </div>
          <div className="mt-3">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-[#f7f7f7]">
                {hasAnalyzed && activeAnalysis
                  ? `${activeAnalysis.vector || 'Disruption Shock'} (L3)`
                  : 'Export ban/restriction (L3)'}
              </h3>
              {(!hasAnalyzed || activeAnalysis?.isOffline) && (
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.2 text-[8px] font-mono font-bold text-[#f5a623]">
                  OFFLINE DEMO DATA
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-[#a5a5a5]">
              Choke: <strong className="text-[#00c8ff]">{hasAnalyzed && activeAnalysis ? activeAnalysis.signal?.choke_point || 'Raw Material Supplier' : 'N/A (offline demo)'}</strong> · India
            </p>
          </div>
        </div>

        {/* Tier 2 */}
        <div className="bg-[#0b0b0b] p-4 flex flex-col justify-between hover:bg-[#101010] transition">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] tracking-wider uppercase">
            <span>02 — CAUSAL PROPAGATION</span>
            <span className="h-2 w-2 rounded-full bg-[#00df8f]" />
          </div>
          <div className="mt-3">
            <h3 className="text-sm font-semibold text-[#f7f7f7]">8 Nodes · 9 Conduits</h3>
            <p className="mt-1 text-xs text-[#a5a5a5]">
              BFS Propagation: <strong className="text-[#00df8f]">Active Starvation</strong>
            </p>
          </div>
        </div>

        {/* Tier 3 */}
        <div className="bg-[#0b0b0b] p-4 flex flex-col justify-between hover:bg-[#101010] transition">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] tracking-wider uppercase">
            <span>03 — STOCHASTIC ENGINE</span>
            <span className="h-2 w-2 rounded-full bg-[#f5a623]" />
          </div>
          <div className="mt-3">
            <h3 className="text-sm font-semibold text-[#f7f7f7] font-mono">
              {meanDropPct}% Mean · {p95DropPct}% P95
            </h3>
            <p className="mt-1 text-xs text-[#a5a5a5]">
              Assembly Curtailment Probability
            </p>
          </div>
        </div>

        {/* Tier 4 */}
        <div className="bg-[#0b0b0b] p-4 flex flex-col justify-between hover:bg-[#101010] transition">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] tracking-wider uppercase">
            <span>04 — FINANCIAL EXPOSURE</span>
            <span className="h-2 w-2 rounded-full bg-[#1787ff]" />
          </div>
          <div className="mt-3">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-bold font-mono text-[#f5a623]">
                {activeAnalysis?.simulation?.pcar?.pcar_95_crore != null
                  ? formatCurrencyValue(activeAnalysis.simulation.pcar.pcar_95_crore, 'INR')
                  : currentP95PCaR != null
                  ? formatCurrencyValue(currentP95PCaR, 'INR')
                  : 'UNAVAILABLE'}
              </h3>
              {(!hasAnalyzed || activeAnalysis?.isOffline) && (
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.2 text-[8px] font-mono font-bold text-[#f5a623]">
                  OFFLINE DEMO DATA
                </span>
              )}
            </div>
            <p className="text-[10px] text-[#a5a5a5] mt-1">
              {activeAnalysis?.simulation?.pcar_attribution ? (
                <>
                  <strong className="text-[#f7f7f7]">
                    {activeAnalysis.simulation.pcar_attribution.pcar_attribution_label}
                  </strong>
                  {activeAnalysis.simulation.pcar_attribution.baseline_pcar_95_crore != null
                    ? ` · Baseline Floor: ₹${activeAnalysis.simulation.pcar_attribution.baseline_pcar_95_crore} Cr · Incremental: ₹${activeAnalysis.simulation.pcar_attribution.incremental_pcar_95_crore} Cr`
                    : ''}
                  {activeAnalysis.simulation.pcar_attribution.event_attributable_pcar_eligible &&
                  activeAnalysis.simulation.pcar_attribution.event_attributable_pcar_95_crore != null
                    ? ` · Event-Attributable: ₹${activeAnalysis.simulation.pcar_attribution.event_attributable_pcar_95_crore} Cr`
                    : ' · Event-Attributable PCaR: Not Established'}
                </>
              ) : (
                `${selectedOEM.allocationStatus || 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE'} — procurement/BOM evidence required. India HS 8542 (${formatCurrencyValue(MACRO_BASELINE_CRORE, 'INR')}) = ${NATIONAL_IMPORT_LABEL}.`
              )}
            </p>
            <p className="mt-1 text-[10px] font-mono text-[#94a3b8]">
              Incident drop rates (unsourced default, not used in PCaR): {meanDropPct}% mean / {p95DropPct}% P95
            </p>
            <p className="mt-1 text-xs text-[#a5a5a5]">
              OEM PCaR · <strong className="text-[#f7f7f7]">{selectedOEM.name}</strong>
            </p>
          </div>
        </div>
      </section>

      {/* 3. Analysis Workspace: Two-Column Layout */}
      <section
        aria-label="Disruption Analysis and Material Flow"
        className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start"
      >
        {/* Left Column: Ingest Disruption Signal (5 cols) */}
        <div className="lg:col-span-5 flex flex-col rounded-lg border border-[#222222] bg-[#070707] p-4 sm:p-5 shadow-lg space-y-4">
          <div className="flex items-center gap-2 border-b border-[#1a1a1a] pb-3">
            <FileText className="h-4 w-4 text-[#00c8ff]" />
            <h2 className="text-sm font-semibold tracking-wide text-[#f7f7f7] uppercase">
              Ingest Disruption Signal
            </h2>
          </div>

          {/* Form */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleRunAnalysis();
            }}
            className="space-y-4"
          >
            {/* Automated Web Scraper Ingestion Card */}
            <div className="rounded-lg border border-[#1e293b] bg-[#0c121e]/80 p-3.5 shadow-md">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                  <span className="relative flex h-2 w-2">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-[#00df8f] opacity-75"></span>
                    <span className="relative inline-flex rounded-full h-2 w-2 bg-[#00df8f]"></span>
                  </span>
                  <span className="text-[11px] font-bold uppercase tracking-wider text-[#38bdf8]">
                    Automated Web Scraper Ingestion
                  </span>
                </div>
                <span className="rounded border border-[#38bdf8]/40 bg-[#38bdf8]/10 px-1.5 py-0.5 text-[9px] font-mono text-[#38bdf8]">
                  LIVE SCRAPING
                </span>
              </div>

              <p className="text-[11px] text-[#94a3b8] leading-relaxed mb-3">
                Extracts real-time supply chain shocks from Google News RSS & GDELT 2.0 to auto-feed the causal engine.
              </p>

              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={handleScrapeLiveWeb}
                  disabled={isScraping}
                  className="flex items-center justify-center gap-1.5 rounded border border-[#222222] bg-[#151f38] px-2.5 py-2 text-xs font-semibold text-[#f7f7f7] hover:border-[#38bdf8] hover:bg-[#1a2747] transition disabled:opacity-50 cursor-pointer"
                >
                  {isScraping ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-[#38bdf8]" />
                  ) : (
                    <Globe className="h-3.5 w-3.5 text-[#38bdf8]" />
                  )}
                  <span>{isScraping ? 'Scraping Web...' : '🕷️ Scrape Live Web'}</span>
                </button>

                <div className="flex flex-col gap-1">
                  <button
                    type="button"
                    onClick={handleAutoExtractTopNews}
                    disabled={isScraping || isAnalyzing}
                    className="flex items-center justify-center gap-1.5 rounded border border-[#00df8f]/40 bg-[#00df8f]/10 px-2.5 py-2 text-xs font-bold text-[#00df8f] hover:bg-[#00df8f]/20 transition disabled:opacity-50 cursor-pointer w-full"
                  >
                    <Sparkles className="h-3.5 w-3.5 text-[#00df8f]" />
                    <span>⚡ Auto-Extract & Simulate</span>
                  </button>
                  <div className="flex justify-end">
                    <span
                      className={`text-[9px] font-mono rounded px-1.5 py-0.5 border ${
                        apiMode === 'Live API'
                          ? 'bg-[#00df8f]/10 border-[#00df8f]/30 text-[#00df8f]'
                          : 'bg-[#666666]/10 border-[#666666]/30 text-[#a5a5a5]'
                      }`}
                    >
                      {apiMode}
                    </span>
                  </div>
                </div>
              </div>

              {scrapeNotification && (
                <div className="mt-2.5 text-[11px] text-[#00df8f] bg-[#00df8f]/10 border border-[#00df8f]/30 rounded px-2.5 py-1.5 flex items-center justify-between">
                  <span className="truncate font-medium">{scrapeNotification}</span>
                  <button
                    type="button"
                    onClick={() => setShowScrapedDrawer(!showScrapedDrawer)}
                    className="underline text-[10px] text-[#38bdf8] ml-2 shrink-0 hover:text-white cursor-pointer"
                  >
                    {showScrapedDrawer ? 'Hide Articles' : 'View Articles'}
                  </button>
                </div>
              )}

              {/* Expandable Verified Live Feed Drawer */}
              {showScrapedDrawer && (
                <div className="mt-3 space-y-2 border-t border-[#1e293b] pt-3 max-h-64 overflow-y-auto pr-1">
                  <div className="flex items-center justify-between text-[10px] text-[#64748b] uppercase font-semibold mb-1">
                    <span>Verified News Feed ({scrapedFeed.length} items)</span>
                    <span className="text-[#38bdf8]">Click any to Ingest</span>
                  </div>
                  {scrapedFeed.length === 0 ? (
                    <div className="rounded border border-dashed border-[#334155] bg-[#080d17] p-3 text-center text-xs text-[#94a3b8]">
                      No verified live news articles are currently available. Please retry later.
                    </div>
                  ) : (
                    scrapedFeed.map((art) => {
                      const pubDisplay = art.published_at
                        ? new Date(art.published_at).toLocaleString()
                        : art.pubDate;
                      const resolvedOrigUrl = art.original_url_resolved ? art.original_article_url : null;
                      const providerRedirectUrl = art.provider_url || art.url;
                      const badgeLabel =
                        art.verification_status === 'cached_verified'
                          ? 'Source & Date Validated (Cached)'
                          : 'Source & Date Validated (Live)';
                      const polarity = art.event_polarity || 'uncertain';
                      const occurrence = art.occurrence_type || 'unknown';
                      const eventGeo = art.event_geography || 'Unknown';
                      const scopeRel = art.counterverse_scope_relevance || art.geographic_relevance || 'Unknown';
                      const isConfirmedAdverse = polarity === 'adverse' && occurrence === 'observed';
                      const polarityClass =
                        polarity === 'adverse'
                          ? 'bg-[#ee0000]/15 text-[#ee0000] border-[#ee0000]/30'
                          : polarity === 'mitigating'
                          ? 'bg-[#00df8f]/15 text-[#00df8f] border-[#00df8f]/30'
                          : polarity === 'neutral'
                          ? 'bg-[#64748b]/20 text-[#cbd5e1] border-[#64748b]/40'
                          : 'bg-[#f5a623]/15 text-[#f5a623] border-[#f5a623]/30';
                      const safePubDomain =
                        art.publisher_domain && !art.publisher_domain.includes('news.google.com')
                          ? art.publisher_domain
                          : null;

                      return (
                        <div
                          key={art.id}
                          onClick={() => {
                            setIncidentText(art.title);
                            setActiveVector(art.vector);
                            setSelectedArticleContext({
                              title: art.title,
                              article_snippet: art.article_snippet || '',
                              publisher: art.publisher || art.source,
                              publisher_domain: safePubDomain,
                              published_at: art.published_at || null,
                              original_url: resolvedOrigUrl || providerRedirectUrl || null,
                              event_polarity: polarity,
                              occurrence_type: occurrence,
                              event_geography: eventGeo,
                              counterverse_scope_relevance: scopeRel,
                            });
                            setScrapeNotification(`Ingested (${badgeLabel} · ${polarity}/${occurrence}): "${art.title.slice(0, 38)}..."`);
                          }}
                          className={`cursor-pointer rounded border p-2.5 text-left transition hover:border-[#38bdf8] hover:bg-[#131d33] space-y-1 ${
                            incidentText === art.title
                              ? 'border-[#00df8f] bg-[#00df8f]/10'
                              : 'border-[#1e293b] bg-[#080d17]'
                          }`}
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1 text-[10px]">
                            <div className="flex flex-wrap items-center gap-1">
                              <span
                                className={`font-semibold px-1.5 py-0.5 rounded text-[9px] border ${
                                  art.verification_status === 'cached_verified'
                                    ? 'bg-[#f5a623]/15 text-[#f5a623] border-[#f5a623]/30'
                                    : 'bg-[#00df8f]/15 text-[#00df8f] border-[#00df8f]/30'
                                }`}
                              >
                                {badgeLabel} · {art.provider || 'RSS/GDELT'}
                              </span>
                              <span
                                className={`font-semibold px-1.5 py-0.5 rounded text-[9px] border uppercase ${polarityClass}`}
                                title="CounterVerse Model Estimate (event polarity)"
                              >
                                Polarity: {polarity}
                              </span>
                              <span
                                className="font-semibold px-1.5 py-0.5 rounded text-[9px] border border-[#38bdf8]/30 bg-[#38bdf8]/10 text-[#38bdf8] uppercase"
                                title="CounterVerse Model Estimate (observed vs potential)"
                              >
                                {occurrence}
                              </span>
                              <span
                                className="font-semibold px-1.5 py-0.5 rounded text-[9px] border border-[#64748b]/40 bg-[#1e293b] text-[#cbd5e1]"
                                title="Event Geography vs CounterVerse India Scope Relevance"
                              >
                                {eventGeo} · {scopeRel}
                              </span>
                            </div>
                            <span className="text-[#94a3b8] font-mono text-[9px]">
                              {isConfirmedAdverse
                                ? `CounterVerse Estimated Risk Score: ${art.disruptionScore}%`
                                : `CounterVerse Relevance: ${art.counterverse_relevance_score ?? art.disruptionScore}%`}
                            </span>
                          </div>
                          <p className="text-xs font-medium text-[#f1f5f9] leading-snug line-clamp-2">
                            {art.title}
                          </p>
                          <div className="flex flex-wrap items-center justify-between gap-2 text-[9.5px] text-[#94a3b8]">
                            <span>
                              {art.publisher || art.source}
                              {safePubDomain ? ` (${safePubDomain} · RSS metadata)` : ' (publisher domain unverified)'} · {pubDisplay}
                            </span>
                            {resolvedOrigUrl ? (
                              <a
                                href={resolvedOrigUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                onClick={(e) => e.stopPropagation()}
                                className="text-[#00df8f] underline hover:text-white"
                              >
                                Open original article
                              </a>
                            ) : providerRedirectUrl ? (
                              <span className="inline-flex items-center gap-2">
                                <span className="text-[#f5a623]">Original publisher URL unresolved</span>
                                <a
                                  href={providerRedirectUrl}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  onClick={(e) => e.stopPropagation()}
                                  className="text-[#38bdf8] underline hover:text-white"
                                >
                                  Open via Google News
                                </a>
                              </span>
                            ) : null}
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              )}
            </div>

            <div>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[10px] font-bold tracking-widest text-[#666666] uppercase">
                  ACTIVE INPUT HEADLINE / SIGNAL
                </span>
                <span className="text-[10px] text-[#00c8ff] font-mono">
                  {incidentText.length} chars
                </span>
              </div>
              <textarea
                id="incident-input"
                rows={3}
                value={incidentText}
                onChange={(e) => {
                  setIncidentText(e.target.value);
                  setAnalysisStatus('idle');
                }}
                placeholder="Enter live intelligence, customs alert, or trade headline..."
                className="w-full resize-none rounded-md border border-[#222222] bg-[#0b0b0b] p-3 text-xs text-[#f7f7f7] placeholder-[#666666] focus:border-[#00c8ff] focus:outline-none transition leading-relaxed font-sans"
              />
            </div>

            {/* Quick Samples (Synthetic Scenario Mode — Separate from Live News) */}
            <div>
              <span className="text-[10px] font-bold tracking-widest text-[#f5a623] uppercase block mb-1.5">
                SYNTHETIC SCENARIO MODE (Controlled Test Inputs — Not Live News)
              </span>
              <div className="flex flex-wrap gap-2">
                {PREDEFINED_SAMPLES.map((s) => (
                  <button
                    key={s.label}
                    type="button"
                    onClick={() => handleSelectSample(s)}
                    className={`rounded border px-2.5 py-1 text-xs font-medium transition ${
                      incidentText === s.text
                        ? 'border-[#00c8ff]/60 bg-[#00c8ff]/10 text-[#00c8ff]'
                        : 'border-[#222222] bg-[#0d0d0d] text-[#a5a5a5] hover:border-[#3a3a3a] hover:text-[#f7f7f7]'
                    }`}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Stress Vector Select */}
            <div>
              <label htmlFor="vector-select" className="sr-only">
                Stress Vector Category
              </label>
              <select
                id="vector-select"
                value={activeVector}
                onChange={(e) => setActiveVector(e.target.value)}
                className="w-full rounded border border-[#222222] bg-[#0b0b0b] px-3 py-2 text-xs text-[#f7f7f7] focus:border-[#00c8ff] focus:outline-none cursor-pointer"
              >
                <option value="">— Select Predefined Stress Vector —</option>
                {STRESS_VECTORS.map((v) => (
                  <option key={v} value={v}>
                    {v}
                  </option>
                ))}
              </select>
            </div>

            {/* Action Button */}
            <button
              type="submit"
              disabled={isAnalyzing}
              className="w-full flex items-center justify-center gap-2 rounded-md bg-[#ffffff] py-2.5 text-xs font-bold text-[#000000] hover:bg-[#eaeaea] transition shadow-[0_0_15px_rgba(255,255,255,0.15)] disabled:opacity-50"
            >
              {isAnalyzing ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin text-black" />
                  <span>Propagating Causal Network...</span>
                </>
              ) : (
                <>
                  <Compass className="h-4 w-4 text-black" />
                  <span>Analyze Disruption</span>
                </>
              )}
            </button>

            {/* Generate Decision Support Report Button */}
            <button
              type="button"
              disabled={isAnalyzing || isGeneratingReport}
              title="Generate Management Decision Support PDF Report"
              className="w-full flex items-center justify-center gap-2 rounded-md bg-[#f0f0f0] py-2.5 text-xs font-bold text-[#000000] hover:bg-[#e0e0e0] transition shadow-[0_0_15px_rgba(255,255,255,0.15)] disabled:opacity-50 mt-2 cursor-pointer"
              onClick={async () => {
                setIsGeneratingReport(true);
                try {
                  let generatedUrl: string | null = null;

                  // 1. Try server-side generation if live API is configured
                  if (isLiveApiConfigured()) {
                    try {
                      const report = await postReport({
                        headline: incidentText,
                        oem: selectedOEM.name,
                        engine: 'fast',
                      });
                      if (report && report.report_url) {
                        const backendBase = (import.meta.env.VITE_API_URL || 'http://localhost:8000').replace(/\/+$/, '');
                        generatedUrl = report.report_url.startsWith('http')
                          ? report.report_url
                          : `${backendBase}${report.report_url.startsWith('/') ? '' : '/'}${report.report_url}`;
                      }
                    } catch {
                      // Fallback to client-side generator below
                    }
                  }

                  // 2. Client-side PDF generator fallback
                  if (!generatedUrl) {
                    const blob = createClientPdfBlob({
                      incidentHeadline: incidentText,
                      stressVector: activeVector,
                      oemName: selectedOEM.name,
                      allocatedBaselineCr: selectedOEM.allocatedBaselineCr,
                      meanDropPct: meanDropPct,
                      p95DropPct: p95DropPct,
                      p95PCaRCr: currentP95PCaR,
                      directiveTitle:
                        activeAnalysis?.simulation?.event_verification_status === 'POTENTIAL'
                          ? 'Preparedness & Supplier Assessment'
                          : 'Monitor & Verify (Human Review Required)',
                      directiveDescription:
                        'Offline fallback: verify source corroboration and OEM procurement/BOM evidence before operational action.',
                      recommendedAction:
                        activeAnalysis?.simulation?.event_verification_status === 'POTENTIAL'
                          ? 'Preparedness & Supplier Assessment'
                          : 'Monitor & Verify (Human Review Required)',
                      eventVerificationStatus: activeAnalysis?.simulation?.event_verification_status || 'UNVERIFIED',
                      role: appMode === 'analyst' ? 'analyst' : 'officer',
                    });
                    generatedUrl = URL.createObjectURL(blob);
                  }

                  setReportUrl(generatedUrl);
                  setStatusMessage('Decision Support PDF Report generated successfully! Click download below.');
                  setAnalysisStatus('success');
                } catch {
                  setStatusMessage('Report generation failed. Please try again.');
                  setAnalysisStatus('error');
                } finally {
                  setIsGeneratingReport(false);
                }
              }}
            >
              {isGeneratingReport ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin text-black" />
                  <span>Generating Management Report...</span>
                </>
              ) : (
                <>
                  <FileText className="h-4 w-4 text-black" />
                  <span>Generate Decision Report</span>
                </>
              )}
            </button>
          </form>

          {/* Download Decision Report Button */}
          {reportUrl && (
            <a
              href={reportUrl}
              target="_blank"
              rel="noopener noreferrer"
              download={`counterverse_decision_report_${selectedOEM.name.toLowerCase().replace(/[^a-z0-9]+/g, '_')}.pdf`}
              className="w-full flex items-center justify-center gap-2 rounded-md bg-[#00df8f] py-2.5 text-xs font-bold text-[#000000] hover:bg-[#00c97e] transition shadow-[0_0_15px_rgba(0,223,143,0.3)] cursor-pointer no-underline"
            >
              <FileText className="h-4 w-4 text-black" />
              <span>Download Decision Report (PDF)</span>
            </a>
          )}

          {/* Feedback States */}
          {analysisStatus === 'success' && (
            <div className="flex items-center gap-2 rounded border border-[#00df8f]/30 bg-[#00df8f]/10 p-2.5 text-xs text-[#00df8f]">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{statusMessage}</span>
            </div>
          )}

          {analysisStatus === 'error' && (
            <div className="flex items-center gap-2 rounded border border-[#ee0000]/30 bg-[#ee0000]/10 p-2.5 text-xs text-[#ee0000]">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{statusMessage}</span>
            </div>
          )}

          {/* Executive CSCO Directive Card */}
          <div className="rounded-lg border border-[#00df8f]/30 bg-[#06120e] p-3.5 space-y-1">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-bold tracking-wider text-[#00df8f] uppercase">
                EXECUTIVE CSCO DIRECTIVE
              </span>
              {(!hasAnalyzed || activeAnalysis?.isOffline) && (
                <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1.5 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                  OFFLINE DEMO DATA
                </span>
              )}
            </div>
            <h3 className="text-sm font-bold text-[#f7f7f7]">
              {hasAnalyzed && activeAnalysis?.simulation?.csco_directive
                ? activeAnalysis.simulation.csco_directive.split(':')[0]
                : 'Qualify Dual Source'}
            </h3>
            <p className="text-xs text-[#a5a5a5] leading-relaxed">
              &ldquo;{hasAnalyzed && activeAnalysis?.simulation?.csco_directive
                ? activeAnalysis.simulation.csco_directive
                : 'Reduce single-origin dependency for critical semiconductor inputs.'}&rdquo;
            </p>
          </div>
        </div>

        {/* Right Column: Causal Supply Chain Flow Visualization (7 cols) */}
        <div className="lg:col-span-7">
          <SupplyChainFlow disruptedChoke="Shanghai Port" />
        </div>
      </section>

      {/* 4. KPI Cards Deck */}
      <section
        aria-label="High-Level Performance Indicators"
        className="grid grid-cols-2 md:grid-cols-5 gap-3"
      >
        {/* KPI 1 */}
        <div className="rounded-lg border border-[#ee0000]/30 bg-[#0c0606] p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] uppercase">
            <span>Incident Shock</span>
            <span className="h-1.5 w-1.5 rounded-full bg-[#ee0000]" />
          </div>
          <div className="mt-2 text-lg sm:text-xl font-bold text-[#ee0000] font-mono">
            {hasAnalyzed && activeAnalysis
              ? `${activeAnalysis.signal?.severity_label || activeAnalysis.simulation?.risk_label || 'Severe'} · ${Math.round((activeAnalysis.signal?.severity_score ?? activeAnalysis.simulation?.risk_score ?? 0.95) * 100)}%`
              : 'N/A (offline demo)'}
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-[#a5a5a5]">
              {hasAnalyzed && activeAnalysis?.vector ? `${activeAnalysis.vector} impact` : 'Export restriction impact'}
            </span>
            {(!hasAnalyzed || activeAnalysis?.isOffline) && (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                OFFLINE DEMO DATA
              </span>
            )}
          </div>
        </div>

        {/* KPI 2 */}
        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] uppercase">
            <span>SLM Confidence</span>
            <span className="h-1.5 w-1.5 rounded-full bg-[#00df8f]" />
          </div>
          <div className="mt-2 text-lg sm:text-xl font-bold text-[#f7f7f7] font-mono">
            {hasAnalyzed && activeAnalysis
              ? `${((activeAnalysis.signal?.confidence ?? 0.947) * 100).toFixed(1)}%`
              : 'N/A (offline demo)'}
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-[#00df8f]">
              {activeAnalysis && !activeAnalysis.isOffline ? 'Live Signal Grounded' : 'Qwen2.5 Grounded'}
            </span>
            {(!hasAnalyzed || activeAnalysis?.isOffline) && (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                OFFLINE DEMO DATA
              </span>
            )}
          </div>
        </div>

        {/* KPI 3 */}
        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] uppercase">
            <span>Component &amp; Region</span>
            <span className="h-1.5 w-1.5 rounded-full bg-[#00c8ff]" />
          </div>
          <div className="mt-2 text-lg sm:text-xl font-bold text-[#f7f7f7]">
            {hasAnalyzed && activeAnalysis
              ? `${activeAnalysis.signal?.component || 'ECU'} · ${activeAnalysis.signal?.region || 'India'}`
              : 'N/A (offline demo)'}
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-[#a5a5a5]">
              Choke: {hasAnalyzed && activeAnalysis ? activeAnalysis.signal?.choke_point || 'China Ga/Ge' : 'N/A (offline demo)'}
            </span>
            {(!hasAnalyzed || activeAnalysis?.isOffline) && (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                OFFLINE DEMO DATA
              </span>
            )}
          </div>
        </div>

        {/* KPI 4 */}
        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-4 flex flex-col justify-between">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] uppercase">
            <span>95% PCaR</span>
            <span className="h-1.5 w-1.5 rounded-full bg-[#1787ff]" />
          </div>
          <div className="mt-2 text-lg sm:text-xl font-bold text-[#00c8ff] font-mono">
            {formatCurrencyValue(currentP95PCaR, 'INR')}
          </div>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-[#a5a5a5]">{selectedOEM.name} Share</span>
            {(!hasAnalyzed || activeAnalysis?.isOffline) && (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                OFFLINE DEMO DATA
              </span>
            )}
          </div>
        </div>

        {/* KPI 5 */}
        <div className="rounded-lg border border-[#222222] bg-[#0b0b0b] p-4 flex flex-col justify-between min-h-[112px] col-span-2 md:col-span-1">
          <div className="flex items-center justify-between text-[11px] font-semibold text-[#666666] uppercase">
            <span>Mean Loss</span>
            <span className="h-1.5 w-1.5 rounded-full bg-[#f5a623]" />
          </div>
          <div className="mt-2 text-lg sm:text-xl font-bold text-[#f7f7f7] font-mono">
            {formatCurrencyValue(currentMeanLoss, 'INR')}
          </div>
          <p className="text-[10px] text-[#a5a5a5] mt-1">
            Portfolio quick-estimate basis (MC mean {portfolioMC.meanDropPct}%): exposed spend × mean drop × {SPOT_PREMIUM_MEAN} (mean of Uniform[1.3, 2.8])
          </p>
          <p className="text-[10px] font-mono text-[#94a3b8] mt-0.5">
            Incident drop rates (unsourced default, not used in PCaR): {meanDropPct}% mean / {p95DropPct}% P95
          </p>
          <div className="mt-1 flex items-center justify-between">
            <span className="text-[11px] text-[#a5a5a5]">Expected Baseline Draw</span>
            {(!hasAnalyzed || activeAnalysis?.isOffline) && (
              <span className="rounded bg-[#f5a623]/20 border border-[#f5a623]/40 px-1 py-0.5 text-[8px] font-mono font-bold text-[#f5a623]">
                OFFLINE DEMO DATA
              </span>
            )}
          </div>
        </div>
      </section>

      {/* 5. Phase 6: Mode-Specific Workspace (Decision Mode vs Analyst Mode) */}
      <section aria-label="Mode Specific Operations" className="pt-2">
        {appMode === 'decision' ? (
          <DecisionModeView
            selectedOEM={selectedOEM}
            incidentText={incidentText}
            activeVector={activeVector}
            activeAnalysis={activeAnalysis}
            p95DropPct={portfolioMC.p95DropPct}
            meanDropPct={portfolioMC.meanDropPct}
            currentP95PCaR={currentP95PCaR}
            onSelectEvent={(headline, vector) => {
              setIncidentText(headline);
              setActiveVector(vector);
            }}
          />
        ) : (
          <AnalystModeView
            selectedOEM={selectedOEM}
            incidentText={incidentText}
            activeVector={activeVector}
            activeAnalysis={activeAnalysis}
            p95DropPct={p95DropPct}
            meanDropPct={meanDropPct}
            currentP95PCaR={currentP95PCaR}
            currentMeanLoss={currentMeanLoss}
          />
        )}
      </section>
      {/* 6. Optional Operational Inventory Simulation (Module F) */}
      <OperationalSimulationPanel
        selectedOEM={selectedOEM}
        activeAnalysis={activeAnalysis}
        onSimulationComplete={onOperationalSimComplete}
      />
    </div>
  );
};
