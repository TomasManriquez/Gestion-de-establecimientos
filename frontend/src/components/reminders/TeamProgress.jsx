import React from 'react';
import { Users } from 'lucide-react';
import { ProportionBar, countsLabel } from './Bars';
import { CARD } from './SummaryCard';

/** Avance por equipo: nombre, `n / m` entregados y una barra fina. Sin equipos con recordatorios no se muestra. */
export default function TeamProgress({ teams }) {
  if (teams.length === 0) return null;
  return (
    <section aria-labelledby="team-progress-title" className={`${CARD} flex flex-col gap-4 px-5 py-5 sm:px-6 xl:flex-row xl:items-center xl:gap-0`}>
      <h2 id="team-progress-title" className="flex shrink-0 items-center gap-2 text-base font-bold leading-tight text-slep-ink xl:w-32 xl:pr-4">
        <Users className="size-5 shrink-0 text-slep-blue" aria-hidden="true" />Avance por equipo
      </h2>
      <ul className="grid min-w-0 flex-1 gap-4 sm:grid-cols-2 xl:grid-cols-4 xl:gap-0 [&>li]:min-w-0 xl:[&>li]:border-l xl:[&>li]:border-slep-line/70 xl:[&>li]:px-5">
        {teams.map((t) => (
          <li key={t.slug} className="flex flex-col gap-2">
            <div className="flex items-baseline gap-2.5">
              <span className="min-w-0 flex-1 break-words text-sm font-bold text-slep-ink">{t.name}</span>
              <span className="shrink-0 text-[13px] text-slep-muted">{t.done} / {t.total}</span>
            </div>
            <ProportionBar counts={t.counts} className="h-1.5" label={`${t.name}: ${countsLabel(t.counts)}`} />
          </li>
        ))}
      </ul>
    </section>
  );
}
