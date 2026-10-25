import type { EventInput } from '@fullcalendar/react';
import {
  DAY_KEYS,
  type ConflictSummary,
  type DayKey,
  type ScheduleItem
} from './types';

export const STORAGE_KEY = 'quadroUFF:selected';

export const DAY_LABELS: Record<DayKey, string> = {
  segunda: 'Segunda',
  terca: 'Terça',
  quarta: 'Quarta',
  quinta: 'Quinta',
  sexta: 'Sexta',
  sabado: 'Sábado'
};

const REFERENCE_DATES: Record<DayKey, string> = {
  segunda: '2026-01-05',
  terca: '2026-01-06',
  quarta: '2026-01-07',
  quinta: '2026-01-08',
  sexta: '2026-01-09',
  sabado: '2026-01-10'
};

export const EVENT_TONES = [
  { background: '#24584f', foreground: '#f0fdfa' },
  { background: '#2b6659', foreground: '#f0fdfa' },
  { background: '#315f46', foreground: '#f0fdf4' },
  { background: '#3b6b4e', foreground: '#f0fdf4' },
  { background: '#476650', foreground: '#f0fdf4' },
  { background: '#386a60', foreground: '#f0fdfa' }
] as const;

export function itemsOverlap(leftItem: ScheduleItem, rightItem: ScheduleItem): boolean {
  return leftItem.meetings.some((left) =>
    rightItem.meetings.some(
      (right) =>
        left.day === right.day &&
        left.startMinutes < right.endMinutes &&
        right.startMinutes < left.endMinutes
    )
  );
}

export function computeConflicts(items: ScheduleItem[]): ConflictSummary {
  const ids = new Set<string>();
  const messages = new Set<string>();

  for (let leftIndex = 0; leftIndex < items.length; leftIndex += 1) {
    for (let rightIndex = leftIndex + 1; rightIndex < items.length; rightIndex += 1) {
      const leftItem = items[leftIndex];
      const rightItem = items[rightIndex];

      for (const left of leftItem.meetings) {
        for (const right of rightItem.meetings) {
          if (
            left.day === right.day &&
            left.startMinutes < right.endMinutes &&
            right.startMinutes < left.endMinutes
          ) {
            ids.add(leftItem.id);
            ids.add(rightItem.id);
            messages.add(
              `${leftItem.code} ${leftItem.classCode} x ${rightItem.code} ${rightItem.classCode} em ${left.dayLabel}`
            );
          }
        }
      }
    }
  }

  return { ids, messages: [...messages] };
}

export function conflictsWithSelected(item: ScheduleItem, selected: ScheduleItem[]): boolean {
  return selected.some((entry) => entry.id !== item.id && itemsOverlap(item, entry));
}

export function formatTimes(item: ScheduleItem): string {
  const parts = DAY_KEYS.map((day) =>
    item.schedule[day] ? `${DAY_LABELS[day]} ${item.schedule[day]}` : null
  ).filter(Boolean);
  return parts.length ? parts.join(' · ') : 'Sem horário informado';
}

export function restoreSelected(): ScheduleItem[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    if (!Array.isArray(parsed)) {
      return [];
    }
    return parsed.filter(
      (item): item is ScheduleItem =>
        Boolean(
          item &&
            typeof item === 'object' &&
            'id' in item &&
            typeof item.id === 'string' &&
            'schedule' in item &&
            item.schedule &&
            'meetings' in item &&
            Array.isArray(item.meetings)
        )
    );
  } catch {
    return [];
  }
}

export function saveSelected(items: ScheduleItem[]): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  } catch {
    // A seleção continua disponível em memória quando o storage está bloqueado.
  }
}

export function mergeSelected(
  selected: ScheduleItem[],
  freshItems: ScheduleItem[],
  authoritative = false
): ScheduleItem[] {
  const freshById = new Map(freshItems.map((item) => [item.id, item]));
  return selected.map((current) => {
    const fresh = freshById.get(current.id);
    if (!fresh) {
      return current;
    }
    return {
      ...current,
      ...fresh,
      professors:
        authoritative || fresh.professors.length
          ? fresh.professors
          : current.professors,
      seatCourses:
        authoritative || fresh.seatCourses.length
          ? fresh.seatCourses
          : current.seatCourses
    };
  });
}

export type CalendarEventDetails = {
  item: ScheduleItem;
  conflict: boolean;
  tone: number;
};

export function toCalendarEvents(
  selected: ScheduleItem[],
  conflictIds: Set<string>
): EventInput[] {
  return selected.flatMap((item, tone) =>
    item.meetings.map((meeting, meetingIndex) => {
      const conflict = conflictIds.has(item.id);
      const colors = conflict
        ? { background: '#fda4af', foreground: '#4c0519' }
        : EVENT_TONES[tone % EVENT_TONES.length];
      const date = REFERENCE_DATES[meeting.day];

      return {
        id: `${item.id}-${meetingIndex}`,
        title: item.name,
        start: `${date}T${meeting.start}:00`,
        end: `${date}T${meeting.end}:00`,
        color: colors.background,
        contrastColor: colors.foreground,
        className: conflict ? 'calendar-event-conflict' : 'calendar-event-normal',
        extendedProps: {
          item,
          conflict,
          tone
        } satisfies CalendarEventDetails
      };
    })
  );
}
