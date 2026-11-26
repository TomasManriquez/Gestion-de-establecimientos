import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertCircle, Calendar, Check, CheckCircle2, ChevronRight, Clock, FolderOpen, ExternalLink, SearchX } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Skeleton } from '@/components/ui/skeleton';
import { parseApiError, remindersApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { ITEM_STATES, MARK_ERRORS, countItems, deliveryItems, dueText, formatDueDate, isMarkable, liveItems } from '@/lib/reminders';
import { ProportionBar, countsLabel } from './Bars';
import { CARD } from './SummaryCard';

const safeUrl = (url) => (/^https:\/\/drive\.google\.com\//.test(url ?? '') ? url : null);

function Row({ item, checked, onToggle, disabled }) {
  const state = ITEM_STATES[item.status] ?? ITEM_STATES.pending;
  if (!isMarkable(item)) {
    const Icon = item.status === 'approved' ? CheckCircle2 : Clock;
    return (
      <li className="mx-3 flex min-h-11 flex-wrap items-center gap-x-3.5 gap-y-1 p-3">
        <Icon className={cn('size-[22px] shrink-0', state.text)} aria-hidden="true" />
        <span className="min-w-0 flex-[1_1_14rem] break-words text-base leading-snug text-slate-600">{item.text}</span>
        <span className={cn('inline-flex items-center gap-2 text-[13px]', state.text)}>
          <span className={cn('size-[9px] rounded-full', state.dot)} aria-hidden="true" />{state.label}
        </span>
      </li>
    );
  }
  return (
    <li>
      <label className="mx-3 flex cursor-pointer items-start gap-3.5 rounded-xl p-3 transition-colors hover:bg-[#f3f8fc] has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring motion-reduce:transition-none">
        <input type="checkbox" checked={checked} disabled={disabled} onChange={() => onToggle(item.delivery_id)}
          className="size-6 shrink-0 accent-[#0872b8] focus-visible:outline-none" />
        <span className="flex min-w-0 flex-1 flex-col gap-2">
          <span className="break-words text-base leading-snug">{item.text}</span>
          {item.status === 'rejected' && (
            <span className="flex gap-2.5 rounded-[10px] bg-rose-100 px-3.5 py-2.5 text-rose-900">
              <AlertCircle className="mt-px size-[18px] shrink-0" aria-hidden="true" />
              <span className="min-w-0 break-words text-sm leading-snug">
                <span className="sr-only">Rechazado. </span>{item.observation || 'Fue rechazado en la revisión.'}
              </span>
            </span>
          )}
        </span>
      </label>
    </li>
  );
}

/**
 * Pantalla del enlace del correo (ADR-022): el destinatario ve su recordatorio y marca lo que entregó. No pide rol
 * en la plataforma: el servidor decide por el correo (R03/R04) y un recordatorio ajeno responde 404.
 */
export default function DeliveryPage() {
  const { id } = useParams();
  const [state, setState] = useState({ status: 'loading', reminder: null, error: '' });
  const [selected, setSelected] = useState({});
  const [pending, setPending] = useState(false);
  const [justSent, setJustSent] = useState(false);
  const [by, setBy] = useState('');

  const load = useCallback(async () => {
    try {
      setState({ status: 'ready', reminder: await remindersApi.get(id), error: '' });
    } catch (err) {
      const e = parseApiError(err);
      setState((s) => ({ ...s, status: err?.response?.status === 404 ? 'missing' : 'error', error: e.message }));
    }
  }, [id]);
  useEffect(() => { setState({ status: 'loading', reminder: null, error: '' }); setSelected({}); setJustSent(false); load(); }, [load]);

  const reminder = state.reminder;
  const items = useMemo(() => (reminder ? deliveryItems(reminder) : []), [reminder]);
  const chosen = items.filter((i) => selected[i.delivery_id]);
  const open = items.some(isMarkable);
  const cancelled = Boolean(reminder?.cancelled);
  const recipients = reminder ? [...reminder.to, ...reminder.cc] : [];

  const toggle = (deliveryId) => setSelected((s) => ({ ...s, [deliveryId]: !s[deliveryId] }));

  const send = async () => {
    setPending(true);
    try {
      const result = await remindersApi.mark(id, chosen.map((i) => i.delivery_id), by);
      setSelected({});
      setJustSent(result.done.length > 0);
      if (result.failed.length) {
        toast.warning(`${result.failed.length} ${result.failed.length === 1 ? 'medio no se pudo marcar' : 'medios no se pudieron marcar'}. ${MARK_ERRORS[result.failed[0].code] ?? ''}`.trim());
      }
    } catch (err) {
      const code = err?.response?.data?.detail?.code;
      toast.error(MARK_ERRORS[code] ?? parseApiError(err).message);
    } finally {
      setPending(false);
      load();
    }
  };

  if (state.status === 'loading') {
    return (
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-6" aria-busy="true" aria-live="polite">
        <span className="sr-only">Cargando recordatorio…</span>
        <Skeleton className="h-52 w-full rounded-2xl" /><Skeleton className="h-72 w-full rounded-2xl" />
      </div>
    );
  }
  if (state.status === 'missing') {
    return (
      <Empty className="py-24">
        <EmptyHeader>
          <EmptyMedia variant="icon"><SearchX /></EmptyMedia>
          <EmptyTitle>No encontramos este recordatorio</EmptyTitle>
          <EmptyDescription>El enlace puede estar incompleto o tu correo no figura entre sus destinatarios.</EmptyDescription>
        </EmptyHeader>
        <EmptyContent><Button asChild variant="outline"><Link to="/">Ir al inicio</Link></Button></EmptyContent>
      </Empty>
    );
  }
  if (state.status === 'error' && !reminder) {
    return (
      <Alert variant="destructive" role="alert" className="mx-auto flex max-w-3xl flex-wrap items-center justify-between gap-3">
        <AlertDescription>{state.error}</AlertDescription>
        <Button type="button" variant="outline" onClick={() => { setState({ status: 'loading', reminder: null, error: '' }); load(); }}>Reintentar</Button>
      </Alert>
    );
  }

  const counts = countItems([reminder]);
  const live = liveItems(reminder);
  const delivered = counts.approved + counts.under_review;
  const alertDue = reminder.status === 'alert';
  const drive = safeUrl(reminder.drive_url);
  const teams = reminder.teams.map((t) => t.name).join(', ');
  const DueIcon = alertDue ? Clock : Calendar;

  return (
    <div className="mx-auto flex w-full min-w-0 max-w-3xl flex-col gap-6">
      {state.status === 'error' && <Alert variant="destructive" role="alert"><AlertDescription>{state.error}</AlertDescription></Alert>}

      <section aria-labelledby="delivery-title" className={cn(CARD, 'flex flex-col gap-4 p-6')}>
        <div className="min-w-0">
          <p className="mb-1 flex flex-wrap items-center gap-x-1 text-[12.5px] text-slep-muted">
            {reminder.instrument}<ChevronRight className="size-3" aria-hidden="true" /><span className="sr-only">, equipo </span>
            <span className="min-w-0 break-words">{teams}</span>
          </p>
          <h1 id="delivery-title" className="break-words text-[22px] font-bold leading-snug text-slep-ink">{reminder.indicator_name}</h1>
        </div>
        {!cancelled && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className={cn('inline-flex items-center gap-2.5 rounded-xl px-3.5 py-2', alertDue ? 'bg-rose-100 text-rose-900' : 'bg-[#eaf3fa] text-slep-navy')}>
              <DueIcon className="size-5 shrink-0" aria-hidden="true" />
              <span className="flex flex-col leading-snug">
                <b className="text-sm">{dueText(reminder.days_left)}</b>
                <span className="text-[13px] opacity-85">{formatDueDate(reminder.due_on)}</span>
              </span>
            </span>
            {drive && (
              <Button asChild variant="outline" className="min-h-11 rounded-[10px] font-bold text-slep-blue">
                <a href={drive} target="_blank" rel="noopener noreferrer">
                  <FolderOpen aria-hidden="true" />Carpeta de Drive<ExternalLink className="size-3.5" aria-hidden="true" /><span className="sr-only"> (se abre en otra pestaña)</span>
                </a>
              </Button>
            )}
          </div>
        )}
        <ProportionBar counts={counts} className="h-2" label={`${delivered} de ${live.length} medios entregados: ${countsLabel(counts)}`} />
        {reminder.note && <p className="break-words rounded-[10px] bg-[#eef5fb] px-3.5 py-2.5 text-sm text-slep-navy">{reminder.note}</p>}
      </section>

      {cancelled && (
        <Alert role="status"><AlertCircle /><AlertDescription>Este recordatorio fue cancelado: ya no necesitas entregar nada.</AlertDescription></Alert>
      )}

      <section aria-label="Medios de verificación" className={cn(CARD, 'py-2')}>
        <ul className="divide-y divide-slep-line/60 [&>li]:py-1.5">
          {items.map((item) => (
            <Row key={item.mdv_id} item={item} checked={Boolean(selected[item.delivery_id])} onToggle={toggle} disabled={pending || cancelled} />
          ))}
        </ul>
        <div className="flex flex-wrap items-center justify-end gap-3 px-6 pb-3 pt-4">
          <span role="status" aria-live="polite" className="contents">
            {justSent && (
              <span className="inline-flex min-h-12 animate-in fade-in zoom-in-95 items-center gap-2.5 rounded-[10px] bg-[#dff3ea] px-4.5 text-[15px] font-bold text-[#075a40] duration-500 motion-reduce:animate-none">
                <Check className="size-5" aria-hidden="true" />Entrega registrada
              </span>
            )}
          </span>
          {open && !cancelled && recipients.length > 1 && (
            <label className="flex min-h-12 items-center gap-2 text-sm text-slep-muted">
              Entregado por
              <select value={by} onChange={(e) => setBy(e.target.value)} disabled={pending}
                className="min-h-11 max-w-[16rem] rounded-[10px] border border-slep-line bg-white px-3 text-sm text-slep-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <option value="">Yo</option>
                {recipients.map((e) => <option key={e} value={e}>{e}</option>)}
              </select>
            </label>
          )}
          {open && !cancelled && (
            <Button type="button" onClick={send} disabled={chosen.length === 0 || pending}
              className="min-h-12 gap-3 rounded-[10px] bg-slep-blue pl-5 pr-2.5 text-[15px] font-bold text-white hover:bg-slep-blue/90 disabled:bg-[#dfe8ef] disabled:text-[#6b7f90]">
              Marcar entregado
              <span className="min-w-7 rounded-md bg-white/20 px-2 py-0.5 text-center text-[13px]" aria-label={`${chosen.length} seleccionados`}>{chosen.length}</span>
            </Button>
          )}
        </div>
      </section>
    </div>
  );
}
