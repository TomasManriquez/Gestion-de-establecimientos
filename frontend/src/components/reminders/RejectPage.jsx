import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { AlertCircle, Check, ChevronLeft, ChevronRight, Mail, Plus, SearchX, Send, XCircle } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Skeleton } from '@/components/ui/skeleton';
import { parseApiError, remindersApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { NOTE_MAX, REJECT_REASONS, addReason, deliveredLabel, isValidNote, noteLength, previewEmail, rejectableItems } from '@/lib/reminders';
import { CARD } from './SummaryCard';

const SECTION = 'flex flex-col gap-3 border-t border-slep-line/70 px-6 py-4';

/** Anillo de caracteres: se llena hacia el tope y se vuelve rojo al acercarse. */
function CharRing({ used }) {
  const pct = Math.min(used / NOTE_MAX, 1);
  return (
    <svg width="26" height="26" viewBox="0 0 26 26" role="img" aria-label={`${used} de ${NOTE_MAX} caracteres`}
      className="absolute bottom-3.5 right-3 -rotate-90">
      <circle cx="13" cy="13" r="10" fill="none" stroke="#d7e8f1" strokeWidth="3" />
      <circle cx="13" cy="13" r="10" fill="none" stroke={used >= NOTE_MAX - 20 ? '#be123c' : '#0872b8'} strokeWidth="3" strokeLinecap="round"
        strokeDasharray="62.8" strokeDashoffset={62.8 * (1 - pct)} className="transition-[stroke-dashoffset] duration-300 motion-reduce:transition-none" />
    </svg>
  );
}

function Preview({ email, to, cc }) {
  return (
    <aside aria-label="Vista previa del correo" className="min-w-0 flex-[1_1_340px]">
      <div className={cn(CARD, 'flex flex-col gap-2.5 p-4')}>
        <p className="break-words text-[13px] leading-relaxed text-slep-muted"><b className="text-slep-ink">Asunto </b>{email.subject}</p>
        {[['Para', to], ['CC', cc]].filter(([, list]) => list.length > 0).map(([label, list]) => (
          <div key={label} className="flex flex-wrap items-center gap-1.5">
            <b className="text-[13px] text-slep-ink">{label}</b>
            {list.map((a) => <span key={a} className="max-w-full break-all rounded-full bg-[#eef3f7] px-2.5 py-0.5 text-[12.5px] text-slep-navy">{a}</span>)}
          </div>
        ))}
        <hr className="my-0.5 border-slep-line" />
        {email.blocks.map((b, i) => (
          <div key={i}>
            {b.type === 'texto' && <p className="break-words text-[15px] leading-normal">{b.text}</p>}
            {b.type === 'medios' && (
              <ul className="flex list-disc flex-col gap-1 pl-5 text-[15px]">{b.items.map((t) => <li key={t} className="break-words">{t}</li>)}</ul>
            )}
            {b.type === 'nota' && (
              <div className="min-h-[2.5rem] whitespace-pre-line break-words rounded-[10px] bg-rose-100 px-3.5 py-2.5 text-sm leading-snug text-rose-900">{b.text}</div>
            )}
            {b.type === 'boton' && <span className="inline-block max-w-full break-words rounded-[10px] bg-slep-blue px-5 py-3 text-[15px] font-bold text-white">{b.text}</span>}
            {b.type === 'carpeta' && <span className="break-words text-sm text-slep-blue underline">{b.text}</span>}
          </div>
        ))}
      </div>
    </aside>
  );
}

/**
 * Rechazo de entregas (editor, ADR-022): elige los medios, la plantilla y el comentario, ve cómo queda el correo y
 * envía. El rechazo se guarda primero y el aviso va después a todos los destinatarios (R40): si el correo falla,
 * el rechazo se conserva y el servidor lo informa en `notice.failed`.
 */
export default function RejectPage() {
  const { id } = useParams();
  const [params] = useSearchParams();
  const preselected = params.get('medio');
  const [state, setState] = useState({ status: 'loading', reminder: null, templates: [], error: '' });
  const [selected, setSelected] = useState({});
  const [templateId, setTemplateId] = useState('');
  const [note, setNote] = useState('');
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState(null);

  const load = useCallback(async () => {
    try {
      const [reminder, templates] = await Promise.all([remindersApi.get(id), remindersApi.templates('rechazo')]);
      setState({ status: 'ready', reminder, templates, error: '' });
      setTemplateId((cur) => cur || (templates.find((t) => t.default) ?? templates[0])?.id || '');
    } catch (err) {
      setState((s) => ({ ...s, status: err?.response?.status === 404 ? 'missing' : 'error', error: parseApiError(err).message }));
    }
  }, [id]);
  useEffect(() => { setState({ status: 'loading', reminder: null, templates: [], error: '' }); load(); }, [load]);

  const reminder = state.reminder;
  const items = useMemo(() => (reminder ? rejectableItems(reminder) : []), [reminder]);
  useEffect(() => {
    if (preselected && items.some((i) => i.delivery_id === preselected)) setSelected((s) => (Object.keys(s).length ? s : { [preselected]: true }));
  }, [preselected, items]);

  const chosen = items.filter((i) => selected[i.delivery_id]);
  const template = state.templates.find((t) => t.id === templateId);
  const email = useMemo(() => (reminder && template ? previewEmail(template, reminder, chosen, note) : { subject: '', blocks: [], hasNote: true }),
    [reminder, template, chosen, note]);
  const valid = chosen.length > 0 && isValidNote(note) && Boolean(template);
  const back = '/recordatorios';

  const send = async (event) => {
    event.preventDefault();
    if (!valid || pending) return;
    setPending(true);
    try {
      const res = await remindersApi.reject(id, chosen.map((i) => i.delivery_id), note.trim(), templateId);
      setResult({ failedMail: (res.notice?.failed?.length ?? 0) > 0, recipients: reminder.to.length + reminder.cc.length });
      if (res.failed?.length) toast.warning(`${res.failed.length} ${res.failed.length === 1 ? 'medio no se pudo rechazar' : 'medios no se pudieron rechazar'}: ya cambiaron de estado.`);
      if (res.notice?.failed?.length) toast.error('El rechazo quedó guardado, pero el correo no salió. Se reintentará desde el seguimiento.');
      setSelected({});
    } catch (err) {
      toast.error(parseApiError(err).message);
    } finally {
      setPending(false);
    }
  };

  if (state.status === 'loading') {
    return <div className="flex flex-col gap-4" aria-busy="true" aria-live="polite"><span className="sr-only">Cargando recordatorio…</span><Skeleton className="h-24 w-full rounded-2xl" /><Skeleton className="h-96 w-full rounded-2xl" /></div>;
  }
  if (state.status === 'missing') {
    return (
      <Empty className="py-24">
        <EmptyHeader><EmptyMedia variant="icon"><SearchX /></EmptyMedia><EmptyTitle>No encontramos este recordatorio</EmptyTitle>
          <EmptyDescription>El enlace puede estar incompleto o el recordatorio ya no existe.</EmptyDescription></EmptyHeader>
        <EmptyContent><Button asChild variant="outline"><Link to={back}>Volver al seguimiento</Link></Button></EmptyContent>
      </Empty>
    );
  }
  if (state.status === 'error' && !reminder) {
    return (
      <Alert variant="destructive" role="alert" className="flex flex-wrap items-center justify-between gap-3">
        <AlertDescription>{state.error}</AlertDescription>
        <Button type="button" variant="outline" onClick={() => { setState({ status: 'loading', reminder: null, templates: [], error: '' }); load(); }}>Reintentar</Button>
      </Alert>
    );
  }

  const teams = reminder.teams.map((t) => t.name).join(', ');
  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1120px] flex-col gap-4">
      <div>
        <Link to={back} className="inline-flex min-h-11 items-center gap-1.5 text-sm font-bold text-slep-blue hover:underline"><ChevronLeft className="size-4" aria-hidden="true" />Volver al seguimiento</Link>
        <p className="mb-1 mt-0.5 flex flex-wrap items-center gap-x-1 text-[12.5px] text-slep-muted">
          {reminder.instrument}<ChevronRight className="size-3" aria-hidden="true" /><span className="sr-only">, equipo </span><span className="min-w-0 break-words">{teams}</span>
        </p>
        <h1 className="max-w-[820px] break-words text-[22px] font-bold leading-snug text-slep-ink">{reminder.indicator_name}</h1>
      </div>

      {items.length === 0 && !result && (
        <Alert role="status"><AlertCircle /><AlertDescription>No hay medios por revisar en este recordatorio: solo se puede rechazar lo que el equipo ya entregó.</AlertDescription></Alert>
      )}

      <div className="flex flex-wrap items-start gap-8">
        <form onSubmit={send} className={cn(CARD, 'min-w-0 flex-[999_1_560px]')} aria-label="Rechazar entrega">
          <section className="flex flex-col gap-1.5 px-6 py-5">
            <h2 className="mb-1 flex items-center gap-2.5 text-[17px] font-bold"><XCircle className="size-5 text-rose-700" aria-hidden="true" />Medios a rechazar</h2>
            {items.map((i) => (
              <label key={i.delivery_id} className="-mx-2.5 flex min-h-11 cursor-pointer items-center gap-3.5 rounded-[10px] px-2.5 py-2 transition-colors hover:bg-[#f3f8fc] has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-ring motion-reduce:transition-none">
                <input type="checkbox" checked={Boolean(selected[i.delivery_id])} disabled={pending}
                  onChange={() => setSelected((s) => ({ ...s, [i.delivery_id]: !s[i.delivery_id] }))} className="size-5 shrink-0 accent-[#be123c]" />
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className="break-words text-[15px] leading-snug">{i.text}</span>
                  {deliveredLabel(i) && <span className="break-all text-[12.5px] text-slep-muted">{deliveredLabel(i)}</span>}
                </span>
              </label>
            ))}
          </section>

          <section className={cn(SECTION, 'flex-row flex-wrap items-center gap-2')} aria-label="Plantilla del correo">
            <Mail className="size-5 text-slep-blue" aria-hidden="true" />
            {state.templates.map((t) => (
              <button key={t.id} type="button" aria-pressed={t.id === templateId} onClick={() => setTemplateId(t.id)}
                className={cn('min-h-11 rounded-[10px] border px-4 text-sm font-bold transition-colors motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
                  t.id === templateId ? 'border-slep-blue bg-slep-blue text-white' : 'border-slep-line bg-white text-slep-ink hover:bg-[#eaf3fa]')}>{t.name}</button>
            ))}
            {template && !email.hasNote && (
              <p role="alert" className="flex w-full items-start gap-2 rounded-[10px] bg-amber-100 px-3 py-2 text-[13px] text-amber-900">
                <AlertCircle className="mt-px size-4 shrink-0" aria-hidden="true" />Esta plantilla no tiene bloque de comentario: el correo no incluirá lo que escribas.
              </p>
            )}
          </section>

          <section className={SECTION}>
            <div className="flex flex-wrap gap-2">
              {REJECT_REASONS.map((r) => (
                <button key={r} type="button" onClick={() => setNote((n) => addReason(n, r))}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slep-line bg-white pl-2 pr-3 text-[13px] font-bold text-slep-navy transition-colors hover:bg-[#eaf3fa] motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <Plus className="size-3.5 text-slep-blue" aria-hidden="true" />{r}
                </button>
              ))}
            </div>
            <div className="relative">
              <textarea aria-label="Comentario para el correo" placeholder="Comentario" maxLength={NOTE_MAX} rows={5} value={note} disabled={pending}
                onChange={(e) => setNote(e.target.value)}
                className="min-h-[120px] w-full resize-y rounded-[10px] border border-slep-line bg-white py-3 pl-3.5 pr-11 text-[15px] leading-normal text-slep-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
              <CharRing used={noteLength(note)} />
            </div>
          </section>

          <div className="flex flex-wrap items-center justify-end gap-3 rounded-b-2xl border-t border-slep-line/70 bg-[#f8fbfe] px-6 py-3.5">
            <span role="status" aria-live="polite" className="contents">
              {result && (
                <span className={cn('inline-flex min-h-12 animate-in fade-in zoom-in-95 items-center gap-2.5 rounded-[10px] px-4 text-[15px] font-bold duration-500 motion-reduce:animate-none',
                  result.failedMail ? 'bg-amber-100 text-amber-900' : 'bg-[#dff3ea] text-[#075a40]')}>
                  <Check className="size-5" aria-hidden="true" />
                  {result.failedMail ? 'Rechazo guardado; el correo quedó pendiente' : `Correo enviado a ${result.recipients} ${result.recipients === 1 ? 'destinatario' : 'destinatarios'}`}
                </span>
              )}
            </span>
            <Button asChild variant="ghost" className="min-h-12 px-4 text-[15px] font-bold text-slep-ink"><Link to={back}>{result ? 'Volver' : 'Cancelar'}</Link></Button>
            {!result && (
              <Button type="submit" disabled={!valid || pending}
                className="min-h-12 gap-2.5 rounded-[10px] bg-rose-700 px-5 text-[15px] font-bold text-white hover:bg-rose-800 disabled:bg-[#dfe8ef] disabled:text-[#6b7f90]">
                <Send aria-hidden="true" />Rechazar y avisar
              </Button>
            )}
          </div>
        </form>

        <Preview email={email} to={reminder.to} cc={reminder.cc} />
      </div>
    </div>
  );
}
