import type { ScheduleItem, SchedulesResponse } from './types';

export const SCHEDULE_METADATA_STORAGE_KEY = 'quadroUFF:schedule-metadata:v1';
export const SCHEDULE_PROFESSORS_RETENTION_MS = 30 * 24 * 60 * 60 * 1000;
export const SCHEDULE_SEAT_COURSES_RETENTION_MS = 6 * 60 * 60 * 1000;
export const SCHEDULE_METADATA_MAX_ENTRIES = 3000;

const CACHE_VERSION = 1;
const MAX_ID_LENGTH = 160;
const MAX_VALUES_PER_FIELD = 50;
const MAX_VALUE_LENGTH = 240;
const MAX_SERIALIZED_CACHE_CHARS = 1_500_000;
const MAX_CLOCK_SKEW_MS = 5 * 60 * 1000;

type StorageLike = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

type CachedField = {
  values: string[];
  savedAt: number;
};

type CachedMetadata = {
  semester: string;
  turma: string;
  professors?: CachedField;
  seatCourses?: CachedField;
  lastAccessedAt: number;
};

type StoredCache = {
  version: typeof CACHE_VERSION;
  entries: CachedMetadata[];
};

export type ScheduleMetadataCacheOptions = {
  storage?: StorageLike | null;
  now?: number;
  observed?: boolean;
};

function browserStorage(): StorageLike | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage;
  } catch {
    return null;
  }
}

function identityPart(value: unknown): string | null {
  if (typeof value !== 'string') {
    return null;
  }
  const normalized = value.trim();
  return normalized && normalized.length <= MAX_ID_LENGTH ? normalized : null;
}

function normalizedValues(value: unknown): string[] {
  if (!Array.isArray(value)) {
    return [];
  }

  const seen = new Set<string>();
  const normalized: string[] = [];
  for (const candidate of value) {
    if (typeof candidate !== 'string') {
      continue;
    }
    const text = candidate.trim();
    if (!text || text.length > MAX_VALUE_LENGTH || seen.has(text)) {
      continue;
    }
    seen.add(text);
    normalized.push(text);
    if (normalized.length >= MAX_VALUES_PER_FIELD) {
      break;
    }
  }
  return normalized;
}

function validTimestamp(value: unknown, now: number): value is number {
  return (
    typeof value === 'number' &&
    Number.isFinite(value) &&
    value > 0 &&
    value <= now + MAX_CLOCK_SKEW_MS
  );
}

function parseField(
  value: unknown,
  now: number,
  retentionMs: number
): CachedField | undefined {
  if (!value || typeof value !== 'object') {
    return undefined;
  }
  const candidate = value as Record<string, unknown>;
  const values = normalizedValues(candidate.values);
  if (!values.length || !validTimestamp(candidate.savedAt, now)) {
    return undefined;
  }
  if (now - candidate.savedAt >= retentionMs) {
    return undefined;
  }
  return { values, savedAt: candidate.savedAt };
}

function entryKey(semester: string, turma: string): string {
  return JSON.stringify([semester, turma]);
}

function chooseNewer(
  first: CachedField | undefined,
  second: CachedField | undefined
): CachedField | undefined {
  if (!first) return second;
  if (!second) return first;
  return second.savedAt > first.savedAt ? second : first;
}

function parseCache(raw: string | null, now: number): Map<string, CachedMetadata> {
  if (!raw) {
    return new Map();
  }

  try {
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') {
      return new Map();
    }
    const root = parsed as Record<string, unknown>;
    if (root.version !== CACHE_VERSION || !Array.isArray(root.entries)) {
      return new Map();
    }

    const result = new Map<string, CachedMetadata>();
    for (const value of root.entries.slice(0, SCHEDULE_METADATA_MAX_ENTRIES * 4)) {
      if (!value || typeof value !== 'object') {
        continue;
      }
      const candidate = value as Record<string, unknown>;
      const semester = identityPart(candidate.semester);
      const turma = identityPart(candidate.turma);
      if (!semester || !turma) {
        continue;
      }

      const professors = parseField(
        candidate.professors,
        now,
        SCHEDULE_PROFESSORS_RETENTION_MS
      );
      const seatCourses = parseField(
        candidate.seatCourses,
        now,
        SCHEDULE_SEAT_COURSES_RETENTION_MS
      );
      if (!professors && !seatCourses) {
        continue;
      }
      const fallbackAccess = Math.max(
        professors?.savedAt || 0,
        seatCourses?.savedAt || 0
      );
      const lastAccessedAt = validTimestamp(candidate.lastAccessedAt, now)
        ? candidate.lastAccessedAt
        : fallbackAccess;
      const key = entryKey(semester, turma);
      const existing = result.get(key);
      if (!existing) {
        result.set(key, {
          semester,
          turma,
          professors,
          seatCourses,
          lastAccessedAt
        });
        continue;
      }

      existing.professors = chooseNewer(existing.professors, professors);
      existing.seatCourses = chooseNewer(existing.seatCourses, seatCourses);
      existing.lastAccessedAt = Math.max(existing.lastAccessedAt, lastAccessedAt);
    }
    return result;
  } catch {
    return new Map();
  }
}

function readCache(storage: StorageLike, now: number): Map<string, CachedMetadata> {
  try {
    return parseCache(storage.getItem(SCHEDULE_METADATA_STORAGE_KEY), now);
  } catch {
    return new Map();
  }
}

function writeCache(storage: StorageLike, entries: Map<string, CachedMetadata>): void {
  const sorted = [...entries.values()]
    .filter((entry) => entry.professors || entry.seatCourses)
    .sort((left, right) => right.lastAccessedAt - left.lastAccessedAt)
    .slice(0, SCHEDULE_METADATA_MAX_ENTRIES);
  const kept: CachedMetadata[] = [];
  let serializedCharacters = JSON.stringify({ version: CACHE_VERSION, entries: [] }).length;
  for (const entry of sorted) {
    const entryCharacters = JSON.stringify(entry).length + (kept.length ? 1 : 0);
    if (serializedCharacters + entryCharacters > MAX_SERIALIZED_CACHE_CHARS) {
      break;
    }
    kept.push(entry);
    serializedCharacters += entryCharacters;
  }
  const cache: StoredCache = { version: CACHE_VERSION, entries: kept };
  try {
    storage.setItem(SCHEDULE_METADATA_STORAGE_KEY, JSON.stringify(cache));
  } catch {
    // A busca continua funcionando quando o armazenamento está indisponível ou cheio.
  }
}

function itemIdentity(
  item: ScheduleItem,
  fallbackSemester: string
): { semester: string; turma: string } | null {
  const semester = identityPart(item.anoSemestre) || identityPart(fallbackSemester);
  // A UFF normalmente fornece turmaId. O id da própria resposta é o fallback
  // estável produzido pelo parser quando não existe link de detalhe da turma.
  const turma = identityPart(item.turmaId) || identityPart(item.id);
  return semester && turma ? { semester, turma } : null;
}

/**
 * Persists current observed metadata and overlays it on fields hidden from public
 * responses. Authenticated observations are authoritative, including empty fields.
 * The schedule list itself always remains exactly the current API list.
 */
export function applyScheduleMetadataCache(
  response: SchedulesResponse,
  authoritative: boolean,
  options: ScheduleMetadataCacheOptions = {}
): SchedulesResponse {
  const now =
    typeof options.now === 'number' && Number.isFinite(options.now)
      ? options.now
      : Date.now();
  const storage = options.storage === undefined ? browserStorage() : options.storage;
  const observed = options.observed !== false;
  if (!storage) {
    return {
      ...response,
      browserRestored: false,
      browserRestoredCount: 0
    };
  }

  const entries = readCache(storage, now);
  let browserRestoredCount = 0;
  const items = response.items.map((item) => {
    const identity = itemIdentity(item, response.filters.anoSemestre);
    if (!identity) {
      return item;
    }

    const key = entryKey(identity.semester, identity.turma);
    const existing = entries.get(key);
    const apiProfessors = normalizedValues(item.professors);
    const apiSeatCourses = normalizedValues(item.seatCourses);

    const next: CachedMetadata = existing || {
      ...identity,
      lastAccessedAt: now
    };
    const restoredProfessors =
      !apiProfessors.length && !authoritative ? existing?.professors : undefined;
    const restoredSeatCourses =
      !apiSeatCourses.length && !authoritative ? existing?.seatCourses : undefined;

    if (observed && apiProfessors.length) {
      next.professors = { values: apiProfessors, savedAt: now };
    } else if (observed && authoritative) {
      next.professors = undefined;
    }
    if (observed && apiSeatCourses.length) {
      next.seatCourses = { values: apiSeatCourses, savedAt: now };
    } else if (observed && authoritative) {
      next.seatCourses = undefined;
    }

    const usedCache = Boolean(restoredProfessors || restoredSeatCourses);
    const learnedFromApi =
      observed && Boolean(apiProfessors.length || apiSeatCourses.length);
    if (usedCache || learnedFromApi || (observed && authoritative)) {
      next.lastAccessedAt = now;
    }
    if (next.professors || next.seatCourses) {
      entries.set(key, next);
    } else {
      entries.delete(key);
    }

    if (!restoredProfessors && !restoredSeatCourses) {
      return item;
    }

    browserRestoredCount += 1;
    return {
      ...item,
      professors: restoredProfessors
        ? [...restoredProfessors.values]
        : item.professors,
      seatCourses: restoredSeatCourses
        ? [...restoredSeatCourses.values]
        : item.seatCourses
    };
  });

  writeCache(storage, entries);
  return {
    ...response,
    items,
    browserRestored: browserRestoredCount > 0,
    browserRestoredCount
  };
}

export function clearEnrichmentCache(storage: StorageLike | null = browserStorage()): void {
  if (!storage) {
    return;
  }
  try {
    storage.removeItem(SCHEDULE_METADATA_STORAGE_KEY);
  } catch {
    // Storage bloqueado: não há estado do aplicativo que precise ser recuperado.
  }
}
