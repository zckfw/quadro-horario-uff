import { describe, expect, it } from 'vitest';
import {
  computeConflicts,
  itemsOverlap,
  mergeSelected,
  toCalendarEvents
} from './schedule';
import type { Meeting, ScheduleItem, WeeklySchedule } from './types';

const emptySchedule: WeeklySchedule = {
  segunda: '',
  terca: '',
  quarta: '',
  quinta: '',
  sexta: '',
  sabado: ''
};

function meeting(start: number, end: number): Meeting {
  const time = (minutes: number) =>
    `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
  return {
    day: 'segunda',
    dayLabel: 'Segunda',
    start: time(start),
    end: time(end),
    startMinutes: start,
    endMinutes: end
  };
}

function scheduleItem(id: string, meetings: Meeting[], overrides: Partial<ScheduleItem> = {}): ScheduleItem {
  return {
    id,
    turmaId: id,
    detailUrl: null,
    disciplineId: null,
    syllabusPath: null,
    anoSemestre: '20262',
    code: `COD${id}`,
    name: `Disciplina ${id}`,
    classCode: 'A1',
    seats: 10,
    modality: 'Presencial',
    professors: [],
    seatCourses: [],
    schedule: { ...emptySchedule },
    meetings,
    ...overrides
  };
}

describe('conflitos de horário', () => {
  it('detecta sobreposição estrita', () => {
    expect(itemsOverlap(scheduleItem('1', [meeting(540, 660)]), scheduleItem('2', [meeting(600, 720)]))).toBe(true);
  });

  it('não considera horários adjacentes como conflito', () => {
    expect(itemsOverlap(scheduleItem('1', [meeting(540, 660)]), scheduleItem('2', [meeting(660, 780)]))).toBe(false);
  });

  it('marca os dois itens e deduplica a mensagem', () => {
    const first = scheduleItem('1', [meeting(540, 660), meeting(540, 660)]);
    const second = scheduleItem('2', [meeting(600, 720)]);
    const conflicts = computeConflicts([first, second]);
    expect([...conflicts.ids]).toEqual(['1', '2']);
    expect(conflicts.messages).toHaveLength(1);
  });
});

describe('migração de dados da grade', () => {
  it('preserva metadados legados da seleção quando a resposta não é autoritativa', () => {
    const current = scheduleItem('1', [], {
      professors: ['Ada Lovelace'],
      seatCourses: ['Ciência da Computação']
    });
    const fresh = scheduleItem('1', [meeting(540, 660)], {
      professors: [],
      seatCourses: []
    });
    const [merged] = mergeSelected([current], [fresh]);
    expect(merged.professors).toEqual(['Ada Lovelace']);
    expect(merged.seatCourses).toEqual(['Ciência da Computação']);
    expect(merged.meetings).toHaveLength(1);
  });

  it('aceita vazio autenticado e remove metadados antigos da seleção', () => {
    const current = scheduleItem('1', [], {
      professors: ['Ada Lovelace'],
      seatCourses: ['Ciência da Computação']
    });
    const fresh = scheduleItem('1', [meeting(540, 660)]);
    const [merged] = mergeSelected([current], [fresh], true);
    expect(merged.professors).toEqual([]);
    expect(merged.seatCourses).toEqual([]);
  });

  it('converte segunda-feira para a data sintética esperada no calendário', () => {
    const [event] = toCalendarEvents([scheduleItem('1', [meeting(540, 660)])], new Set());
    expect(event.start).toBe('2026-01-05T09:00:00');
    expect(event.end).toBe('2026-01-05T11:00:00');
  });
});
