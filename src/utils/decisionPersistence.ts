import { ApiResult } from '../api/client';

export type AuditPersistenceState =
  | 'backend_confirmed'
  | 'backend_unconfirmed'
  | 'backend_unavailable'
  | 'local_only';

export function getAuditPersistenceLabel(state: AuditPersistenceState): string {
  switch (state) {
    case 'backend_confirmed':
      return 'Audit Persistence: Backend Action Accepted (data/decision_queue.json)';
    case 'backend_unconfirmed':
      return 'Audit Persistence: Backend Configured (Awaiting Action Confirmation)';
    case 'backend_unavailable':
      return 'Audit Persistence: Backend Unavailable — Local Session Only';
    case 'local_only':
    default:
      return 'Audit Persistence: Local Session-Only (resets on refresh)';
  }
}

export interface DecisionPersistenceOutcome {
  persistedInBackend: boolean;
  persistenceState: AuditPersistenceState;
  errorDetail?: string;
  data?: any;
}

export async function executeDecisionActionWithPersistence(
  apiConfigured: boolean,
  postStrictFn: () => Promise<ApiResult<any>>
): Promise<DecisionPersistenceOutcome> {
  if (!apiConfigured) {
    return {
      persistedInBackend: false,
      persistenceState: 'local_only',
    };
  }

  try {
    const res = await postStrictFn();
    if (!res.ok) {
      return {
        persistedInBackend: false,
        persistenceState: 'backend_unavailable',
        errorDetail: res.error,
      };
    }
    const body = res.data;
    if (!body || body.success !== true || !Array.isArray(body.audit_trail)) {
      return {
        persistedInBackend: false,
        persistenceState: 'backend_unavailable',
        errorDetail: 'Backend response missing explicit persistence confirmation (success / audit_trail).',
      };
    }
    return {
      persistedInBackend: true,
      persistenceState: 'backend_confirmed',
      data: body,
    };
  } catch (err: any) {
    return {
      persistedInBackend: false,
      persistenceState: 'backend_unavailable',
      errorDetail: err?.message || 'Network or parsing failure while contacting decision backend.',
    };
  }
}
