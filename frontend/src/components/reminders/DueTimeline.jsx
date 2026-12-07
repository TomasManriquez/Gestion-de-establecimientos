import React from 'react';
import { TriangleAlert } from 'lucide-react';
import { ALERT_DAYS, REMINDER_STATES, TIMELINE_DAYS, formatDueDate, dueText, sortByDue, isLive, timelinePoints } from '@/lib/reminders';

const TICKS = [[0, 'Hoy'], [5, '5'], [10, '10'], [20, '20'], [30, '30']];
const ROW_TOP = ['top-2.5', 'top-[28px]', 'top-[46px]'];

/**
 * Vencimientos próximos como puntos sobre los días hábiles que faltan, con la zona de alerta sombreada. El dibujo es
 * un `img` con su resumen; la lista oculta repite los más próximos para lectores de pantalla, que no ven los puntos.
 */
export default function DueTimeline({ reminders }) {
  const points = timelinePoints(reminders);
  const next = sortByDue(reminders.filter(isLive).filter((r) => r.status !== 'done')).slice(0, 5);
  const label = points.length
    ? `Línea de tiempo con ${points.length} vencimientos en los próximos ${TIMELINE_DAYS} días hábiles`
    : 'No hay vencimientos pendientes';
  return (
    <div className="flex flex-col gap-3">
      <div role="img" aria-label={label} className="relative mx-3 mt-1 h-[84px]">
        <div className="absolute -left-1.5 bottom-6 top-0 min-w-6 rounded-[10px] bg-rose-100"
          style={{ width: `${ALERT_DAYS / TIMELINE_DAYS * 100}%` }} />
        <div className="absolute inset-x-0 top-[38px] h-0.5 bg-slep-line" />
        {points.map((p) => (
          <span key={p.id} title={p.title}
            className={`absolute ${ROW_TOP[p.row]} size-4 -translate-x-1/2 rounded-full border-[3px] border-white`}
            style={{ left: `${p.left}%`, background: REMINDER_STATES[p.status].color, boxShadow: `0 0 0 1.5px ${REMINDER_STATES[p.status].color}` }} />
        ))}
        {TICKS.map(([day, text]) => (
          <span key={day} className="absolute bottom-0 -translate-x-1/2 whitespace-nowrap text-[13px] text-slep-muted"
            style={{ left: `${day / TIMELINE_DAYS * 100}%` }}>{text}</span>
        ))}
      </div>
      <p className="inline-flex max-w-full items-start gap-2 self-start rounded-[10px] bg-rose-100 px-3.5 py-1.5 text-[13px] text-rose-900">
        <TriangleAlert className="mt-px size-4 shrink-0" aria-hidden="true" />
        <span className="min-w-0 break-words">{ALERT_DAYS} días hábiles o menos, o vencido</span>
      </p>
      <ul className="sr-only" aria-label="Próximos vencimientos">
        {next.map((r) => <li key={r.id}>{r.indicator_name}: {dueText(r.days_left)}, {formatDueDate(r.due_on)}</li>)}
      </ul>
    </div>
  );
}
