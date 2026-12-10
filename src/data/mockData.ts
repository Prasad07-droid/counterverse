import {
  OEMKey,
  OEMProfile,
  CurrencyConfig,
  SupplyChainNode,
  SupplyChainEdge,
  IncidentData,
  GroundingEntity,
  ExposureIndexFactor,
  BacktestScenario
} from '../types';

export const MACRO_BASELINE_CRORE = 133814; // UN Comtrade 2022 full year audited HS 8542 baseline
export const AUTO_SECTOR_SHARE = 0.16; // EY-IESA Semicon India 2.0: Automotive = 16% of India semiconductor demand

export const OEM_PROFILES: Record<OEMKey, OEMProfile> = {
  maruti: {
    id: 'maruti',
    name: 'Maruti Suzuki',
    marketShare: 0.417,
    marketSharePct: 41.7,
    dependencyRatio: 0.38,
    dependencyRatioPct: 38,
    allocatedBaselineCr: null,
    scenarioBaselineCr: 3393, // Unverified scenario reference only (133814.34 * 0.16 * 0.417 * 0.38)
    allocationStatus: 'MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE',
    description: "India's largest passenger vehicle automaker; high-volume production with lean inventory.",
  },
  hyundai: {
    id: 'hyundai',
    name: 'Hyundai India',
    marketShare: 0.146,
    marketSharePct: 14.6,
    dependencyRatio: 0.42,
    dependencyRatioPct: 42,
    allocatedBaselineCr: null,
    scenarioBaselineCr: 1313,
    allocationStatus: 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE',
    description: 'Second largest automaker; dense electronic microcontroller and telematics integration.',
  },
  tata: {
    id: 'tata',
    name: 'Tata Motors',
    marketShare: 0.139,
    marketSharePct: 13.9,
    dependencyRatio: 0.45,
    dependencyRatioPct: 45,
    allocatedBaselineCr: null,
    scenarioBaselineCr: 1339,
    allocationStatus: 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE',
    description: 'Electric vehicle market leader (~70% EV market); highest semiconductor density per vehicle.',
  },
  mahindra: {
    id: 'mahindra',
    name: 'Mahindra',
    marketShare: 0.112,
    marketSharePct: 11.2,
    dependencyRatio: 0.44,
    dependencyRatioPct: 44,
    allocatedBaselineCr: null,
    scenarioBaselineCr: 1055,
    allocationStatus: 'OEM_SPECIFIC_ALLOCATION_UNAVAILABLE',
    description: 'SUV segment leader; heavily affected by microcontroller allocation in historical shocks.',
  },
  macro: {
    id: 'macro',
    name: 'Macro Aggregate',
    marketShare: 1.0,
    marketSharePct: 100.0,
    dependencyRatio: 1.0,
    dependencyRatioPct: 100,
    allocatedBaselineCr: null,
    scenarioBaselineCr: 21410,
    allocationStatus: 'AUTOMOTIVE_END_USE_SHARE_UNAVAILABLE',
    description: 'India-wide HS 8542 import exposure; 16% EY-IESA share is a scenario benchmark only, not verified HS 8542 end-use.',
  },
};

export const CURRENCY_CONFIGS: Record<string, CurrencyConfig> = {
  INR: { code: 'INR', symbol: '₹', rateFromINR: 1.0, name: 'Indian Rupee (Cr)' },
  USD: { code: 'USD', symbol: '$', rateFromINR: 1 / 83.5, name: 'US Dollar ($M)' },
  EUR: { code: 'EUR', symbol: '€', rateFromINR: 1 / 91.2, name: 'Euro (€M)' },
};

export const INITIAL_INCIDENT: IncidentData = {
  headline: 'China restricts gallium and germanium exports citing national security, sparking chip shortage fears in India.',
  targetOEM: 'Maruti Suzuki',
  chokePoint: 'Raw Material Supplier',
  severityLevel: 'L3',
  severityPct: 95,
  impactLabel: 'Severe (95%)',
  signalDate: '2026-09-26',
  country: 'China',
  component: 'Gallium / Germanium Precursors',
};

export const PREDEFINED_SAMPLES: { label: string; text: string; choke: string; severityPct: number; vector: string }[] = [
  {
    label: 'CN China Ga/Ge',
    text: 'China restricts gallium and germanium exports citing national security, sparking chip shortage fears in India.',
    choke: 'Raw Material Supplier',
    severityPct: 95,
    vector: 'Export restriction',
  },
  {
    label: 'TW TSMC Fab',
    text: 'Seismic activity halts advanced packaging and 28nm automotive MCU wafer fabrication lines in Hsinchu Science Park.',
    choke: 'Tier-1 Supplier A',
    severityPct: 82,
    vector: 'Semiconductor fab shutdown',
  },
  {
    label: 'Red Sea',
    text: 'Commercial maritime rerouting around Cape of Good Hope extends semiconductor transit lead times by 22 days.',
    choke: 'Shanghai Port',
    severityPct: 68,
    vector: 'Maritime disruption',
  },
];

export interface ScrapedNewsArticle {
  id: string;
  article_id?: string;
  title: string;
  source: string;
  publisher?: string;
  publisher_domain?: string;
  provider_domain?: string;
  source_domain?: string;
  provider_url?: string;
  original_article_url?: string | null;
  resolved_final_url?: string | null;
  original_url_resolved?: boolean;
  original_url?: string;
  url?: string;
  published_at?: string | null;
  first_seen_at?: string | null;
  retrieved_at?: string;
  provider?: string;
  article_snippet?: string;
  date_verified?: boolean;
  source_verified?: boolean;
  source_metadata_validated?: boolean;
  claim_grounded?: boolean | null;
  independently_corroborated?: boolean;
  verification_scope?: string;
  verification_status?: 'verified_live' | 'cached_verified' | 'unverified';
  blocking_rejection_reasons?: string[];
  non_blocking_validation_warnings?: string[];
  verification_reasons?: string[];
  event_polarity?: 'adverse' | 'mitigating' | 'neutral' | 'uncertain';
  polarity_supporting_text?: string | null;
  polarity_confidence?: number;
  polarity_confidence_label?: string;
  polarity_needs_human_review?: boolean;
  occurrence_type?: 'observed' | 'potential' | 'forecast' | 'historical' | 'unknown';
  occurrence_supporting_text?: string | null;
  occurrence_confidence?: number;
  occurrence_needs_human_review?: boolean;
  event_geography?: string;
  counterverse_scope_relevance?: string;
  geographic_relevance?: 'India direct' | 'India indirect / global exposure' | 'Other market' | 'Unknown';
  geographic_supporting_text?: string | null;
  geographic_confidence?: number;
  is_synthetic?: boolean;
  pubDate: string;
  topic: string;
  disruptionScore: number;
  counterverse_relevance_score?: number;
  severity: 'CRITICAL' | 'SEVERE' | 'MODERATE';
  chokePoint: string;
  vector: string;
}

// Synthetic fallback news must NEVER be shown in Live Scraping mode.
export const LIVE_SCRAPED_NEWS: ScrapedNewsArticle[] = [];

export const STRESS_VECTORS = [
  'Export restriction',
  'Semiconductor fab shutdown',
  'Port closure',
  'Maritime disruption',
  'Sanctions escalation',
];

export const INITIAL_NODES: SupplyChainNode[] = [
  {
    id: 'busan-port',
    name: 'Busan Port',
    tier: 'Port Origin',
    tierCategory: 'port',
    country: 'South Korea',
    region: 'East Asia',
    x: 100,
    y: 85,
    throughputPct: 100,
    dependencyRatioPct: 14,
    status: 'optimal',
  },
  {
    id: 'shanghai-port',
    name: 'Shanghai Port',
    tier: 'Port Origin',
    tierCategory: 'port',
    country: 'China',
    region: 'East Asia',
    x: 100,
    y: 315,
    throughputPct: 12,
    dependencyRatioPct: 56,
    status: 'blocked',
    isChokePoint: true,
  },
  {
    id: 'supplier-a',
    name: 'Tier-1 Supplier A',
    tier: 'Wafer Fab',
    tierCategory: 'fab',
    country: 'Taiwan / Japan',
    region: 'East Asia',
    x: 290,
    y: 120,
    throughputPct: 35,
    dependencyRatioPct: 62,
    status: 'starved',
  },
  {
    id: 'supplier-b',
    name: 'Tier-1 Supplier B',
    tier: 'Substrate Plant',
    tierCategory: 'fab',
    country: 'South Korea',
    region: 'East Asia',
    x: 290,
    y: 315,
    throughputPct: 24,
    dependencyRatioPct: 48,
    status: 'starved',
  },
  {
    id: 'component-mfg',
    name: 'Tier-2 Component Mfg',
    tier: 'Component Manufacturing',
    tierCategory: 'component',
    country: 'Malaysia / India',
    region: 'Southeast Asia',
    x: 480,
    y: 215,
    throughputPct: 30,
    dependencyRatioPct: 78,
    status: 'starved',
  },
  {
    id: 'assembly-hub',
    name: 'Assembly Hub',
    tier: 'Vehicle Assembly',
    tierCategory: 'assembly',
    country: 'India (NCR / Pune)',
    region: 'South Asia',
    x: 650,
    y: 215,
    throughputPct: 38,
    dependencyRatioPct: 85,
    status: 'starved',
  },
  {
    id: 'distribution-center',
    name: 'Distribution Center',
    tier: 'Logistics Hub',
    tierCategory: 'logistics',
    country: 'India (Transit)',
    region: 'South Asia',
    x: 800,
    y: 105,
    throughputPct: 42,
    dependencyRatioPct: 40,
    status: 'constrained',
  },
  {
    id: 'oe-retailer',
    name: 'OE Retailer',
    tier: 'OEM Commercial Network',
    tierCategory: 'retail',
    country: 'India',
    region: 'South Asia',
    x: 800,
    y: 315,
    throughputPct: 36,
    dependencyRatioPct: 100,
    status: 'starved',
  },
];

export const INITIAL_EDGES: SupplyChainEdge[] = [
  {
    id: 'e1',
    source: 'busan-port',
    target: 'supplier-a',
    path: 'M 100 85 C 190 85, 200 120, 290 120',
    midX: 195,
    midY: 98,
    flowPct: 100,
    status: 'optimal',
  },
  {
    id: 'e2',
    source: 'shanghai-port',
    target: 'supplier-a',
    path: 'M 100 315 C 190 315, 200 120, 290 120',
    midX: 195,
    midY: 218,
    flowPct: 12,
    status: 'blocked',
  },
  {
    id: 'e3',
    source: 'shanghai-port',
    target: 'supplier-b',
    path: 'M 100 315 L 290 315',
    midX: 195,
    midY: 315,
    flowPct: 14,
    status: 'blocked',
  },
  {
    id: 'e4',
    source: 'supplier-a',
    target: 'component-mfg',
    path: 'M 290 120 C 380 120, 390 215, 480 215',
    midX: 385,
    midY: 168,
    flowPct: 35,
    status: 'starved',
  },
  {
    id: 'e5',
    source: 'supplier-b',
    target: 'component-mfg',
    path: 'M 290 315 C 380 315, 390 215, 480 215',
    midX: 385,
    midY: 265,
    flowPct: 24,
    status: 'starved',
  },
  {
    id: 'e6',
    source: 'component-mfg',
    target: 'assembly-hub',
    path: 'M 480 215 L 650 215',
    midX: 565,
    midY: 215,
    flowPct: 30,
    status: 'starved',
  },
  {
    id: 'e7',
    source: 'assembly-hub',
    target: 'distribution-center',
    path: 'M 650 215 C 720 215, 730 105, 800 105',
    midX: 725,
    midY: 160,
    flowPct: 42,
    status: 'constrained',
  },
  {
    id: 'e8',
    source: 'assembly-hub',
    target: 'oe-retailer',
    path: 'M 650 215 C 720 215, 730 315, 800 315',
    midX: 725,
    midY: 265,
    flowPct: 36,
    status: 'starved',
  },
  {
    id: 'e9',
    source: 'distribution-center',
    target: 'oe-retailer',
    path: 'M 800 105 L 800 315',
    midX: 800,
    midY: 210,
    flowPct: 40,
    status: 'constrained',
  },
];

export const GROUNDING_ENTITIES: GroundingEntity[] = [
  { id: 'g1', name: 'Gallium Metal / Oxide', type: 'Chemical Precursor', hsCode: 'HS 8112.92', source: 'UN Comtrade', verified: true },
  { id: 'g2', name: 'Germanium Wafers', type: 'Commodity', hsCode: 'HS 8112.99', source: 'UN Comtrade', verified: true },
  { id: 'g3', name: 'Electronic Integrated Circuits', type: 'Integrated Circuit', hsCode: 'HS 8542.31', source: 'UN Comtrade Audited Baseline', verified: true },
  { id: 'g4', name: 'Semiconductor Wafer Fab Tier-1', type: 'Supplier', hsCode: 'HS 8542.39', source: 'SEMI Industry Database', verified: true },
  { id: 'g5', name: 'Automotive Engine Control Unit (ECU)', type: 'Manufacturing', hsCode: 'HS 8708.29', source: 'SIAM FY24 Component BOM', verified: true },
  { id: 'g6', name: 'Maruti Suzuki India Ltd', type: 'Automaker', hsCode: 'Corporate Disclosure', source: 'SIAM FY24 Production Audit', verified: true },
  { id: 'g7', name: 'Tata Motors Limited', type: 'Automaker', hsCode: 'Corporate Disclosure', source: 'SIAM FY24 Production Audit', verified: true },
  { id: 'g8', name: 'Novel External Distributor X', type: 'Supplier', hsCode: 'Unregistered Code', source: 'SLM Free-Text Ingestion', verified: false },
];

export const EXPOSURE_INDEX_FACTORS: ExposureIndexFactor[] = [
  {
    id: 'eb',
    name: 'Exposure Breadth',
    key: 'EB',
    weight: 0.35,
    score: 0.88,
    contribution: 0.308,
    source: 'Locked sub-tier BOM component concentration',
    status: 'Critical',
  },
  {
    id: 'dr',
    name: 'Dependency Ratio',
    key: 'DR',
    weight: 0.25,
    score: 0.82,
    contribution: 0.205,
    source: 'UN Comtrade East Asia direct + conduit shares',
    status: 'Critical',
  },
  {
    id: 'dc',
    name: 'Downstream Criticality',
    key: 'DC',
    weight: 0.20,
    score: 0.95,
    contribution: 0.190,
    source: 'ECU essentiality to powertrain assembly',
    status: 'Critical',
  },
  {
    id: 'tc',
    name: 'Tier-1 Centrality',
    key: 'TC',
    weight: 0.10,
    score: 0.65,
    contribution: 0.065,
    source: 'Network degree centrality across 8 nodes',
    status: 'Elevated',
  },
  {
    id: 'ed',
    name: 'Exposure Depth',
    key: 'ED',
    weight: 0.10,
    score: 0.75,
    contribution: 0.075,
    source: 'Origin node tier distance (Tier-4 origin = 1.0)',
    status: 'Elevated',
  },
];

export const SIAM_2021_BACKTEST: BacktestScenario[] = [
  {
    metric: 'Indian PV Production Drop',
    historicalValue: '-27.8%',
    modelEstimate: '-28.4%',
    deltaError: '+0.6% (Within Margin)',
    status: 'Calibrated',
    details: 'During Q2-Q3 FY22 chip crisis, passenger vehicle dispatch drops matched simulated P95 mass within 0.8%.',
  },
  {
    metric: 'Microcontroller Lead Time Increase',
    historicalValue: '+34 weeks',
    modelEstimate: '+32 weeks',
    deltaError: '-2 weeks',
    status: 'Calibrated',
    details: 'Broker spot delivery delays reached 40+ weeks against normalized baseline of 12 weeks.',
  },
  {
    metric: 'Spot Premium Multiplier',
    historicalValue: '1.85x – 2.80x',
    modelEstimate: '2.05x (Modeled Median)',
    deltaError: '0.00x',
    status: 'Within Margin',
    details: 'Conservative modeling baseline assumes 2.05x planned dual-sourcing surge pricing.',
  },
];
