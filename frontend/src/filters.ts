import type { OptionsResponse, ScheduleFilters, SelectOption } from './types';

export function resolvedOption(
  options: SelectOption[],
  preferred: string,
  fallback: string
): string {
  if (options.some((option) => option.value === preferred)) {
    return preferred;
  }
  if (options.some((option) => option.value === fallback)) {
    return fallback;
  }
  return options[0]?.value || '';
}

export function resolveFilters(
  current: ScheduleFilters,
  response: OptionsResponse,
  preserveCurrent: boolean
): ScheduleFilters {
  const source = preserveCurrent ? current : response.defaults;
  return {
    anoSemestre: resolvedOption(
      response.semesters,
      source.anoSemestre,
      response.defaults.anoSemestre
    ),
    cursoFerias: resolvedOption(
      response.vacation,
      source.cursoFerias,
      response.defaults.cursoFerias
    ),
    departamento: resolvedOption(
      response.departments,
      source.departamento,
      response.defaults.departamento
    ),
    curriculo: resolvedOption(
      response.curricula,
      source.curriculo,
      response.defaults.curriculo
    ),
    termo: source.termo,
    professor: source.professor,
    localidade: resolvedOption(
      response.localities,
      source.localidade,
      response.defaults.localidade
    ),
    modalidade: resolvedOption(
      response.modalities,
      source.modalidade,
      response.defaults.modalidade
    ),
    turno: resolvedOption(response.shifts, source.turno, response.defaults.turno),
    curso: resolvedOption(response.courses, source.curso, response.defaults.curso)
  };
}
