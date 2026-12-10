/**
 * Probabilistic OEM-Level Financial Exposure & PCaR Estimator (Frontend Mirror)
 * Mirrors src/oem_probabilistic_pcar.py using validated TradeStat FY 2025-26
 * and UN Comtrade CY 2022 data + multi-factor OEM allocation + 10,000-draw MC (seed=42).
 * Does NOT require confidential OEM BOM data.
 */

export type HsCodeKey = '8112' | '8541' | '8542';

export interface HsTradeBaseline {
  hsCode: HsCodeKey;
  label: string;
  stage: 'Upstream' | 'Semiconductor Level' | 'Downstream Semiconductor Level';
  period: string;
  source: string;
  annualIndiaImportCr: number;
  annualChinaImportCr: number;
  chinaSharePct: number;
  yoyChinaGrowthPct: number;
  autoEndUseLow: number;
  autoEndUseMode: number;
  autoEndUseHigh: number;
  autoEndUseSource: string;
  confidenceLabel: string;
  classificationNote: string;
}

export const HS_TRADE_BASELINES: Record<HsCodeKey, HsTradeBaseline> = {
  '8542': {
    hsCode: '8542',
    label: 'Electronic Integrated Circuits (HS 8542)',
    stage: 'Downstream Semiconductor Level',
    period: 'FY 2025-26',
    source: 'TRADESTAT EIDB (India) + UN Comtrade CY22 cross-reference',
    annualIndiaImportCr: 268234.92,
    annualChinaImportCr: 78983.51,
    chinaSharePct: 29.45,
    yoyChinaGrowthPct: 13.78,
    autoEndUseLow: 0.10,
    autoEndUseMode: 0.16,
    autoEndUseHigh: 0.25,
    autoEndUseSource: 'EY-IESA Semicon India 2.0 (16% benchmark; 10%-25% sensitivity)',
    confidenceLabel: 'MODERATE UNCERTAINTY (PROBABILISTIC PROXY)',
    classificationNote: 'Electronic integrated circuits and micro-assemblies (MCUs, SoCs, power ICs).',
  },
  '8541': {
    hsCode: '8541',
    label: 'Semiconductor Devices (HS 8541)',
    stage: 'Semiconductor Level',
    period: 'FY 2025-26',
    source: 'TRADESTAT EIDB (India)',
    annualIndiaImportCr: 54543.0,
    annualChinaImportCr: 26566.02,
    chinaSharePct: 48.71,
    yoyChinaGrowthPct: -13.6,
    autoEndUseLow: 0.06,
    autoEndUseMode: 0.11,
    autoEndUseHigh: 0.18,
    autoEndUseSource: 'Documented proxy (excludes solar PV cell/module majority of India HS 8541)',
    confidenceLabel: 'LOW-TO-MODERATE UNCERTAINTY (PROBABILISTIC PROXY)',
    classificationNote: 'Diodes, transistors, photosensitive devices, and discrete power semiconductors.',
  },
  '8112': {
    hsCode: '8112',
    label: 'Gallium / Germanium & Minor Metals (HS 8112)',
    stage: 'Upstream',
    period: 'FY 2025-26',
    source: 'TRADESTAT EIDB (India) + UN Comtrade CY22 cross-reference',
    annualIndiaImportCr: 774.26,
    annualChinaImportCr: 257.16,
    chinaSharePct: 33.21,
    yoyChinaGrowthPct: 45.34,
    autoEndUseLow: 0.08,
    autoEndUseMode: 0.15,
    autoEndUseHigh: 0.25,
    autoEndUseSource: 'Documented proxy for HS 8112 broad minor-metals basket',
    confidenceLabel: 'HIGH UNCERTAINTY (BROAD 4-DIGIT BASKET)',
    classificationNote: 'Broad metal basket (Ga, Ge, Hf, In, Nb, Re, Tl); element-specific Ga/Ge requires 8-digit data.',
  },
};

interface OemFactorConfig {
  canonicalName: string;
  siamPvShare: number;
  productionWeight: number;
  dependencyRatio: number;
  semiconductorIntensity: number;
  chinaSensitivity: number;
  seedOffset: number;
}

const OEM_FACTOR_TABLE: Record<string, OemFactorConfig> = {
  maruti: {
    canonicalName: 'Maruti Suzuki',
    siamPvShare: 0.417,
    productionWeight: 0.417,
    dependencyRatio: 0.38,
    semiconductorIntensity: 0.88,
    chinaSensitivity: 0.95,
    seedOffset: 1,
  },
  tata: {
    canonicalName: 'Tata Motors',
    siamPvShare: 0.139,
    productionWeight: 0.125,
    dependencyRatio: 0.45,
    semiconductorIntensity: 1.18,
    chinaSensitivity: 1.08,
    seedOffset: 2,
  },
  hyundai: {
    canonicalName: 'Hyundai India',
    siamPvShare: 0.146,
    productionWeight: 0.155,
    dependencyRatio: 0.42,
    semiconductorIntensity: 1.05,
    chinaSensitivity: 0.92,
    seedOffset: 3,
  },
  mahindra: {
    canonicalName: 'Mahindra',
    siamPvShare: 0.112,
    productionWeight: 0.105,
    dependencyRatio: 0.44,
    semiconductorIntensity: 1.12,
    chinaSensitivity: 1.02,
    seedOffset: 4,
  },
};

export function computeOemCompositeAllocationShare(oemId: string): number {
  const raw: Record<string, number> = {};
  let totalRaw = 0;
  for (const [k, cfg] of Object.entries(OEM_FACTOR_TABLE)) {
    const vol = 0.55 * cfg.siamPvShare + 0.45 * cfg.productionWeight;
    const tech =
      0.50 * cfg.semiconductorIntensity +
      0.30 * (cfg.dependencyRatio / 0.42) +
      0.20 * cfg.chinaSensitivity;
    raw[k] = vol * tech;
    totalRaw += raw[k];
  }
  const key = oemId in OEM_FACTOR_TABLE ? oemId : 'maruti';
  return totalRaw > 0 ? (raw[key] / totalRaw) * 0.814 : 0.3852;
}

function mulberry32(seed: number): () => number {
  let t = seed >>> 0;
  return () => {
    t += 0x6d2b79f5;
    let r = Math.imul(t ^ (t >>> 15), 1 | t);
    r ^= r + Math.imul(r ^ (r >>> 7), 61 | r);
    return ((r ^ (r >>> 14)) >>> 0) / 4294967296;
  };
}

function sampleTriangular(u: number, low: number, mode: number, high: number): number {
  const fc = (mode - low) / (high - low);
  if (u < fc) {
    return low + Math.sqrt(u * (high - low) * (mode - low));
  }
  return high - Math.sqrt((1 - u) * (high - low) * (high - mode));
}

function sampleNormal(rand: () => number, mean: number, std: number): number {
  const u1 = Math.max(1e-9, rand());
  const u2 = rand();
  const z = Math.sqrt(-2.0 * Math.log(u1)) * Math.cos(2.0 * Math.PI * u2);
  return mean + z * std;
}

export interface ProbabilisticOemEstimate {
  oemId: string;
  oemName: string;
  hsCode: HsCodeKey;
  hsLabel: string;
  period: string;
  source: string;
  dailyIndiaImportCr: number;
  oemAllocationSharePct: number;
  autoEndUseModePct: number;
  disruptionDurationDays: number;
  affectedSupplySharePct: number;
  estimatedHorizonExposureCr: number;
  meanLossCr: number;
  p50LossCr: number;
  pcar95Cr: number;
  p5LossCr: number;
  confidenceLabel: string;
  estimationBasis: string;
}

export function estimateOemProbabilisticFinancials(
  oemId: string,
  hsCode: HsCodeKey = '8542',
  durationDays = 14,
  severityScore = 0.65,
  nSamples = 10000,
  seed = 42
): ProbabilisticOemEstimate {
  const hs = HS_TRADE_BASELINES[hsCode] || HS_TRADE_BASELINES['8542'];
  const key = oemId in OEM_FACTOR_TABLE ? oemId : 'maruti';
  const cfg = OEM_FACTOR_TABLE[key];
  const oemAlloc = computeOemCompositeAllocationShare(key);
  const dailyIndia = hs.annualIndiaImportCr / 365.0;
  const chinaShare = Math.max(0.05, Math.min(0.95, hs.chinaSharePct / 100.0));
  const dur = Math.max(1, Math.min(90, Math.round(durationDays)));
  const sev = Math.max(0.15, Math.min(1.0, severityScore));
  const affectedMode = Math.max(
    0.08,
    Math.min(0.85, chinaShare * (0.45 + 0.55 * sev) * cfg.chinaSensitivity)
  );

  const rand = mulberry32(seed + cfg.seedOffset * 100);
  const losses = new Float64Array(nSamples);
  let exposureSum = 0;

  for (let i = 0; i < nSamples; i++) {
    const autoShare = sampleTriangular(rand(), hs.autoEndUseLow, hs.autoEndUseMode, hs.autoEndUseHigh);
    const allocDraw = Math.max(
      oemAlloc * 0.5,
      Math.min(0.65, sampleNormal(rand, oemAlloc, oemAlloc * 0.18))
    );
    const durDraw = sampleTriangular(rand(), Math.max(1, dur * 0.7), dur, Math.min(90, dur * 1.4));
    const affectedDraw = Math.max(
      0.01,
      Math.min(
        0.95,
        sampleTriangular(
          rand(),
          Math.max(0.03, affectedMode * 0.5),
          affectedMode,
          Math.min(0.95, affectedMode * 1.45)
        )
      )
    );
    const impactFactor = 1.3 + rand() * (2.8 - 1.3);
    const horizonExp = dailyIndia * autoShare * allocDraw * durDraw;
    exposureSum += horizonExp;
    losses[i] = horizonExp * affectedDraw * impactFactor;
  }

  const sorted = Array.from(losses).sort((a, b) => a - b);
  const meanLoss = sorted.reduce((acc, v) => acc + v, 0) / nSamples;
  const p5 = sorted[Math.floor(0.05 * (nSamples - 1))];
  const p50 = sorted[Math.floor(0.50 * (nSamples - 1))];
  const p95 = sorted[Math.floor(0.95 * (nSamples - 1))];

  return {
    oemId: key,
    oemName: cfg.canonicalName,
    hsCode: hs.hsCode,
    hsLabel: hs.label,
    period: hs.period,
    source: hs.source,
    dailyIndiaImportCr: Number(dailyIndia.toFixed(2)),
    oemAllocationSharePct: Number((oemAlloc * 100).toFixed(2)),
    autoEndUseModePct: Number((hs.autoEndUseMode * 100).toFixed(1)),
    disruptionDurationDays: dur,
    affectedSupplySharePct: Number((affectedMode * 100).toFixed(1)),
    estimatedHorizonExposureCr: Number((exposureSum / nSamples).toFixed(2)),
    meanLossCr: Number(meanLoss.toFixed(2)),
    p50LossCr: Number(p50.toFixed(2)),
    pcar95Cr: Number(p95.toFixed(2)),
    p5LossCr: Number(p5.toFixed(2)),
    confidenceLabel: hs.confidenceLabel,
    estimationBasis: `${hs.source} (${hs.period}) · Multi-factor OEM share ${(oemAlloc * 100).toFixed(1)}% · ${nSamples.toLocaleString()} MC draws (seed=${seed}) · Public-data probabilistic estimate (not verified BOM)`,
  };
}
