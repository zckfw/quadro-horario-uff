import { describe, expect, it } from 'vitest';
import {
  applyScheduleMetadataCache,
  clearEnrichmentCache,
  SCHEDULE_METADATA_MAX_ENTRIES,
  SCHEDULE_METADATA_STORAGE_KEY,
  SCHEDULE_PROFESSORS_RETENTION_MS,
  SCHEDULE_SEAT_COURSES_RETENTION_MS
} from './scheduleMetadataCache';
import type {
  ScheduleFilters,
  ScheduleItem,
  SchedulesResponse,
  WeeklySchedule
} from './types';

const NOW = 1_800_000_000_000;

class MemoryStorage {
  private readonly values = new Map<string, string>();

  getItem(key: string): string | null {
    return this.values.get(key) ?? null;
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value);
  }

  removeItem(key: string): void {
    this.values.delete(key);
  }
}

const emptySchedule: WeeklySchedule = {
  segunda: '',
  terca: '',
  quarta: '',
  quinta: '',
  sexta: '',
  sabado: ''
};

const filters = (anoSemestre: string): ScheduleFilters => ({
  anoSemestre,
  cursoFerias: '',
  departamento: '',
  curriculo: '',
  termo: '',
  professor: '',
  localidade: '',
  modalidade: '',
  turno: '',
  curso: ''
});

function item(
  turmaId: string,
  anoSemestre = '20262',
  overrides: Partial<ScheduleItem> = {}
): ScheduleItem {
  return {
    id: turmaId,
    turmaId,
    detailUrl: null,
    disciplineId: null,
    syllabusPath: null,
    anoSemestre,
    code: `COD${turmaId}`,
    name: `Disciplina ${turmaId}`,
    classCode: 'A1',
    seats: 10,
    modality: 'Presencial',
    professors: [],
    seatCourses: [],
    schedule: { ...emptySchedule },
    meetings: [],
    ...overrides
  };
}

function response(
  items: ScheduleItem[],
  anoSemestre = '20262'
): SchedulesResponse {
  return {
    defaults: filters(anoSemestre),
    filters: filters(anoSemestre),
    sourceUrl: 'https://example.test/horarios',
    updatedAt: null,
    pagesFetched: 1,
    pages: [],
    count: items.length,
    items,
    truncated: false,
    cached: false
  };
}

describe('cache de metadados enriquecidos de turmas', () => {
  it('restaura metadados autenticados quando a resposta pública vier vazia', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([
        item('10', '20262', {
          professors: ['Ada Lovelace'],
          seatCourses: ['Ciência da Computação']
        })
      ]),
      true,
      { storage, now: NOW }
    );

    const restored = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + 1000 }
    );

    expect(restored.items[0].professors).toEqual(['Ada Lovelace']);
    expect(restored.items[0].seatCourses).toEqual(['Ciência da Computação']);
    expect(restored.browserRestored).toBe(true);
    expect(restored.browserRestoredCount).toBe(1);
  });

  it('sobrescreve um valor antigo com o novo valor autenticado', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Docente antigo'] })]),
      true,
      { storage, now: NOW }
    );
    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Docente novo'] })]),
      true,
      { storage, now: NOW + 1000 }
    );

    const restored = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + 2000 }
    );
    expect(restored.items[0].professors).toEqual(['Docente novo']);
  });

  it('aprende um campo público não vazio, mas não aprende uma resposta stale', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Docente inicial'] })]),
      false,
      { storage, now: NOW }
    );

    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Cópia stale'] })]),
      false,
      { storage, now: NOW + 1000, observed: false }
    );
    const afterStale = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + 2000 }
    );
    expect(afterStale.items[0].professors).toEqual(['Docente inicial']);

    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Docente público novo'] })]),
      false,
      { storage, now: NOW + 3000 }
    );
    const afterPublicObservation = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + 4000 }
    );
    expect(afterPublicObservation.items[0].professors).toEqual([
      'Docente público novo'
    ]);
  });

  it('trata vazio autenticado como autoritativo e remove o campo salvo', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([item('10', '20262', { professors: ['Docente removido'] })]),
      true,
      { storage, now: NOW }
    );
    applyScheduleMetadataCache(response([item('10')]), true, {
      storage,
      now: NOW + 1000
    });

    const publicResult = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + 2000 }
    );
    expect(publicResult.items[0].professors).toEqual([]);
    expect(publicResult.browserRestoredCount).toBe(0);
  });

  it('expira cursos em seis horas, professores em trinta dias e não renova ao restaurar', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([
        item('10', '20262', {
          professors: ['Ada Lovelace'],
          seatCourses: ['Ciência da Computação']
        })
      ]),
      true,
      { storage, now: NOW }
    );

    const afterSeatCourseTtl = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + SCHEDULE_SEAT_COURSES_RETENTION_MS + 1 }
    );
    expect(afterSeatCourseTtl.items[0].professors).toEqual(['Ada Lovelace']);
    expect(afterSeatCourseTtl.items[0].seatCourses).toEqual([]);

    const afterProfessorTtl = applyScheduleMetadataCache(
      response([item('10')]),
      false,
      { storage, now: NOW + SCHEDULE_PROFESSORS_RETENTION_MS + 1 }
    );
    expect(afterProfessorTtl.items[0].professors).toEqual([]);
    expect(afterProfessorTtl.browserRestoredCount).toBe(0);
  });

  it('não mistura a mesma turma entre semestres', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([item('10', '20261', { professors: ['Docente 2026.1'] })], '20261'),
      true,
      { storage, now: NOW }
    );

    const otherSemester = applyScheduleMetadataCache(
      response([item('10', '20262')], '20262'),
      false,
      { storage, now: NOW + 1000 }
    );
    expect(otherSemester.items[0].professors).toEqual([]);
    expect(otherSemester.browserRestoredCount).toBe(0);
  });

  it('nunca reintroduz uma turma ausente da lista atual da API', () => {
    const storage = new MemoryStorage();
    applyScheduleMetadataCache(
      response([item('antiga', '20262', { professors: ['Ada Lovelace'] })]),
      true,
      { storage, now: NOW }
    );

    const current = applyScheduleMetadataCache(
      response([item('nova')]),
      false,
      { storage, now: NOW + 1000 }
    );
    expect(current.items.map((entry) => entry.id)).toEqual(['nova']);
  });

  it('tolera conteúdo corrompido, falha de quota e permite limpeza explícita', () => {
    const storage = new MemoryStorage();
    storage.setItem(SCHEDULE_METADATA_STORAGE_KEY, '{inválido');
    const broken = applyScheduleMetadataCache(response([item('10')]), false, {
      storage,
      now: NOW
    });
    expect(broken.items).toHaveLength(1);

    const quotaStorage = {
      getItem: () => null,
      setItem: () => {
        throw new DOMException('Quota excedida', 'QuotaExceededError');
      },
      removeItem: () => undefined
    };
    expect(() =>
      applyScheduleMetadataCache(
        response([item('10', '20262', { professors: ['Ada Lovelace'] })]),
        true,
        { storage: quotaStorage, now: NOW }
      )
    ).not.toThrow();

    clearEnrichmentCache(storage);
    expect(storage.getItem(SCHEDULE_METADATA_STORAGE_KEY)).toBeNull();
  });

  it('limita o armazenamento ao teto LRU configurado', () => {
    const storage = new MemoryStorage();
    const manyItems = Array.from(
      { length: SCHEDULE_METADATA_MAX_ENTRIES + 1 },
      (_, index) => item(String(index), '20262', { professors: [`Docente ${index}`] })
    );
    applyScheduleMetadataCache(response(manyItems), true, { storage, now: NOW });

    const stored = JSON.parse(storage.getItem(SCHEDULE_METADATA_STORAGE_KEY) || '{}') as {
      entries?: unknown[];
    };
    expect(stored.entries).toHaveLength(SCHEDULE_METADATA_MAX_ENTRIES);
  });
});
