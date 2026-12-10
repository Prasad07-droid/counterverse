// Core Types for Causal AI and Small Language Models for Supply Chain Disruption Forecasting and Procurement Cost at Risk Estimation for Indian Automotive Component Sourcing Enterprise Dashboard

export type NavView = 'war-room' | 'financial-exposure' | 'governance' | 'tradestat';

export type OEMKey = 'maruti' | 'hyundai' | 'tata' | 'mahindra' | 'macro';

export interface OEMProfile {
  id: OEMKey;
  name: string;
  marketShare: number;       // e.g. 0.417
  marketSharePct: number;    // e.g. 41.7
  dependencyRatio: number;   // e.g. 0.38
  dependencyRatioPct: number;// e.g. 38
  allocatedBaselineCr: number | null; // null when OEM-specific procurement allocation is UNAVAILABLE
  scenarioBaselineCr?: number; // unverified scenario-only reference (never verified procurement)
  allocationStatus?: string;
  description: string;
}

export type ExtractionEngine = 'fast' | 'slm';

export type Currency = 'INR' | 'USD' | 'EUR';

export interface CurrencyConfig {
  code: Currency;
  symbol: string;
  rateFromINR: number; // 1 INR in target currency
  name: string;
}

export type RouteStatus = 'optimal' | 'constrained' | 'starved' | 'blocked';

export interface SupplyChainNode {
  id: string;
  name: string;
  tier: string;
  tierCategory: 'port' | 'fab' | 'component' | 'assembly' | 'logistics' | 'retail';
  country: string;
  region: string;
  x: number;
  y: number;
  throughputPct: number;
  dependencyRatioPct: number;
  status: 'optimal' | 'constrained' | 'starved' | 'blocked';
  isChokePoint?: boolean;
}

export interface SupplyChainEdge {
  id: string;
  source: string;
  target: string;
  path: string; // SVG path
  midX: number;
  midY: number;
  flowPct: number;
  status: RouteStatus;
}

export interface IncidentData {
  headline: string;
  targetOEM: string;
  chokePoint: string;
  severityLevel: 'L1' | 'L2' | 'L3' | 'L4';
  severityPct: number;
  impactLabel: string;
  signalDate: string;
  country: string;
  component: string;
}

export interface DecisionRibbonState {
  tier1Signal: {
    event: string;
    level: string;
    choke: string;
    severityPct: number;
    region: string;
  };
  tier2Propagation: {
    nodesCount: number;
    conduitsCount: number;
    status: string;
  };
  tier3Stochastic: {
    meanDropPct: number;
    p95DropPct: number;
    description: string;
  };
  tier4Financial: {
    p95CostCr: number;
    targetOEM: string;
  };
}

export interface GroundingEntity {
  id: string;
  name: string;
  type: 'Chemical Precursor' | 'Commodity' | 'Integrated Circuit' | 'Supplier' | 'Manufacturing' | 'Automaker';
  hsCode: string;
  source: string;
  verified: boolean;
}

export interface ExposureIndexFactor {
  id: string;
  name: string;
  key: string;
  weight: number;
  score: number;
  contribution: number;
  source: string;
  status: 'Optimal' | 'Elevated' | 'Critical';
}

export interface BacktestScenario {
  metric: string;
  historicalValue: string;
  modelEstimate: string;
  deltaError: string;
  status: 'Calibrated' | 'Within Margin' | 'Deviated' | 'Not Modelled';
  details: string;
}

export interface ParsedBOM {
  fileName: string;
  fileSizeKb: number;
  isValid: boolean;
  componentCount: number;
  totalAnnualSpendCrore: number;
  parsedAt: string;
  errorMessage?: string;
}

export interface CustomBOMGroundingItem {
  component: string;
  hs_code: string;
  spend_crore: number;
  canonical_name: string | null;
  graph_verified: boolean;
}

export interface CustomBOMApiResponse {
  company_name: string;
  effective_base_crore: number;
  component_count: number;
  mean_loss_crore: number;
  pcar_95_crore: number;
  pcar_99_crore: number;
  worst_case_loss_crore: number;
  extra_procurement_cost_mean_crore: number;
  extra_procurement_cost_p95_crore: number;
  extra_procurement_cost_p99_crore: number;
  lost_output_value_mean_crore: number | null;
  lost_output_value_p95_crore: number | null;
  lost_output_value_p99_crore: number | null;
  lost_output_value_status: string;
  component_grounding: CustomBOMGroundingItem[];
  data_provenance?: Record<string, any> | null;
  metric_version: string;
  assumptions?: Record<string, any> | null;
  pcar_attribution?: Record<string, any> | null;
  pipeline_time_ms: number;
}

export type AppMode = 'decision' | 'analyst';

export interface DecisionAuditItem {
  action: string;
  actor: string;
  timestamp: string;
  notes?: string;
}

export interface DecisionQueueEvent {
  id: string;
  headline: string;
  risk_band: 'Critical' | 'High' | 'Medium' | 'Low';
  risk_score: number;
  component: string;
  oem: string;
  p95_exposure_crore: number;
  p95_exposure_range: string;
  recommended_action: string;
  net_benefit_crore: number;
  cost_crore: number;
  stale_warning?: string | null;
  unverified_warning?: string | null;
  status: 'PENDING' | 'ACKNOWLEDGED' | 'IN_REVIEW' | 'RESOLVED';
  assigned_to?: string | null;
  audit_trail: DecisionAuditItem[];
}

