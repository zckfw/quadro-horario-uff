import { ChevronDown, Search, SlidersHorizontal } from 'lucide-react';
import type { FormEvent } from 'react';
import type { OptionsResponse, ScheduleFilters, SelectOption } from '../types';

type Props = {
  busy: boolean;
  filters: ScheduleFilters;
  options: OptionsResponse | null;
  onFilterChange: <Key extends keyof ScheduleFilters>(key: Key, value: ScheduleFilters[Key]) => void;
  onSearch: () => Promise<void>;
};

function SelectField({ value, options, disabled, onChange }: {
  value: string;
  options: SelectOption[];
  disabled: boolean;
  onChange: (value: string) => void;
}) {
  return <label className="field"><span>Semestre</span><select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
    {options.map((option, index) => <option key={`${option.value}-${index}`} value={option.value} disabled={Boolean(option.disabled)}>{option.label || option.value}</option>)}
  </select></label>;
}

export default function FilterPanel({ busy, filters, options, onFilterChange, onSearch }: Props) {
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await onSearch();
  }
  return <section className="search-panel" aria-label="Busca no catálogo"><p className="course-scope">Curso disponível: <strong>Ciência da Computação</strong></p><form onSubmit={submit}>
    <div className="search-primary">
      <label className="field search-term"><span>Matéria, código ou professor</span><input type="search" value={filters.termo} placeholder="Ex.: Cálculo I, GAN00123 ou nome do docente" disabled={busy} onChange={(event) => onFilterChange('termo', event.target.value)} /></label>
      <SelectField value={filters.anoSemestre} options={options?.semesters || []} disabled={busy || !options} onChange={(value) => onFilterChange('anoSemestre', value)} />
      <button className="button button-primary search-submit" type="submit" disabled={busy || !options}><Search size={17}/> Buscar turmas</button>
    </div>
    <details className="advanced-filters"><summary><SlidersHorizontal size={15}/> Busca por professor <ChevronDown size={15}/></summary><div className="advanced-grid advanced-grid-single"><label className="field"><span>Nome do professor</span><input type="search" value={filters.professor} disabled={busy} onChange={(event) => onFilterChange('professor', event.target.value)} /></label><p className="search-hint">A busca principal também procura por nome de professor.</p></div></details>
  </form></section>;
}
