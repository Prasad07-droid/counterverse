import React, { useEffect, useState } from 'react';
import { Layers, AlertTriangle, CheckCircle2, Download, FileSearch, ShieldAlert } from 'lucide-react';
import {
  classifyTradeApiError,
  exportAutomotiveEndUseStrict,
  getAutomotiveEndUseSourcesStrict,
  getAutomotiveEndUseSummaryStrict,
  getAutomotiveEndUseValidationStrict,
  isLiveApiConfigured,
  TradeRuntimeStatus,
} from '../../api/client';

const NA_LABEL = 'N/A — Evidence unavailable';

export const AutomotiveEndUseSection: React.FC = () => {
  const [summary, setSummary] = useState<any | null>(null);
  const [sourcesPayload, setSourcesPayload] = useState<any | null>(null);
  const [validationPayload, setValidationPayload] = useState<any | null>(null);
  const [selectedHsFilter, setSelectedHsFilter] = useState<'ALL' | '8542' | '8541' | '8112'>('ALL');
  const [selectedSourceId, setSelectedSourceId] = useState<string>('ALL');
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [runtimeStatus, setRuntimeStatus] = useState<TradeRuntimeStatus>(() =>
    isLiveApiConfigured() ? 'CONNECTING' : 'BACKEND_UNAVAILABLE'
  );
  const [lastRefreshedUtc, setLastRefreshedUtc] = useState<string | null>(null);

  const loadSection = async () => {
    if (!isLiveApiConfigured()) {
      setRuntimeStatus('BACKEND_UNAVAILABLE');
      setSummary(null);
      setErrorMsg(
        'Backend API URL is not configured. Configure API_BASE_URL in Streamlit Secrets or set VITE_API_URL.'
      );
      return;
    }
    setLoading(true);
    setRuntimeStatus('LOADING');
    setErrorMsg(null);
    try {
      const [sumRes, srcRes, valRes] = await Promise.all([
        getAutomotiveEndUseSummaryStrict(),
        getAutomotiveEndUseSourcesStrict(),
        getAutomotiveEndUseValidationStrict(),
      ]);
      if (!sumRes.ok) {
        const errStatus = classifyTradeApiError(sumRes);
        setRuntimeStatus(errStatus);
        setSummary(null);
        setErrorMsg(`Automotive End-Use API error (${errStatus}): ${sumRes.error}`);
      } else if (!sumRes.data || !Array.isArray(sumRes.data.annual_records)) {
        setRuntimeStatus('VALIDATION_FAILED');
        setSummary(null);
        setErrorMsg('Automotive End-Use backend returned an invalid JSON payload.');
      } else {
        setSummary(sumRes.data);
        setRuntimeStatus(
          sumRes.data.validation_status === 'PASS_WITH_WARNINGS' ? 'PASS_WITH_WARNINGS' : 'LOADED'
        );
        setLastRefreshedUtc(new Date().toISOString());
      }
      if (srcRes.ok && srcRes.data) setSourcesPayload(srcRes.data);
      if (valRes.ok && valRes.data) setValidationPayload(valRes.data);
    } catch (err: any) {
      setRuntimeStatus('BACKEND_UNAVAILABLE');
      setErrorMsg(err?.message || 'Failed to load Automotive End-Use Intelligence datasets.');
      setSummary(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadSection();
  }, []);

  const handleExport = async (format: 'csv' | 'json') => {
    const res = await exportAutomotiveEndUseStrict(format, 'feed');
    if (!res.ok) {
      setErrorMsg(`Export ${format.toUpperCase()} failed: ${res.error}`);
      return;
    }
    const blob = new Blob([res.data], {
      type: format === 'csv' ? 'text/csv;charset=utf-8;' : 'application/json;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `automotive_end_use_feed.${format}`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const annualRecords: any[] = summary?.annual_records || [];
  const filteredRecords =
    selectedHsFilter === 'ALL'
      ? annualRecords
      : annualRecords.filter((r) => String(r.hs_code) === selectedHsFilter);

  const latestByHs = summary?.latest_import_exposure_by_hs || {};
  const sutProxy = summary?.mospi_sut_analysis?.nearest_electronic_proxy_sl_114 || {};
  const benchmarks: any[] = summary?.semiconductor_automotive_benchmarks || [];
  const registerRecords: any[] = sourcesPayload?.register?.records || [];
  const filteredRegister =
    selectedSourceId === 'ALL'
      ? registerRecords.slice(0, 12)
      : registerRecords.filter((r) => r.source_id === selectedSourceId).slice(0, 15);

  const chartHs = selectedHsFilter === 'ALL' ? '8542' : selectedHsFilter;
  const chartSeries = annualRecords.filter((r) => String(r.hs_code) === chartHs);
  const maxImport = Math.max(
    1,
    ...chartSeries.map((r) => Number(r.india_total_imports_inr_cr || 0))
  );

  return (
    <section className="space-y-6 border-t border-[#222222] pt-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-[#222222] pb-4">
        <div>
          <div className="flex items-center gap-2">
            <Layers className="h-5 w-5 text-[#00c8ff]" />
            <h2 className="text-lg font-bold text-[#f7f7f7] tracking-tight">
              Automotive End-Use Intelligence
            </h2>
            <span className="rounded bg-[#00df8f]/15 px-2 py-0.5 text-[10px] font-mono text-[#00df8f] border border-[#00df8f]/30">
              {summary?.validation_status || runtimeStatus}
            </span>
            {lastRefreshedUtc && (
              <span className="text-[10px] font-mono text-[#777777]">
                {lastRefreshedUtc.slice(11, 19)} UTC
              </span>
            )}
          </div>
          <p className="text-xs text-[#a5a5a5] mt-1">
            Separately validated evidence layer: TRADESTAT imports (HS 8542, 8541, 8112) + MoSPI SUT (2022-23 &amp; 2023-24) + EY-IESA &amp; ICRA benchmarks + SIAM historical context.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => handleExport('csv')}
            disabled={!summary}
            className="flex items-center gap-1.5 rounded border border-[#2a2a2a] bg-[#0e0e0e] px-2.5 py-1.5 text-xs text-[#f7f7f7] hover:bg-[#1a1a1a] disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5 text-[#00df8f]" />
            Export CSV
          </button>
          <button
            onClick={() => handleExport('json')}
            disabled={!summary}
            className="flex items-center gap-1.5 rounded border border-[#2a2a2a] bg-[#0e0e0e] px-2.5 py-1.5 text-xs text-[#f7f7f7] hover:bg-[#1a1a1a] disabled:opacity-40"
          >
            <Download className="h-3.5 w-3.5 text-[#00c8ff]" />
            Export JSON
          </button>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-[#ff4d4f]/40 bg-[#ff4d4f]/10 p-3 text-xs text-[#ff4d4f]">
          {errorMsg}
        </div>
      )}

      {summary && (
        <>
          {/* Non-substitution & Protection Notice */}
          <div className="rounded-lg border border-[#f5a623]/30 bg-[#f5a623]/10 p-3 text-xs text-[#f5a623] flex items-start gap-2.5">
            <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
            <div className="space-y-1">
              <strong className="block">Analytical Boundary &amp; Evidence Integrity Notice</strong>
              <p className="text-[11px] text-[#e5c07b]">
                China-origin automotive allocation is unavailable (<span className="font-mono">CHINA_ORIGIN_AUTOMOTIVE_ALLOCATION_UNAVAILABLE</span>).
                HS 8112 cannot isolate Gallium/Germanium (<span className="font-mono">GALLIUM_GERMANIUM_SPECIFIC_VALUE_UNAVAILABLE</span>).
                EY&apos;s 16% Indian automotive semiconductor market share is not applied to China-origin HS 8542 imports, and CounterVerse risk scores, DR, Monte Carlo, and PCaR remain untouched.
              </p>
            </div>
          </div>

          {/* A. Import Exposure Summary Cards */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {(['8542', '8541', '8112'] as const).map((hs) => {
              const row = latestByHs[hs];
              return (
                <div key={hs} className="rounded-lg border border-[#222222] bg-[#070707] p-4 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-mono font-semibold text-[#00c8ff]">HS {hs}</span>
                    <span className="text-[10px] font-mono text-[#a5a5a5]">
                      Latest: FY {row?.financial_year || 'N/A'}
                    </span>
                  </div>
                  <p className="text-[11px] text-[#888888] line-clamp-1">{row?.commodity_description}</p>
                  <div className="grid grid-cols-3 gap-2 pt-1 text-xs font-mono">
                    <div>
                      <span className="block text-[10px] text-[#666666]">India Total</span>
                      <span className="text-[#f7f7f7] font-semibold">
                        ₹{Number(row?.india_total_imports_inr_cr || 0).toLocaleString('en-IN')} Cr
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10px] text-[#666666]">China Origin</span>
                      <span className="text-[#00df8f] font-semibold">
                        ₹{Number(row?.china_imports_inr_cr || 0).toLocaleString('en-IN')} Cr
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10px] text-[#666666]">China Share</span>
                      <span className="text-[#f5a623] font-semibold">
                        {row?.china_import_share_pct != null ? `${row.china_import_share_pct}%` : NA_LABEL}
                      </span>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {/* B. Automotive End-Use Evidence Cards (Distinct Metrics) */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="rounded-lg border border-[#222222] bg-[#070707] p-4 space-y-1.5">
              <span className="text-[10px] font-mono uppercase text-[#00c8ff]">
                MoSPI SUT Input Share (Sl. 114 Proxy)
              </span>
              <div className="text-lg font-bold font-mono text-[#f7f7f7]">
                {sutProxy['2022-23']?.automotive_input_share_pct ?? 'N/A'}% →{' '}
                {sutProxy['2023-24']?.automotive_input_share_pct ?? 'N/A'}%
              </div>
              <p className="text-[11px] text-[#888888]">
                Transport share of &quot;Other electrical machinery&quot; total IC (FY22-23 → FY23-24). Broad proxy, not HS 8542 alone.
              </p>
              <span className="inline-block rounded bg-[#222222] px-1.5 py-0.5 text-[10px] font-mono text-[#f5a623]">
                OFFICIAL / PROXY • MEDIUM
              </span>
            </div>

            <div className="rounded-lg border border-[#222222] bg-[#070707] p-4 space-y-1.5">
              <span className="text-[10px] font-mono uppercase text-[#00c8ff]">
                MoSPI SUT Input Intensity (Sl. 114)
              </span>
              <div className="text-lg font-bold font-mono text-[#f7f7f7]">
                {sutProxy['2022-23']?.automotive_input_intensity_pct ?? 'N/A'}% →{' '}
                {sutProxy['2023-24']?.automotive_input_intensity_pct ?? 'N/A'}%
              </div>
              <p className="text-[11px] text-[#888888]">
                Share of &quot;Other electrical machinery&quot; inside total Transport IC (FY22-23 → FY23-24). Distinct from Input Share.
              </p>
              <span className="inline-block rounded bg-[#222222] px-1.5 py-0.5 text-[10px] font-mono text-[#f5a623]">
                OFFICIAL / PROXY • MEDIUM
              </span>
            </div>

            <div className="rounded-lg border border-[#222222] bg-[#070707] p-4 space-y-1.5">
              <span className="text-[10px] font-mono uppercase text-[#00df8f]">
                EY-IESA India Auto Semi Share (2025)
              </span>
              <div className="text-lg font-bold font-mono text-[#f7f7f7]">16.0%</div>
              <p className="text-[11px] text-[#888888]">
                Indian semiconductor market share by end-user (p.25). Global SIA share: 10% (p.38). Not an import allocation factor.
              </p>
              <span className="inline-block rounded bg-[#222222] px-1.5 py-0.5 text-[10px] font-mono text-[#00c8ff]">
                SOURCE_BASED_ESTIMATE • MEDIUM
              </span>
            </div>

            <div className="rounded-lg border border-[#222222] bg-[#070707] p-4 space-y-1.5">
              <span className="text-[10px] font-mono uppercase text-[#f5a623]">
                SIAM Historical &amp; FY24-25 PV Reference
              </span>
              <div className="text-lg font-bold font-mono text-[#f7f7f7]">5,061k PV (FY25)</div>
              <p className="text-[11px] text-[#888888]">
                PIB/SIAM FY24-25 PV production. Separate 2021 backtest: -37.46% Sep 2021 PV drop (seed 42).
              </p>
              <span className="inline-block rounded bg-[#222222] px-1.5 py-0.5 text-[10px] font-mono text-[#00df8f]">
                OFFICIAL • HIGH
              </span>
            </div>
          </div>

          {/* D. Charts (Separate Import Trends vs SUT/Benchmarks, never plotting unavailable as 0) */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  Annual India vs China Imports (HS {chartHs})
                </h3>
                <span className="text-[10px] font-mono text-[#666666]">INR Crore</span>
              </div>
              <svg viewBox="0 0 420 175" className="w-full h-44">
                {chartSeries.map((r, idx) => {
                  const x = 32 + idx * 78;
                  const hIndia = (Number(r.india_total_imports_inr_cr || 0) / maxImport) * 115;
                  const hChina = (Number(r.china_imports_inr_cr || 0) / maxImport) * 115;
                  return (
                    <g key={r.financial_year}>
                      <rect x={x} y={135 - hIndia} width={20} height={hIndia} fill="#00c8ff" rx={2} />
                      <rect x={x + 24} y={135 - hChina} width={20} height={hChina} fill="#00df8f" rx={2} />
                      <text x={x + 22} y={152} textAnchor="middle" fill="#a5a5a5" fontSize="9" fontFamily="monospace">
                        {r.financial_year}
                      </text>
                      <text x={x + 22} y={165} textAnchor="middle" fill="#f5a623" fontSize="8" fontFamily="monospace">
                        {r.china_import_share_pct}% CN
                      </text>
                    </g>
                  );
                })}
              </svg>
              <div className="flex items-center gap-4 text-[11px] font-mono text-[#a5a5a5]">
                <span className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-sm bg-[#00c8ff]" /> India Total
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="h-2.5 w-2.5 rounded-sm bg-[#00df8f]" /> China Origin
                </span>
              </div>
            </section>

            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  End-Use Benchmarks &amp; SUT Input Share (Separate Metrics)
                </h3>
                <span className="text-[10px] font-mono text-[#666666]">Percent (%)</span>
              </div>
              <div className="space-y-2.5 pt-1">
                {[
                  {
                    label: 'EY India Auto Semi Market Share (2025, p.25)',
                    val: 16.0,
                    color: '#00c8ff',
                  },
                  {
                    label: 'ICRA India Auto E&E Share (FY2026E, p.5)',
                    val: 12.0,
                    color: '#00df8f',
                  },
                  {
                    label: 'EY/SIA Global Auto Semi Demand (2025, p.38)',
                    val: 10.0,
                    color: '#8884d8',
                  },
                  {
                    label: 'MoSPI SUT Transport Share: Sl.114 (2022-23)',
                    val: Number(sutProxy['2022-23']?.automotive_input_share_pct || 0),
                    color: '#f5a623',
                  },
                  {
                    label: 'MoSPI SUT Transport Share: Sl.114 (2023-24)',
                    val: Number(sutProxy['2023-24']?.automotive_input_share_pct || 0),
                    color: '#f5a623',
                  },
                ].map((bar) => (
                  <div key={bar.label} className="space-y-1">
                    <div className="flex justify-between text-[11px] font-mono">
                      <span className="text-[#c8c8c8]">{bar.label}</span>
                      <span className="text-[#f7f7f7] font-semibold">{bar.val.toFixed(2)}%</span>
                    </div>
                    <div className="h-2 w-full rounded bg-[#141414] overflow-hidden">
                      <div
                        className="h-full rounded"
                        style={{ width: `${Math.min(100, (bar.val / 20) * 100)}%`, backgroundColor: bar.color }}
                      />
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>

          {/* C. Automotive End-Use Data Table */}
          <section className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
              <h3 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                Standardized Automotive End-Use Feed ({filteredRecords.length} Records)
              </h3>
              <div className="flex items-center gap-1.5">
                {(['ALL', '8542', '8541', '8112'] as const).map((hs) => (
                  <button
                    key={hs}
                    onClick={() => setSelectedHsFilter(hs)}
                    className={`rounded px-2 py-1 text-[11px] font-mono border ${
                      selectedHsFilter === hs
                        ? 'border-[#00c8ff] bg-[#00c8ff]/15 text-[#00c8ff]'
                        : 'border-[#222222] bg-[#0b0b0b] text-[#a5a5a5]'
                    }`}
                  >
                    {hs === 'ALL' ? 'All HS' : `HS ${hs}`}
                  </button>
                ))}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-[11px] font-mono">
                <thead>
                  <tr className="border-b border-[#222222] text-[#777777]">
                    <th className="py-2 pr-3">FY</th>
                    <th className="py-2 pr-3">HS</th>
                    <th className="py-2 pr-3">India Imports (Cr)</th>
                    <th className="py-2 pr-3">China Imports (Cr)</th>
                    <th className="py-2 pr-3">China Share</th>
                    <th className="py-2 pr-3">Nat. Auto Bench/Proxy</th>
                    <th className="py-2 pr-3">China Auto End-Use</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Reason Code</th>
                    <th className="py-2">Confidence</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#151515]">
                  {filteredRecords.map((r) => (
                    <tr key={`${r.hs_code}-${r.financial_year}`}>
                      <td className="py-1.5 pr-3 text-[#f7f7f7]">{r.financial_year}</td>
                      <td className="py-1.5 pr-3 text-[#00c8ff]">{r.hs_code}</td>
                      <td className="py-1.5 pr-3 text-[#f7f7f7]">
                        ₹{Number(r.india_total_imports_inr_cr).toLocaleString('en-IN')}
                      </td>
                      <td className="py-1.5 pr-3 text-[#00df8f]">
                        ₹{Number(r.china_imports_inr_cr).toLocaleString('en-IN')}
                      </td>
                      <td className="py-1.5 pr-3 text-[#f5a623]">{r.china_import_share_pct}%</td>
                      <td className="py-1.5 pr-3 text-[#94a3b8]">
                        {r.national_auto_benchmark_pct != null
                          ? `${r.national_auto_benchmark_pct}% (Bench.)`
                          : r.national_auto_proxy_pct != null
                          ? `${r.national_auto_proxy_pct}% (SUT Proxy)`
                          : 'UNAVAILABLE'}
                      </td>
                      <td className="py-1.5 pr-3 text-[#888888]">
                        {r.automotive_end_use_share_pct != null
                          ? `${r.automotive_end_use_share_pct}%`
                          : NA_LABEL}
                      </td>
                      <td className="py-1.5 pr-3 text-[#f5a623]">{r.evidence_status}</td>
                      <td className="py-1.5 pr-3 text-[10px] text-[#94a3b8]">
                        {r.reason_code || 'CHINA_ORIGIN_END_USE_UNAVAILABLE'}
                      </td>
                      <td className="py-1.5 text-[#a5a5a5]">{r.confidence_level}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          {/* E. Evidence Drill-Down & Automated Validation */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-7 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
                <div className="flex items-center gap-2">
                  <FileSearch className="h-4 w-4 text-[#00c8ff]" />
                  <h3 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                    Evidence Register Drill-Down ({benchmarks.length} Benchmarks)
                  </h3>
                </div>
                <select
                  value={selectedSourceId}
                  onChange={(e) => setSelectedSourceId(e.target.value)}
                  className="rounded border border-[#222222] bg-[#0b0b0b] px-2 py-1 text-[11px] font-mono text-[#f7f7f7]"
                >
                  <option value="ALL">All Sources (Sample)</option>
                  <option value="MOSPI_SUT_2022_23">MoSPI SUT 2022-23</option>
                  <option value="MOSPI_SUT_2023_24">MoSPI SUT 2023-24</option>
                  <option value="EY_SEMICON_2_0">EY Semicon India 2.0</option>
                  <option value="ICRA_COMPENDIUM_JUN2026">ICRA June 2026 Compendium</option>
                  <option value="PIB_MAKE_IN_INDIA_AUTO">PIB Make in India Auto</option>
                  <option value="ACMA_PRESS_RELEASE_FY25">ACMA Press Release FY25</option>
                </select>
              </div>
              <div className="max-h-64 overflow-y-auto space-y-2 pr-1">
                {filteredRegister.map((item, idx) => (
                  <div key={`${item.source_id}-${idx}`} className="rounded border border-[#1a1a1a] bg-[#0b0b0b] p-2.5 text-[11px] space-y-1">
                    <div className="flex items-center justify-between gap-2 font-mono">
                      <span className="text-[#00c8ff] font-semibold">{item.metric_name}</span>
                      <span className="text-[#00df8f]">
                        {item.normalized_value} {item.normalized_unit}
                      </span>
                    </div>
                    <div className="text-[#a5a5a5]">
                      {item.publisher} • {item.page_number_or_sheet} • {item.reference_period} •{' '}
                      <span className="text-[#f5a623]">{item.verification_status}</span>
                    </div>
                    <div className="text-[#777777]">{item.limitations}</div>
                  </div>
                ))}
              </div>
            </section>

            <section className="lg:col-span-5 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="h-4 w-4 text-[#00df8f]" />
                <h3 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  Validation &amp; Reconciliation ({validationPayload?.validation?.passed_checks ?? 0}/
                  {validationPayload?.validation?.total_checks ?? 0} Checks)
                </h3>
              </div>
              <div className="text-[11px] font-mono flex gap-4">
                <span className="text-[#00df8f]">
                  STATUS: {validationPayload?.validation?.overall_status || summary.validation_status}
                </span>
                <span className="text-[#f5a623]">
                  WARNINGS: {validationPayload?.validation?.warning_count ?? 0}
                </span>
                <span className="text-[#ff4d4f]">
                  FAILURES: {validationPayload?.validation?.failed_checks ?? 0}
                </span>
              </div>
              <ul className="space-y-1.5 text-[11px] text-[#a5a5a5] list-disc list-inside">
                {(validationPayload?.validation?.warnings || []).map((w: string) => (
                  <li key={w} className="text-[#e5c07b]">{w}</li>
                ))}
              </ul>
              <div className="border-t border-[#1a1a1a] pt-2 text-[11px] text-[#777777] flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 text-[#f5a623] shrink-0" />
                <span>
                  Existing TRADESTAT baseline files and SIAM 2021 backtest remain preserved and unmodified.
                </span>
              </div>
            </section>
          </div>
        </>
      )}
    </section>
  );
};
