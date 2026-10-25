import { describe, expect, it } from 'vitest';
import { resolveFilters } from './filters';
import { EMPTY_FILTERS, type OptionsResponse, type SelectOption } from './types';

function option(value: string): SelectOption {
  return { value, label: value };
}

function optionsResponse(): OptionsResponse {
  const defaults = {
    ...EMPTY_FILTERS,
    anoSemestre: '20262',
    curso: 'default-course',
    curriculo: 'default-curriculum'
  };
  return {
    defaults,
    filters: defaults,
    sourceUrl: '',
    updatedAt: null,
    semesters: [option('20262')],
    departments: [option('')],
    shifts: [option('')],
    localities: [option('')],
    courses: [option('default-course'), option('selected-course')],
    curricula: [option('default-curriculum'), option('selected-curriculum')],
    vacation: [option('')],
    modalities: [option('')],
    cached: false
  };
}

describe('resolveFilters', () => {
  it('preserva filtros válidos e os termos digitados ao atualizar', () => {
    const current = {
      ...EMPTY_FILTERS,
      anoSemestre: '20262',
      curso: 'selected-course',
      curriculo: 'selected-curriculum',
      termo: 'Cálculo',
      professor: 'Ada'
    };

    expect(resolveFilters(current, optionsResponse(), true)).toEqual(current);
  });

  it('usa o padrão atualizado quando uma opção selecionada deixou de existir', () => {
    const current = {
      ...EMPTY_FILTERS,
      anoSemestre: '20251',
      curso: 'removed-course',
      curriculo: 'removed-curriculum'
    };

    const resolved = resolveFilters(current, optionsResponse(), true);
    expect(resolved.anoSemestre).toBe('20262');
    expect(resolved.curso).toBe('default-course');
    expect(resolved.curriculo).toBe('default-curriculum');
  });
});
