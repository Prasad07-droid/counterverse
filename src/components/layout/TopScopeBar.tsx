import React from 'react';
import { ShieldCheck, ArrowRight, Database } from 'lucide-react';
import { OEMProfile, AppMode } from '../../types';
import { formatCurrencyValue } from '../../utils/formatters';
import { MACRO_BASELINE_CRORE } from '../../data/mockData';
import { estimateOemProbabilisticFinancials } from '../../utils/probabilisticOemPcar';

interface TopScopeBarProps {
  selectedOEM: OEMProfile;
  appMode?: AppMode;
  onToggleMode?: (mode: AppMode) => void;
}

export const TopScopeBar: React.FC<TopScopeBarProps> = ({
  selectedOEM,
  appMode = 'decision',
  onToggleMode,
}) => {
  const oemEst = React.useMemo(
    () => estimateOemProbabilisticFinancials(selectedOEM.id, '8542', 14, 0.65),
    [selectedOEM.id]
  );

  return (
    <header className="sticky top-0 z-30 w-full border-b border-[#222222] bg-[#070707]/90 backdrop-blur-md px-4 py-2.5 sm:px-6">
      <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between text-xs">
        {/* Left: Scope details */}
        <div className="flex items-center gap-2.5 shrink-0 flex-wrap">
          <div className="inline-flex items-center gap-1.5 font-medium text-[#00df8f] text-[11px] tracking-wider uppercase">
            <ShieldCheck className="h-3.5 w-3.5 text-[#00df8f]" />
            <span>CORRIDOR SCOPE</span>
          </div>

          <span className="rounded border border-[#1787ff]/40 bg-[#1787ff]/10 px-2 py-0.5 font-mono text-[11px] font-semibold text-[#00c8ff]">
            HS 8112 · 8541 · 8542
          </span>

          <div className="hidden lg:flex items-center gap-1.5 text-[#a5a5a5] text-[11px]">
            <span>Gallium/Germanium</span>
            <ArrowRight className="h-3 w-3 text-[#666666]" />
            <span>Semiconductor/ICs</span>
            <ArrowRight className="h-3 w-3 text-[#666666]" />
            <span>Automotive ECU</span>
            <ArrowRight className="h-3 w-3 text-[#666666]" />
            <span className="font-semibold text-[#f7f7f7]">{selectedOEM.name}</span>
          </div>
        </div>

        {/* Center: Mode Toggle (Phase 6) */}
        <div className="flex items-center shrink-0 rounded border border-[#222222] bg-[#0c0c0c] p-0.5 text-[11px] font-sans">
          <button
            type="button"
            onClick={() => onToggleMode && onToggleMode('decision')}
            title="Procurement & Supply-Chain Officer: Triage, approvals, net-benefit matrix, human sign-off"
            className={`flex items-center gap-1.5 rounded px-3 py-1 font-semibold transition cursor-pointer ${
              appMode === 'decision'
                ? 'bg-[#00df8f] text-black shadow-sm font-bold'
                : 'text-[#a5a5a5] hover:text-[#f7f7f7]'
            }`}
          >
            <span>🛡️ Decision Mode (Officer)</span>
          </button>
          <button
            type="button"
            onClick={() => onToggleMode && onToggleMode('analyst')}
            title="Quantitative Analyst: Factor decomposition, seed isolation, distributions, reproducibility bundle"
            className={`flex items-center gap-1.5 rounded px-3 py-1 font-semibold transition cursor-pointer ${
              appMode === 'analyst'
                ? 'bg-[#00c8ff] text-black shadow-sm font-bold'
                : 'text-[#a5a5a5] hover:text-[#f7f7f7]'
            }`}
          >
            <span>🔬 Analyst Mode (Quant)</span>
          </button>
        </div>

        {/* Right: Baselines */}
        <div className="flex items-center gap-3 shrink-0 text-[11px] font-mono">
          <div
            className="flex items-center gap-1.5 text-[#a5a5a5]"
            title={oemEst.estimationBasis}
          >
            <span className="text-[#666666]">OEM 95% PCaR (Est.):</span>
            <strong className="text-[#00c8ff]">
              {selectedOEM.allocatedBaselineCr != null
                ? formatCurrencyValue(selectedOEM.allocatedBaselineCr, 'INR')
                : formatCurrencyValue(Math.round(oemEst.pcar95Cr), 'INR')}
            </strong>
          </div>

          <span className="text-[#3a3a3a]">|</span>

          <div className="flex items-center gap-1.5 text-[#a5a5a5]" title="UN Comtrade 2022 Audited Full Year HS 8542 — INDIA-WIDE IMPORT EXPOSURE (not automotive/OEM consumption)">
            <Database className="h-3 w-3 text-[#666666]" />
            <span className="text-[#666666]">India HS8542:</span>
            <span className="text-[#a5a5a5]">{formatCurrencyValue(MACRO_BASELINE_CRORE, 'INR')}</span>
            <span className="rounded bg-[#181818] border border-[#2a2a2a] px-1 py-0.5 text-[8px] text-[#94a3b8]">
              INDIA-WIDE IMPORT EXPOSURE
            </span>
          </div>
        </div>
      </div>
    </header>
  );
};
