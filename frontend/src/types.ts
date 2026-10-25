export const DAY_KEYS = ['segunda', 'terca', 'quarta', 'quinta', 'sexta', 'sabado'] as const;

export type DayKey = (typeof DAY_KEYS)[number];

export interface ScheduleFilters {
  anoSemestre: string;
  cursoFerias: string;
  departamento: string;
  curriculo: string;
  termo: string;
  professor: string;
  localidade: string;
  modalidade: string;
  turno: string;
  curso: string;
}

export interface SelectOption {
  value: string;
  label: string | null;
  selected?: boolean;
  disabled?: boolean;
  idcurriculo?: number | string | null;
  identificador?: string | null;
}

export interface OptionsResponse {
  defaults: ScheduleFilters;
  filters: ScheduleFilters;
  sourceUrl: string;
  updatedAt: string | null;
  semesters: SelectOption[];
  departments: SelectOption[];
  shifts: SelectOption[];
  localities: SelectOption[];
  courses: SelectOption[];
  curricula: SelectOption[];
  vacation: SelectOption[];
  modalities: SelectOption[];
  cached: boolean;
  stale?: boolean;
}

export interface Meeting {
  day: DayKey;
  dayLabel: string;
  start: string;
  end: string;
  startMinutes: number;
  endMinutes: number;
}

export type WeeklySchedule = Record<DayKey, string>;

export interface ScheduleItem {
  id: string;
  turmaId: string | null;
  detailUrl: string | null;
  disciplineId: string | null;
  syllabusPath: string | null;
  anoSemestre: string | null;
  code: string;
  name: string;
  classCode: string;
  seats: number | null;
  modality: string;
  professors: string[];
  seatCourses: string[];
  schedule: WeeklySchedule;
  meetings: Meeting[];
}

export interface SchedulePage {
  page: number;
  url: string;
  count: number;
  hasNext: boolean;
}

export interface SchedulesResponse {
  defaults: ScheduleFilters;
  filters: ScheduleFilters;
  sourceUrl: string;
  updatedAt: string | number | null;
  pagesFetched: number;
  pages: SchedulePage[];
  count: number;
  items: ScheduleItem[];
  truncated: boolean;
  cached: boolean;
  stale?: boolean;
  authenticated?: boolean;
  browserRestored?: boolean;
  browserRestoredCount?: number;
  page?: number;
  pageSize?: number;
  totalPages?: number;
  syncing?: boolean;
  sync?: {
    status: string;
    pagesDone: number;
    pagesTotal: number | null;
    itemCount: number;
    error?: string | null;
    stale?: boolean;
  };
}

export interface SessionStatus {
  authenticated: boolean;
  username: string | null;
  lastLoginAt: number | null;
  expiresAt: number | null;
  lastError: string | null;
}

export interface LoginRequest {
  username: string;
  password: string;
  remember: boolean;
}

export interface ConflictSummary {
  ids: Set<string>;
  messages: string[];
}

export type Notice = {
  severity: 'error' | 'success' | 'info';
  message: string;
} | null;

export const EMPTY_FILTERS: ScheduleFilters = {
  anoSemestre: '',
  cursoFerias: '',
  departamento: '',
  curriculo: '',
  termo: '',
  professor: '',
  localidade: '',
  modalidade: '',
  turno: '',
  curso: ''
};
