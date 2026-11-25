import React, { useRef } from 'react';
import { CircleAlert } from 'lucide-react';
import { cn } from '@/lib/utils';
import { TABS } from '@/lib/reminders';
import { CARD } from './SummaryCard';
import FilterMenu from './FilterMenu';
import ReminderRow from './ReminderRow';

/** Pestañas por estado (patrón WAI-ARIA: flechas, Inicio y Fin) más los filtros de equipo e instrumento. */
export default function ReminderList({ rows, counts, tab, onTab, filters, options, onFilter, openIds, onToggle, rowProps }) {
  const refs = useRef({});
  const tabs = TABS.filter((t) => t.key !== 'cancelled' || counts.cancelled > 0 || tab === 'cancelled');

  const onKeyDown = (e) => {
    const i = tabs.findIndex((t) => t.key === tab);
    const next = { ArrowRight: (i + 1) % tabs.length, ArrowLeft: (i - 1 + tabs.length) % tabs.length, Home: 0, End: tabs.length - 1 }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    onTab(tabs[next].key);
    refs.current[tabs[next].key]?.focus();
  };

  return (
    <section aria-label="Lista de recordatorios" className={`${CARD} min-w-0`}>
      <div className="flex flex-col gap-1 border-b border-slep-line/70 px-4 sm:px-6 xl:flex-row xl:items-center xl:gap-4">
        <div role="tablist" aria-label="Filtrar por estado" onKeyDown={onKeyDown}
          className="-mb-px flex min-w-0 flex-1 gap-5 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
          {tabs.map((t) => {
            const on = t.key === tab;
            const hot = t.key === 'alert' && counts.alert > 0;
            return (
              <button key={t.key} ref={(el) => { refs.current[t.key] = el; }} type="button" role="tab" id={`tab-${t.key}`}
                aria-selected={on} aria-controls="reminders-panel" tabIndex={on ? 0 : -1} onClick={() => onTab(t.key)}
                className={cn('inline-flex min-h-[52px] shrink-0 items-center gap-2 whitespace-nowrap border-b-[3px] px-0.5 text-[15px] font-bold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none',
                  on ? 'border-slep-blue text-slep-navy' : 'border-transparent text-slep-muted hover:text-slep-ink')}>
                {t.key === 'alert' && <CircleAlert className="size-4 text-rose-700" aria-hidden="true" />}
                {t.label}
                <span className={cn('min-w-[22px] rounded-md px-1.5 py-px text-center text-xs font-bold',
                  hot ? 'bg-rose-100 text-rose-900' : on ? 'bg-[#dcedf8] text-slep-navy' : 'bg-slate-100 text-slate-700')}>{counts[t.key]}</span>
              </button>
            );
          })}
        </div>
        <div className="flex shrink-0 items-center justify-end gap-1 pb-1 xl:pb-0">
          <FilterMenu label="Equipo" value={filters.team} onChange={(v) => onFilter('team', v)}
            options={options.teams.map((t) => ({ value: t.slug, label: t.name }))} />
          <FilterMenu label="Instrumento" value={filters.instrument} onChange={(v) => onFilter('instrument', v)}
            options={options.instruments.map((i) => ({ value: i, label: i }))} />
        </div>
      </div>
      <div role="tabpanel" id="reminders-panel" aria-labelledby={`tab-${tab}`} tabIndex={-1}>
        {rows.length === 0
          ? <p className="px-6 py-10 text-center text-sm text-slep-muted">No hay recordatorios con estos filtros.</p>
          : rows.map((r) => <ReminderRow key={r.id} reminder={r} open={Boolean(openIds[r.id])} onToggle={onToggle} {...rowProps} />)}
      </div>
    </section>
  );
}
