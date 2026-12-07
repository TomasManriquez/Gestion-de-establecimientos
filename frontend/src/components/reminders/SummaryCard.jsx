import React from 'react';
import { CircleCheck, FolderOpen } from 'lucide-react';
import { ITEM_ORDER, ITEM_STATES } from '@/lib/reminders';
import { ProportionBar, countsLabel } from './Bars';
import DueTimeline from './DueTimeline';

export const CARD = 'rounded-2xl border border-slep-line bg-white shadow-[0_8px_24px_rgba(23,50,77,.05)]';
const LEGEND = { approved: ['aprobado', 'aprobados'], under_review: ['por revisar', 'por revisar'], rejected: ['rechazado', 'rechazados'],
  pending: ['pendiente', 'pendientes'] };

/** Tarjeta superior: lo entregado con su barra y leyenda, y los vencimientos próximos. */
export default function SummaryCard({ summary, reminders, action = null }) {
  const { counts, delivered, total, alerts, reminders: active } = summary;
  return (
    <section aria-labelledby="reminders-title" className={`${CARD} flex flex-col gap-6 p-5 sm:p-6 xl:flex-row xl:gap-0`}>
      <div className="flex min-w-0 flex-1 flex-col gap-5 xl:pr-8">
        <div className="flex items-center gap-4 sm:gap-5">
          <span className="grid size-14 shrink-0 place-items-center rounded-full bg-[#e4f0f9] sm:size-[68px]">
            <FolderOpen className="size-7 text-slep-blue sm:size-[30px]" strokeWidth={1.8} aria-hidden="true" />
          </span>
          <div className="flex min-w-0 flex-col gap-2">
            <div>
              <h1 id="reminders-title" className="text-2xl font-bold leading-tight text-slep-ink">Recordatorios</h1>
              <p className="mt-1 text-sm text-slep-muted">Entrega de medios de verificación por indicador</p>
            </div>
            {action}
            <p className="inline-flex max-w-full flex-wrap items-center gap-x-2.5 gap-y-0.5 self-start rounded-xl bg-[#eaf3fa] px-3.5 py-1.5 text-sm text-slep-ink">
              <CircleCheck className="size-[18px] shrink-0 text-slep-blue" aria-hidden="true" />
              <span><b className="text-xl text-slep-navy">{delivered}</b> de {total} medios entregados</span>
            </p>
          </div>
        </div>
        <ProportionBar counts={counts} label={`Medios de verificación: ${countsLabel(counts)}`} />
        <ul className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
          {ITEM_ORDER.filter((k) => counts[k] > 0).map((k) => (
            <li key={k} className="flex items-center gap-2">
              <span className={`size-2.5 rounded-full ${ITEM_STATES[k].dot}`} aria-hidden="true" />
              {counts[k]} {LEGEND[k][counts[k] === 1 ? 0 : 1]}
            </li>
          ))}
        </ul>
        {alerts > 0 && (
          <p className="text-sm text-slep-muted">
            <b className="text-rose-800">{alerts} {alerts === 1 ? 'recordatorio en alerta' : 'recordatorios en alerta'}</b> de {active} activos
          </p>
        )}
      </div>
      <div className="flex min-w-0 flex-[2] flex-col gap-3 border-t border-slep-line/70 pt-6 xl:border-l xl:border-t-0 xl:pl-8 xl:pt-0">
        <h2 className="text-[17px] font-bold text-slep-ink">Vencimientos próximos</h2>
        <DueTimeline reminders={reminders} />
      </div>
    </section>
  );
}
