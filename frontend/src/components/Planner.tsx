import type { ConflictSummary, ScheduleItem } from '../types';
import { Trash2 } from 'lucide-react';
import ScheduleCalendar from './ScheduleCalendar';
export default function Planner({selected,conflicts,onRemove,onClear}:{selected:ScheduleItem[];conflicts:ConflictSummary;onRemove:(id:string)=>void;onClear:()=>void}){return <section className="planner">{(selected.length>0||conflicts.messages.length>0)&&<div className="planner-tools">{conflicts.messages.length>0&&<p className="notice notice-error">{conflicts.messages.join(' · ')}</p>}{selected.length>0&&<button className="button button-ghost clear-schedule" onClick={onClear}><Trash2 size={15}/> Limpar grade</button>}</div>}<ScheduleCalendar selected={selected} conflictIds={conflicts.ids} onRemove={onRemove}/></section>}
