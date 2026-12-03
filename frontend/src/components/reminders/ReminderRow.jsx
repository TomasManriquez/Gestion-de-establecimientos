import React from 'react';
import { Link } from 'react-router-dom';
import { Calendar, Check, ChevronDown, Clock, ExternalLink, FileText, ListChecks, RotateCcw, Send, XCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { ITEM_STATES, REMINDER_STATES, countItems, deliveredLabel, dueText, formatDueDate, liveItems } from '@/lib/reminders';
import { ItemSegments, countsLabel } from './Bars';
import NoticeLog from './NoticeLog';

const SHORT_MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
const shortDate = (iso) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  return m ? `${Number(m[3])} ${SHORT_MONTHS[Number(m[2]) - 1]}` : null;
};

function Item({ item, reminderId, first, canReview, busy, onApprove, onReopen }) {
  const state = ITEM_STATES[item.status] ?? ITEM_STATES.pending;
  const Icon = first ? ListChecks : FileText;
  return (
    <li className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 py-1">
      <span className="flex min-w-0 flex-[1_1_16rem] items-center gap-3.5 text-sm">
        <Icon className="size-[18px] shrink-0 text-slep-blue" aria-hidden="true" />
        <span className="min-w-0">
          <span className="break-words">{item.text}</span>
          {deliveredLabel(item) && <span className="block break-all text-xs text-slep-muted">{deliveredLabel(item)}</span>}
        </span>
      </span>
      {canReview && item.status === 'under_review' && (
        <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => onApprove(item)}
          aria-label={`Aprobar ${item.text}`} className="min-h-11 text-success hover:text-success">
          <Check aria-hidden="true" />Aprobar
        </Button>
      )}
      {canReview && item.status === 'under_review' && (
        <Button asChild variant="ghost" size="sm" className="min-h-11 text-rose-700 hover:text-rose-800">
          <Link to={`/recordatorios/${reminderId}/rechazar?medio=${encodeURIComponent(item.delivery_id)}`} aria-label={`Rechazar ${item.text}`}>
            <XCircle aria-hidden="true" />Rechazar
          </Link>
        </Button>
      )}
      {canReview && item.status === 'approved' && (
        <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => onReopen(item)}
          aria-label={`Reabrir ${item.text}`} className="min-h-11 text-slep-blue hover:text-slep-blue">
          <RotateCcw aria-hidden="true" />Reabrir
        </Button>
      )}
      <span className={cn('inline-flex w-28 shrink-0 items-center gap-2 text-[13px]', state.text)}>
        <span className={cn('size-[9px] rounded-full', state.dot)} aria-hidden="true" />{state.label}
      </span>
      {item.status === 'rejected' && item.observation && (
        <p className="w-full break-words rounded-lg bg-rose-100 px-3 py-1.5 text-[13px] text-rose-900">{item.observation}</p>
      )}
    </li>
  );
}

/**
 * Un recordatorio: toda la fila es un botón que abre o cierra el detalle de sus medios (aria-expanded). Los textos
 * siempre caben en su contenedor: se parten con `break-words` y las columnas se envuelven en pantallas angostas.
 */
export default function ReminderRow({ reminder, open, onToggle, canManage, canAudit = false, busy, onApprove, onReopen, onSendNow, onCancel }) {
  const state = REMINDER_STATES[reminder.status] ?? REMINDER_STATES.pending;
  const counts = countItems([reminder]);
  const items = liveItems(reminder);
  const delivered = counts.approved + counts.under_review;
  const alert = reminder.status === 'alert';
  const cancelled = reminder.status === 'cancelled';
  const ids = { button: `reminder-${reminder.id}-button`, panel: `reminder-${reminder.id}-panel` };
  const last = shortDate(reminder.last_notice_on);
  const recipients = reminder.to.length + reminder.cc.length;
  const teams = reminder.teams.map((t) => t.name).join(', ');
  const DueIcon = alert ? Clock : Calendar;

  return (
    <article className="border-b border-slep-line/60 py-1.5 last:border-b-0">
      <button type="button" id={ids.button} aria-expanded={open} aria-controls={ids.panel} onClick={() => onToggle(reminder.id)}
        className="mx-3 flex w-[calc(100%-1.5rem)] flex-wrap items-center gap-x-6 gap-y-3 rounded-xl p-3 text-left transition-colors hover:bg-[#f3f8fc] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none">
        <span className={cn('inline-flex w-[104px] shrink-0 items-center gap-2 text-sm font-bold', state.text)}>
          <span className={cn('size-2.5 rounded-full', state.dot)} aria-hidden="true" />{state.label}
        </span>
        <span className="block min-w-0 flex-[3_1_18rem]">
          <span className="mb-0.5 flex flex-wrap items-center gap-x-1 text-[12.5px] text-slep-muted">
            {reminder.instrument}<span aria-hidden="true">›</span><span className="sr-only">, equipo </span><span className="min-w-0 break-words">{teams}</span>
          </span>
          <span className="block break-words text-[15px] font-bold leading-snug text-slep-ink">{reminder.indicator_name}</span>
        </span>
        <span className="flex w-[190px] max-w-full shrink-0 flex-col gap-1.5">
          <ItemSegments reminder={reminder} label={`${delivered} de ${items.length} medios entregados: ${countsLabel(counts)}`} />
          <span className="text-[13px] text-slep-muted">{delivered} de {items.length} entregados</span>
        </span>
        {!cancelled && (
          <span className={cn('flex w-[200px] max-w-full shrink-0 items-center gap-2.5 rounded-xl px-3.5 py-2',
            alert ? 'bg-rose-100 text-rose-900' : 'bg-[#eaf3fa] text-slep-navy')}>
            <DueIcon className="size-5 shrink-0" aria-hidden="true" />
            <span className="flex min-w-0 flex-col leading-snug">
              <b className="text-sm">{dueText(reminder.days_left)}</b>
              <span className="text-[13px] opacity-85">{formatDueDate(reminder.due_on)}</span>
            </span>
          </span>
        )}
        <ChevronDown aria-hidden="true"
          className={cn('ml-auto size-5 shrink-0 text-slep-muted transition-transform duration-500 ease-out motion-reduce:transition-none', open && 'rotate-180')} />
      </button>

      <div id={ids.panel} role="region" aria-labelledby={ids.button} aria-hidden={!open} {...(open ? {} : { inert: '' })}
        className={cn('grid transition-[grid-template-rows,opacity] duration-500 ease-out motion-reduce:transition-none',
          open ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0')}>
        <div className="min-h-0 overflow-hidden">
          <div className="mx-6 mb-2 mt-1.5 rounded-xl bg-[#eef5fb] px-5 py-1.5">
            <ul>
              {items.map((item, i) => (
                <Item key={item.mdv_id} item={item} reminderId={reminder.id} first={i === 0} canReview={canManage && !cancelled} busy={busy}
                  onApprove={(it) => onApprove(reminder, it)} onReopen={(it) => onReopen(reminder, it)} />
              ))}
            </ul>
          </div>
          {canAudit && open && <NoticeLog reminderId={reminder.id} refreshKey={`${reminder.last_notice_on}|${busy}`} />}
          <div className="mx-6 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 pb-2">
            <p className="min-w-0 break-words text-[13px] text-slep-muted">
              {recipients} {recipients === 1 ? 'destinatario' : 'destinatarios'} · {last ? `último correo ${last}` : 'sin correos enviados'}
            </p>
            <div className="flex flex-wrap items-center">
              <Button asChild variant="ghost" size="sm" className="min-h-11 text-slep-blue hover:text-slep-blue">
                <a href={reminder.drive_url} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden="true" />Carpeta de Drive<span className="sr-only"> (se abre en otra pestaña)</span>
                </a>
              </Button>
              {canManage && !cancelled && (
                <>
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => onSendNow(reminder)}
                    className="min-h-11 text-slep-blue hover:text-slep-blue"><Send aria-hidden="true" />Enviar ahora</Button>
                  <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={() => onCancel(reminder)}
                    className="min-h-11 text-rose-800 hover:text-rose-800"><XCircle aria-hidden="true" />Cancelar recordatorio</Button>
                </>
              )}
            </div>
          </div>
        </div>
      </div>
    </article>
  );
}
