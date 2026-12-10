import React, { useEffect, useState } from 'react';
import { Database, AlertTriangle, CheckCircle2, Download, Globe2, RefreshCw } from 'lucide-react';
import {
  classifyTradeApiError,
  getTradestatSummaryStrict,
  getTradestatValidationStrict,
  isLiveApiConfigured,
  TradeRuntimeStatus,
} from '../../api/client';
import { AutomotiveEndUseSection } from './AutomotiveEndUseSection';

interface AnnualSeriesRow {
  financial_year: string;
  china_import_inr_crore: number | null;
  india_total_import_inr_crore: number | null;
  china_share_pct: number | null;
  yoy_growth_pct: number | null;
  data_status: string;
  source_file?: string;
}

export const TradeStatView: React.FC = () => {
  const [selectedHs, setSelectedHs] = useState<'8542' | '8541' | '8112'>('8542');
  const [selectedFy, setSelectedFy] = useState<string>('ALL');
  const [summary, setSummary] = useState<any | null>(null);
  const [validation, setValidation] = useState<any | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [runtimeStatus, setRuntimeStatus] = useState<TradeRuntimeStatus>(() =>
    isLiveApiConfigured() ? 'CONNECTING' : 'BACKEND_UNAVAILABLE'
  );
  const [lastRefreshedUtc, setLastRefreshedUtc] = useState<string | null>(null);

  const loadData = async () => {
    if (!isLiveApiConfigured()) {
      setRuntimeStatus('BACKEND_UNAVAILABLE');
      setSummary(null);
      setErrorMsg(
        'Backend API URL is not configured for this deployed site. Configure API_BASE_URL in Streamlit Secrets or set VITE_API_URL.'
      );
      return;
    }

    setLoading(true);
    setRuntimeStatus('LOADING');
    setErrorMsg(null);
    try {
      const [sumRes, valRes] = await Promise.all([
        getTradestatSummaryStrict(),
        getTradestatValidationStrict(),
      ]);
      if (!sumRes.ok) {
        const errStatus = classifyTradeApiError(sumRes);
        setRuntimeStatus(errStatus);
        setSummary(null);
        setErrorMsg(`TRADESTAT backend error (${errStatus}): ${sumRes.error}`);
      } else if (!sumRes.data || typeof sumRes.data !== 'object' || !sumRes.data.by_hs) {
        setRuntimeStatus('VALIDATION_FAILED');
        setSummary(null);
        setErrorMsg('TRADESTAT backend returned an invalid or incomplete JSON payload.');
      } else {
        setSummary(sumRes.data);
        const valStatus = sumRes.data?.validation_summary?.overall_status;
        setRuntimeStatus(valStatus === 'PASS_WITH_WARNINGS' ? 'PASS_WITH_WARNINGS' : 'LOADED');
        setLastRefreshedUtc(new Date().toISOString());
      }
      if (valRes.ok && valRes.data) {
        setValidation(valRes.data);
      }
    } catch (err: any) {
      setRuntimeStatus('BACKEND_UNAVAILABLE');
      setErrorMsg(err?.message || 'Failed to fetch TRADESTAT datasets from backend.');
      setSummary(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const hsBlock = summary?.by_hs?.[selectedHs];
  const allRows: AnnualSeriesRow[] = hsBlock?.annual_series || [];
  const rows = selectedFy === 'ALL' ? allRows : allRows.filter((r) => r.financial_year === selectedFy);
  const overallStatus = summary?.validation_summary?.overall_status || 'UNAVAILABLE';
  const xref = summary?.comtrade_cross_reference;

  const handleExportCsv = () => {
    if (!rows.length) return;
    const headers = [
      'hs_code',
      'financial_year',
      'china_import_inr_crore',
      'india_total_import_inr_crore',
      'china_share_pct',
      'yoy_growth_pct',
      'data_status',
      'source_file',
    ];
    const lines = [
      headers.join(','),
      ...rows.map((r) =>
        [
          selectedHs,
          r.financial_year,
          r.china_import_inr_crore ?? '',
          r.india_total_import_inr_crore ?? '',
          r.china_share_pct ?? '',
          r.yoy_growth_pct ?? '',
          r.data_status,
          r.source_file ?? '',
        ].join(',')
      ),
    ];
    const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `tradestat_hs${selectedHs}_china_india.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  // SVG Trend Chart Geometry
  const chartW = 560;
  const chartH = 150;
  const pad = 28;
  const maxVal = Math.max(
    1,
    ...allRows.map((r) => Math.max(r.china_import_inr_crore || 0, r.india_total_import_inr_crore || 0))
  );
  const toPts = (vals: number[]) =>
    vals
      .map((v, i) => {
        const x = pad + (allRows.length <= 1 ? 0 : (i / (allRows.length - 1)) * (chartW - pad * 2));
        const y = chartH - pad - (v / maxVal) * (chartH - pad * 2);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(' ');

  return (
    <div className="space-y-6 pb-8">
      {/* A. Import Overview */}
      <section className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#1a1a1a] pb-3">
          <div className="flex items-center gap-2">
            <Globe2 className="h-4 w-4 text-[#00c8ff]" />
            <h1 className="text-sm font-semibold text-[#f7f7f7]">
              Official TRADESTAT Indian Import Intelligence (China-Focused)
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded border px-2 py-0.5 text-[10px] font-mono ${
                runtimeStatus === 'PASS_WITH_WARNINGS' || runtimeStatus === 'LOADED'
                  ? 'border-[#00df8f]/40 bg-[#00df8f]/10 text-[#00df8f]'
                  : runtimeStatus === 'LOADING' || runtimeStatus === 'CONNECTING'
                  ? 'border-[#00c8ff]/40 bg-[#00c8ff]/10 text-[#00c8ff]'
                  : 'border-[#f5a623]/40 bg-[#f5a623]/10 text-[#f5a623]'
              }`}
            >
              {summary ? `STATUS: ${overallStatus}` : runtimeStatus}
            </span>
            {lastRefreshedUtc && (
              <span className="text-[10px] font-mono text-[#777777]">
                Live Backend · {lastRefreshedUtc.slice(11, 19)} UTC
              </span>
            )}
            <button
              type="button"
              onClick={() => void loadData()}
              disabled={loading}
              className="flex items-center gap-1 rounded border border-[#333333] bg-[#111111] px-2.5 py-1 text-[11px] font-mono text-[#f7f7f7] hover:bg-[#1a1a1a] cursor-pointer"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
            <button
              type="button"
              onClick={handleExportCsv}
              disabled={!rows.length}
              className="flex items-center gap-1 rounded border border-[#00c8ff]/40 bg-[#00c8ff]/10 px-2.5 py-1 text-[11px] font-mono text-[#00c8ff] hover:bg-[#00c8ff]/20 disabled:opacity-40 cursor-pointer"
            >
              <Download className="h-3 w-3" />
              Export CSV
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[#888888] font-mono">HS Code (Separate):</span>
            {(['8542', '8541', '8112'] as const).map((code) => (
              <button
                key={code}
                type="button"
                onClick={() => setSelectedHs(code)}
                className={`rounded px-2.5 py-1 font-mono text-[11px] border cursor-pointer ${
                  selectedHs === code
                    ? 'border-[#00c8ff] bg-[#00c8ff]/15 text-[#00c8ff]'
                    : 'border-[#252525] bg-[#111111] text-[#a5a5a5]'
                }`}
              >
                HS {code}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-[#888888] font-mono">Financial Year:</span>
            <select
              value={selectedFy}
              onChange={(e) => setSelectedFy(e.target.value)}
              className="rounded border border-[#252525] bg-[#111111] px-2 py-1 font-mono text-[11px] text-[#f7f7f7]"
            >
              <option value="ALL">All FYs (2021-22 to 2025-26)</option>
              <option value="2022-23">FY 2022-23</option>
              <option value="2023-24">FY 2023-24</option>
              <option value="2024-25">FY 2024-25</option>
              <option value="2025-26">FY 2025-26</option>
            </select>
          </div>
        </div>

        {errorMsg && (
          <div className="rounded border border-[#f5a623]/40 bg-[#f5a623]/10 p-3 text-xs text-[#f5a623]">
            {errorMsg}
          </div>
        )}
      </section>

      {summary && (
        <>
          {/* B & C: China Import Trends + India vs China */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  HS {selectedHs} Annual Import Trend (₹ Crore, Apr–Mar FY)
                </h2>
                <span className="text-[10px] font-mono text-[#888888]">
                  Blue: India Total · Green: China
                </span>
              </div>
              {allRows.length > 0 ? (
                <svg viewBox={`0 0 ${chartW} ${chartH}`} className="w-full h-40 bg-[#0b0b0b] rounded border border-[#1a1a1a]">
                  <polyline
                    fill="none"
                    stroke="#00c8ff"
                    strokeWidth="2"
                    points={toPts(allRows.map((r) => r.india_total_import_inr_crore || 0))}
                  />
                  <polyline
                    fill="none"
                    stroke="#00df8f"
                    strokeWidth="2"
                    points={toPts(allRows.map((r) => r.china_import_inr_crore || 0))}
                  />
                </svg>
              ) : (
                <p className="text-xs text-[#888888]">No records available.</p>
              )}
              <p className="text-[11px] text-[#888888]">
                Monthly Data Status: <span className="text-[#f5a623] font-mono">{summary.monthly_status?.available ? 'Available' : 'Not Available (0 monthly workbooks uploaded)'}</span>
              </p>
            </section>

            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <h2 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                India vs China Import Exposure — HS {selectedHs} (INR Crore)
              </h2>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="border-b border-[#222222] text-[#888888]">
                    <tr>
                      <th className="py-1.5">FY</th>
                      <th className="py-1.5">China (₹ Cr)</th>
                      <th className="py-1.5">India Total (₹ Cr)</th>
                      <th className="py-1.5">China Share</th>
                      <th className="py-1.5">China YoY</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#161616] text-[#e0e0e0]">
                    {rows.map((r) => (
                      <tr key={r.financial_year}>
                        <td className="py-1.5">{r.financial_year}</td>
                        <td className="py-1.5 text-[#00df8f]">{r.china_import_inr_crore?.toLocaleString('en-IN') ?? 'N/A'}</td>
                        <td className="py-1.5 text-[#00c8ff]">{r.india_total_import_inr_crore?.toLocaleString('en-IN') ?? 'N/A'}</td>
                        <td className="py-1.5">{r.china_share_pct != null ? `${r.china_share_pct}%` : 'N/A'}</td>
                        <td className="py-1.5">{r.yoy_growth_pct != null ? `${r.yoy_growth_pct}%` : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </div>

          {/* D & E: HS 8112 Warning + Provenance & Comtrade Cross-Reference */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-[#f5a623]" />
                <h2 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  HS Classification &amp; HS 8112 Broad-Category Disclosure
                </h2>
              </div>
              <p className="text-xs text-[#f5a623] bg-[#f5a623]/10 border border-[#f5a623]/30 rounded p-2.5">
                {summary.by_hs?.['8112']?.classification?.broad_category_warning}
              </p>
              {xref && (
                <div className="text-xs text-[#a5a5a5] space-y-1 border-t border-[#1a1a1a] pt-2">
                  <strong className="text-[#f7f7f7] block">Separate Source Cross-Reference (Never Overwritten):</strong>
                  <p>UN Comtrade CY 2022 HS 8542: ₹{xref.hs8542_comtrade_cy2022_inr_crore?.toLocaleString('en-IN')} Cr vs. TRADESTAT FY 2022-23 India HS 8542: ₹{xref.hs8542_tradestat_fy22_23_india_inr_crore?.toLocaleString('en-IN')} Cr</p>
                  <p className="text-[11px] text-[#777777]">{xref.note}</p>
                </div>
              )}
            </section>

            <section className="lg:col-span-6 rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-3">
              <div className="flex items-center gap-2">
                <Database className="h-4 w-4 text-[#00df8f]" />
                <h2 className="text-xs font-semibold text-[#f7f7f7] uppercase tracking-wide">
                  Data Quality &amp; Provenance ({summary.workbook_count} Workbooks)
                </h2>
              </div>
              <div className="flex items-center gap-4 text-xs font-mono">
                <span className="flex items-center gap-1 text-[#00df8f]">
                  <CheckCircle2 className="h-3.5 w-3.5" /> PASS: {validation?.validation_summary?.counts?.pass ?? 0}
                </span>
                <span className="text-[#f5a623]">WARNING: {validation?.validation_summary?.counts?.warning ?? 0}</span>
                <span className="text-[#ff4d4f]">FAIL: {validation?.validation_summary?.counts?.fail ?? 0}</span>
              </div>
              <ul className="text-[11px] text-[#a5a5a5] space-y-1 list-disc list-inside">
                {(summary.missing_categories || []).map((m: string) => (
                  <li key={m}>{m}</li>
                ))}
              </ul>
            </section>
          </div>
        </>
      )}

      <AutomotiveEndUseSection />
    </div>
  );
};
