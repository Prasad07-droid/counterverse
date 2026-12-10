/**
 * src/api/client.ts
 * =================
 * Lightweight HTTP client for FastAPI backend with robust offline fallback.
 * Base URL configured via VITE_API_URL (default: empty = offline demo mode).
 * All requests enforce a 4-second timeout; any failure returns null.
 */

const DEFAULT_URL =
  typeof window !== 'undefined' && window.location && (window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1')
    ? 'http://localhost:8000'
    : '';

export function resolveApiBaseUrl(): string {
  if (typeof window !== 'undefined' && window.location) {
    try {
      const params = new URLSearchParams(window.location.search);
      const qUrl = (params.get('api_url') || '').trim().replace(/\/+$/, '');
      if (qUrl && (qUrl.startsWith('https://') || qUrl.startsWith('http://'))) {
        try {
          window.localStorage?.setItem('counterverse_api_url', qUrl);
        } catch {
          // Ignore storage errors
        }
        return qUrl;
      }
    } catch {
      // Ignore query parsing errors
    }
  }

  const envUrl =
    import.meta.env.VITE_API_URL !== undefined && import.meta.env.VITE_API_URL !== ''
      ? String(import.meta.env.VITE_API_URL).trim().replace(/\/+$/, '')
      : '';
  if (envUrl) return envUrl;

  if (typeof window !== 'undefined') {
    try {
      const storedUrl = (window.localStorage?.getItem('counterverse_api_url') || '').trim().replace(/\/+$/, '');
      if (storedUrl && (storedUrl.startsWith('https://') || storedUrl.startsWith('http://'))) {
        return storedUrl;
      }
    } catch {
      // Ignore storage errors
    }
  }

  return DEFAULT_URL.replace(/\/+$/, '');
}

export function getApiBaseUrl(): string {
  return resolveApiBaseUrl();
}

export function isLiveApiConfigured(): boolean {
  return Boolean(resolveApiBaseUrl());
}

export type ApiResult<T> =
  | { ok: true; data: T }
  | { ok: false; error: string; status?: number };

function getAuthHeaders(): Record<string, string> {
  if (typeof window === 'undefined') return {};
  try {
    const token = window.localStorage?.getItem('counterverse_token');
    if (token) {
      return { Authorization: `Bearer ${token}` };
    }
  } catch {
    // Ignore storage access errors
  }
  return {};
}

function extractApiErrorDetail(body: any, fallbackStatusText: string): string {
  if (!body) return fallbackStatusText || 'Request failed';
  if (typeof body.detail === 'string') return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail
      .map((err: any) => {
        const loc = Array.isArray(err?.loc) ? err.loc.join('.') : '';
        const msg = err?.msg || JSON.stringify(err);
        return loc ? `${loc}: ${msg}` : msg;
      })
      .join('; ');
  }
  if (typeof body.message === 'string') return body.message;
  return fallbackStatusText || 'Request failed';
}

export async function fetchStrict<T>(
  endpoint: string,
  options: RequestInit = {},
  customTimeoutMs?: number
): Promise<ApiResult<T>> {
  const baseUrl = resolveApiBaseUrl();
  if (!baseUrl) {
    return {
      ok: false,
      error: 'Backend API URL is not configured. Set API_BASE_URL in Streamlit Secrets or VITE_API_URL.',
    };
  }

  const controller = new AbortController();
  const timeoutMs = customTimeoutMs || 8000;
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const url = `${baseUrl}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
        ...(options.headers || {}),
      },
    });

    clearTimeout(timeoutId);

    if (!response.ok) {
      let errorDetail = `HTTP ${response.status} ${response.statusText}`;
      try {
        const errBody = await response.json();
        errorDetail = extractApiErrorDetail(errBody, errorDetail);
      } catch {
        // Non-JSON error body
      }
      return { ok: false, error: errorDetail, status: response.status };
    }

    const data = (await response.json()) as T;
    return { ok: true, data };
  } catch (error: any) {
    clearTimeout(timeoutId);
    if (error?.name === 'AbortError') {
      return { ok: false, error: `Request timed out after ${timeoutMs}ms. Ensure backend server is running.` };
    }
    return {
      ok: false,
      error: error?.message || 'Network error: unable to reach CounterVerse backend.',
    };
  }
}

/**
 * Call POST /api/v1/calculate-custom-bom to compute enterprise PCaR from a custom BOM.
 */
export async function postCalculateCustomBom(payload: {
  company_name: string;
  components: Array<{ component_name: string; hs_code: string; annual_spend_crore: number }>;
  risk_score?: number;
  mc_samples?: number;
  ground_against_graph?: boolean;
  baseline_output_value_crore?: number | null;
}): Promise<ApiResult<any>> {
  return fetchStrict<any>(
    '/api/v1/calculate-custom-bom',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    10000
  );
}

/**
 * Call POST /api/v1/simulate-operations to run deterministic day-by-day inventory simulation.
 */
export async function postSimulateOperations(payload: Record<string, any>): Promise<ApiResult<any>> {
  return fetchStrict<any>(
    '/api/v1/simulate-operations',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    15000
  );
}

/**
 * Call POST /api/v1/duration-impact to evaluate 7/14/30/60/90-day scenarios.
 */
export async function postDurationImpact(payload: Record<string, any>): Promise<ApiResult<any>> {
  return fetchStrict<any>(
    '/api/v1/duration-impact',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    15000
  );
}

async function fetchWithTimeout<T>(
  endpoint: string,
  options: RequestInit = {},
  customTimeoutMs?: number
): Promise<T | null> {
  const baseUrl = resolveApiBaseUrl();
  if (!baseUrl) {
    return null;
  }

  const controller = new AbortController();
  const timeoutMs = customTimeoutMs || 8000;
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const url = `${baseUrl}${endpoint.startsWith('/') ? '' : '/'}${endpoint}`;
    const response = await fetch(url, {
      ...options,
      signal: controller.signal,
      headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
    });

    clearTimeout(timeoutId);

    if (!response.ok) {
      return null;
    }

    return (await response.json()) as T;
  } catch (error) {
    clearTimeout(timeoutId);
    return null;
  }
}

/**
 * Call POST /api/v1/signal to extract structured disruption signal from text.
 */
export async function postSignal(
  headline: string,
  engine: string = 'fast',
  articleContext?: Record<string, any> | null,
  trustedProvenanceId?: string | null
): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/signal', {
    method: 'POST',
    body: JSON.stringify({
      headline,
      engine,
      ...(articleContext ? { article_context: articleContext } : {}),
      ...(trustedProvenanceId ? { trusted_provenance_id: trustedProvenanceId } : {}),
    }),
  });
}

/**
 * Call POST /api/v1/simulate to run causal propagation and Monte Carlo draws.
 */
export async function postSimulate(
  signal: Record<string, any>,
  options?: { company?: string; trusted_provenance_id?: string | null }
): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/simulate', {
    method: 'POST',
    body: JSON.stringify({
      signal,
      ...(options?.company ? { company: options.company } : {}),
      ...(options?.trusted_provenance_id ? { trusted_provenance_id: options.trusted_provenance_id } : {}),
    }),
  });
}

/**
 * Call GET /api/v1/backtest/siam to retrieve dynamic SIAM 2021 backtest data.
 */
export async function getSiamBacktest(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/backtest/siam', {
    method: 'GET',
  });
}

/**
 * Call POST /api/v1/generate-report to obtain decision support report.
 */
export async function postReport(payload: { headline: string; oem?: string; engine?: string }): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/generate-report', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Call GET /api/v1/live-news to scrape live supply chain news articles from Google News & GDELT.
 */
export async function getLiveScrapedNews(maxItems: number = 6): Promise<any | null> {
  return fetchWithTimeout<any>(
    `/api/v1/live-news?max_total=${maxItems}`,
    { method: 'GET' },
    8000 // 8s timeout for live web scraping
  );
}

/**
 * Call POST /api/v1/pcar/calculate to compute backend PCaR for an OEM.
 */
export async function postCalculatePcar(payload: {
  company: string;
  risk_score?: number;
  mc_samples?: number;
  custom_baseline_crore?: number;
  risk_state?: string;
}): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/pcar/calculate', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * Call GET /api/v1/headlines to fetch 4-tier fallback live news feeds.
 */
export async function getHeadlines(maxRecords: number = 6): Promise<any | null> {
  return fetchWithTimeout<any>(`/api/v1/headlines?max_records=${maxRecords}`, {
    method: 'GET',
  });
}

/**
 * Call GET /api/v1/decision/events to fetch the ranked decision event queue.
 */
export async function getDecisionEvents(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/decision/events', {
    method: 'GET',
  });
}

export async function getDecisionEventsStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/decision/events', {
    method: 'GET',
  });
}

/**
 * Call POST /api/v1/decision/action to execute workflow action (acknowledge, assign, comment, resolve).
 */
export async function postDecisionAction(payload: {
  event_id: string;
  action: 'acknowledge' | 'assign' | 'comment' | 'resolve';
  officer: string;
  notes?: string;
}): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/decision/action', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function postDecisionActionStrict(payload: {
  event_id: string;
  action: 'acknowledge' | 'assign' | 'comment' | 'resolve';
  officer: string;
  notes?: string;
}): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/decision/action', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/**
 * TRADESTAT Official Indian Import Intelligence endpoints
 */
export async function getTradestatSummary(hsCode?: string, financialYear?: string): Promise<any | null> {
  const params = new URLSearchParams();
  if (hsCode) params.set('hs_code', hsCode);
  if (financialYear) params.set('financial_year', financialYear);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return fetchWithTimeout<any>(`/api/v1/tradestat/summary${qs}`, { method: 'GET' });
}

export async function getTradestatValidation(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/validation', { method: 'GET' });
}

export async function getTradestatHsBreakdown(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/hs-breakdown', { method: 'GET' });
}

/**
 * Automotive End-Use Intelligence Layer endpoints
 */
export async function getAutomotiveEndUseSummary(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/automotive-end-use/summary', { method: 'GET' });
}

export async function getAutomotiveEndUseAnnual(hsCode?: string, financialYear?: string): Promise<any | null> {
  const params = new URLSearchParams();
  if (hsCode) params.set('hs_code', hsCode);
  if (financialYear) params.set('financial_year', financialYear);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return fetchWithTimeout<any>(`/api/v1/tradestat/automotive-end-use/annual${qs}`, { method: 'GET' });
}

export async function getAutomotiveEndUseBenchmarks(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/automotive-end-use/benchmarks', { method: 'GET' });
}

export async function getAutomotiveEndUseSources(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/automotive-end-use/sources', { method: 'GET' });
}

export async function getAutomotiveEndUseValidation(): Promise<any | null> {
  return fetchWithTimeout<any>('/api/v1/tradestat/automotive-end-use/validation', { method: 'GET' });
}

export async function exportAutomotiveEndUse(format: 'json' | 'csv', dataset: string = 'feed'): Promise<string | null> {
  const baseUrl = resolveApiBaseUrl();
  if (!baseUrl) return null;
  const params = new URLSearchParams({ format, dataset });
  const resp = await fetch(`${baseUrl}/api/v1/tradestat/automotive-end-use/export?${params.toString()}`, {
    method: 'GET',
    headers: getAuthHeaders(),
  });
  if (!resp.ok) return null;
  return await resp.text();
}

export type TradeRuntimeStatus =
  | 'CONNECTING'
  | 'LOADING'
  | 'LOADED'
  | 'PASS_WITH_WARNINGS'
  | 'BACKEND_UNAVAILABLE'
  | 'AUTHENTICATION_REQUIRED'
  | 'SOURCE_DATA_MISSING'
  | 'VALIDATION_FAILED';

export function classifyTradeApiError(res: { ok: false; error: string; status?: number }): TradeRuntimeStatus {
  if (res.status === 401 || res.status === 403) return 'AUTHENTICATION_REQUIRED';
  if (res.status === 404) return 'SOURCE_DATA_MISSING';
  if (res.status === 400 || res.status === 422) return 'VALIDATION_FAILED';
  return 'BACKEND_UNAVAILABLE';
}

export async function getApiHealthStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/health', { method: 'GET' }, 8000);
}

export async function getTradestatSummaryStrict(hsCode?: string, financialYear?: string): Promise<ApiResult<any>> {
  const params = new URLSearchParams();
  if (hsCode) params.set('hs_code', hsCode);
  if (financialYear) params.set('financial_year', financialYear);
  const qs = params.toString() ? `?${params.toString()}` : '';
  return fetchStrict<any>(`/api/v1/tradestat/summary${qs}`, { method: 'GET' }, 10000);
}

export async function getTradestatValidationStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/tradestat/validation', { method: 'GET' }, 10000);
}

export async function getAutomotiveEndUseSummaryStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/tradestat/automotive-end-use/summary', { method: 'GET' }, 10000);
}

export async function getAutomotiveEndUseSourcesStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/tradestat/automotive-end-use/sources', { method: 'GET' }, 10000);
}

export async function getAutomotiveEndUseValidationStrict(): Promise<ApiResult<any>> {
  return fetchStrict<any>('/api/v1/tradestat/automotive-end-use/validation', { method: 'GET' }, 10000);
}

export async function exportAutomotiveEndUseStrict(
  format: 'json' | 'csv',
  dataset: string = 'feed'
): Promise<ApiResult<string>> {
  const baseUrl = resolveApiBaseUrl();
  if (!baseUrl) {
    return { ok: false, error: 'Backend API URL is not configured.' };
  }
  const params = new URLSearchParams({ format, dataset });
  try {
    const resp = await fetch(`${baseUrl}/api/v1/tradestat/automotive-end-use/export?${params.toString()}`, {
      method: 'GET',
      headers: getAuthHeaders(),
    });
    if (!resp.ok) {
      return { ok: false, error: `Export failed (HTTP ${resp.status})`, status: resp.status };
    }
    return { ok: true, data: await resp.text() };
  } catch (err: any) {
    return { ok: false, error: err?.message || 'Network error exporting dataset.' };
  }
}


