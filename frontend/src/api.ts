import type {
  LoginRequest,
  OptionsResponse,
  ScheduleFilters,
  SchedulesResponse,
  SelectOption,
  SessionStatus
} from './types';

type ApiErrorPayload = {
  error?: string;
  detail?: string | Array<{ msg?: string }>;
};

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  const payload = (await response.json()) as T & ApiErrorPayload;

  if (!response.ok) {
    const validationMessage = Array.isArray(payload.detail)
      ? payload.detail.map((entry) => entry.msg).filter(Boolean).join(' · ')
      : payload.detail;
    throw new Error(payload.error || validationMessage || `Falha na requisição (${response.status})`);
  }

  return payload;
}

export function getSession(): Promise<SessionStatus> {
  // A dead/restarting local API must not leave the app stuck on its boot screen.
  return requestJson('/api/session', { signal: AbortSignal.timeout(8000) });
}

export function loginSession(payload: LoginRequest): Promise<SessionStatus> {
  return requestJson('/api/session/login', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(payload)
  });
}

export function logoutSession(): Promise<SessionStatus> {
  return requestJson('/api/session/logout', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: '{}'
  });
}

export function getOptions(
  filters?: ScheduleFilters,
  fresh = false
): Promise<OptionsResponse> {
  const params = new URLSearchParams(filters ? Object.entries(filters) : []);
  if (fresh) {
    params.set('fresh', '1');
  }
  const query = params.size ? `?${params.toString()}` : '';
  return requestJson(`/api/options${query}`);
}

export function getCurricula(courseId: string): Promise<SelectOption[]> {
  const params = new URLSearchParams({ idcurso: courseId });
  return requestJson(`/api/curriculos?${params.toString()}`);
}

export function getSchedules(
  filters: ScheduleFilters,
  page = 1,
  pageSize = 15
): Promise<SchedulesResponse> {
  const params = new URLSearchParams(Object.entries(filters));
  params.set('page', String(page));
  params.set('pageSize', String(pageSize));
  return requestJson(`/api/schedules?${params.toString()}`);
}

export function getCatalogStatus(semester: string): Promise<{
  status: string;
  pagesDone: number;
  pagesTotal: number | null;
  itemCount: number;
  error?: string | null;
  stale?: boolean;
}> {
  const params = new URLSearchParams({ anoSemestre: semester });
  return requestJson(`/api/catalog/status?${params.toString()}`);
}

export function warmCatalog(semester: string): Promise<{
  status: string;
  pagesDone: number;
  pagesTotal: number | null;
  itemCount: number;
  stale?: boolean;
}> {
  const params = new URLSearchParams({ anoSemestre: semester });
  return requestJson(`/api/catalog/warm?${params.toString()}`, { method: 'POST' });
}
