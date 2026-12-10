export const SPOT_PREMIUM_MEAN = 2.05; // mean of Uniform[1.3, 2.8], matches backend
export const AUTO_SECTOR_SHARE = 0.16; // EY-IESA Semicon India 2.0: Automotive = 16% of India semiconductor demand
export type PcarMode = 'UNAVAILABLE' | 'SCENARIO' | 'CUSTOM_BOM';
export const MARUTI_ALLOCATION_STATUS = 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE';
export const OEM_ALLOCATION_STATUS = 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE';
export const NATIONAL_IMPORT_LABEL = 'INDIA-WIDE IMPORT EXPOSURE';
export const SCENARIO_WARNING_LABEL = 'SCENARIO — NOT VERIFIED PROCUREMENT';

export interface PcarChainInput {
  macroBaseline: number;
  autoSectorShare?: number;
  share: number;
  dependency: number;
  meanDrop: number;
  p95Drop: number;
  premium?: number;
}

export interface PcarChainResult {
  allocated: number;
  exposedSpend: number;
  expVolLoss: number;
  p95VolLoss: number;
  expectedCost: number;
  pcar95: number;
  premium: number;
}

export function computePcarChain({
  macroBaseline,
  autoSectorShare = AUTO_SECTOR_SHARE,
  share,
  dependency,
  meanDrop,
  p95Drop,
  premium = SPOT_PREMIUM_MEAN,
}: PcarChainInput): PcarChainResult {
  const allocated = macroBaseline * autoSectorShare * share;
  const exposedSpend = allocated * dependency;
  const expVolLoss = exposedSpend * meanDrop;
  const p95VolLoss = exposedSpend * p95Drop;
  const expectedCost = expVolLoss * premium;
  const pcar95 = p95VolLoss * premium;

  return {
    allocated,
    exposedSpend,
    expVolLoss,
    p95VolLoss,
    expectedCost,
    pcar95,
    premium,
  };
}

export function effectiveCurtailment(curtailment: number, substitution: number): number {
  return curtailment * (1 - substitution);
}

export interface SafePcarState {
  mode: PcarMode;
  evidenceStatus: 'UNAVAILABLE' | 'SCENARIO' | 'SOURCE_BASED_ESTIMATE';
  allocationStatus: string;
  label: string;
  allocated: number | null;
  exposedSpend: number | null;
  expVolLoss: number | null;
  p95VolLoss: number | null;
  expectedCost: number | null;
  pcar95: number | null;
  premium: number;
}

export function computeSafePcarState(
  input: PcarChainInput & { mode: PcarMode; oemId?: string }
): SafePcarState {
  if (input.mode === 'UNAVAILABLE') {
    const isMaruti = (input.oemId || '').toLowerCase().includes('maruti');
    return {
      mode: 'UNAVAILABLE',
      evidenceStatus: 'UNAVAILABLE',
      allocationStatus: isMaruti ? MARUTI_ALLOCATION_STATUS : OEM_ALLOCATION_STATUS,
      label: 'UNAVAILABLE — procurement/BOM evidence required',
      allocated: null,
      exposedSpend: null,
      expVolLoss: null,
      p95VolLoss: null,
      expectedCost: null,
      pcar95: null,
      premium: input.premium ?? SPOT_PREMIUM_MEAN,
    };
  }
  const chain = computePcarChain(input);
  return {
    mode: input.mode,
    evidenceStatus: input.mode === 'CUSTOM_BOM' ? 'SOURCE_BASED_ESTIMATE' : 'SCENARIO',
    allocationStatus: input.mode === 'CUSTOM_BOM' ? 'CUSTOM_BOM_VERIFIED_INPUTS' : 'SCENARIO_ASSUMPTION_ONLY',
    label: input.mode === 'CUSTOM_BOM' ? 'CUSTOM BOM — USER-SUPPLIED PROCUREMENT' : SCENARIO_WARNING_LABEL,
    ...chain,
  };
}

/**
 * Largest-remainder rounding to 1 decimal place so display percentages sum to 100.0%.
 */
export function roundPercentagesToHundred(values: number[]): number[] {
  const total = values.reduce((acc, v) => acc + v, 0);
  if (total <= 0) {
    return values.map(() => 0);
  }
  const scaled = values.map((v) => ((v / total) * 100) * 10); // tenths of a percent
  const floors = scaled.map((s) => Math.floor(s));
  let remainder = 1000 - floors.reduce((acc, f) => acc + f, 0);

  const order = scaled
    .map((s, idx) => ({ idx, frac: s - floors[idx] }))
    .sort((a, b) => b.frac - a.frac);

  for (let i = 0; i < order.length && remainder > 0; i++) {
    floors[order[i].idx] += 1;
    remainder -= 1;
  }

  return floors.map((f) => Number((f / 10).toFixed(1)));
}
