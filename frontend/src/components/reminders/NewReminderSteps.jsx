import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, Check, FolderOpen, Plus, Search, Settings2, X } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '@/components/ui/button';
import { parseApiError, remindersApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { NOTE_MAX } from '@/lib/reminders';
import {
  MAX_RECIPIENTS, addMany, addRecipient, flipKind, isDriveUrl, isValidEmail, removeRecipient, timelineOf, validateDates,
} from '@/lib/reminderForm';
import CharRing from './CharRing';

const CHOICE = 'inline-flex min-h-11 items-center gap-3 rounded-[10px] border px-4 text-sm font-bold transition-colors motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';
const FIELD = 'min-h-[46px] w-full rounded-[10px] border bg-white px-3.5 text-[15px] text-slep-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring';
const TAG = 'inline-flex items-center rounded-md bg-amber-100 px-2 py-px text-xs font-bold text-amber-900';

// ------------------------------------------------------------------------------------------------ 1. Equipo
export function TeamStep({ teams, selected, onToggle }) {
  return (
    <div className="flex flex-wrap gap-2">
      {teams.map((t) => {
        const on = selected.includes(t.slug);
        return (
          <button key={t.slug} type="button" aria-pressed={on} onClick={() => onToggle(t.slug)}
            className={cn(CHOICE, 'pl-4 pr-2', on ? 'border-slep-blue bg-slep-blue text-white' : 'border-slep-line bg-white text-slep-ink hover:bg-[#eaf3fa]')}>
            <span className="break-words text-left">{t.name}</span>
            <span aria-label={`${t.indicators} indicadores`} className={cn('min-w-7 rounded-md px-2 py-0.5 text-center text-xs', on ? 'bg-white/25' : 'bg-[#eaf3fa] text-slep-navy')}>{t.indicators}</span>
          </button>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ 2. Indicador
export function IndicatorStep({ indicators, loading, instrument, onInstrument, indicatorId, mdvIds, onPick, onToggleMdv }) {
  const insts = useMemo(() => [...new Set(indicators.map((i) => i.instrument).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'es')), [indicators]);
  const shown = indicators.filter((i) => instrument === 'all' || i.instrument === instrument);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-x-3.5 gap-y-1">
        {['all', ...insts].map((k) => (
          <button key={k} type="button" aria-pressed={instrument === k} onClick={() => onInstrument(k)}
            className={cn('min-h-11 border-b-[3px] bg-transparent px-0.5 text-sm font-bold transition-colors motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              instrument === k ? 'border-slep-blue text-slep-blue' : 'border-transparent text-slep-muted hover:text-slep-ink')}>{k === 'all' ? 'Todos' : k}</button>
        ))}
        <span className="text-[13px] text-slep-muted" role="status">{loading ? 'Cargando…' : `${shown.length} ${shown.length === 1 ? 'indicador' : 'indicadores'}`}</span>
      </div>
      <div role="radiogroup" aria-label="Indicador" className="flex flex-col gap-0.5">
        {shown.map((n) => {
          const free = n.mdvs.filter((m) => !m.held);
          const full = free.length === 0;
          const on = n.id === indicatorId;
          return (
            <div key={n.id} className="rounded-xl px-2.5 transition-colors hover:bg-[#f3f8fc] motion-reduce:transition-none">
              <label className={cn('flex min-h-11 cursor-pointer items-start gap-3 py-2', full && 'cursor-not-allowed opacity-60')}>
                <input type="radio" name="indicator" checked={on} disabled={full} onChange={() => onPick(n)} className="mt-0.5 size-5 shrink-0 accent-[#0872b8]" />
                <span className="flex min-w-0 flex-col gap-0.5">
                  <span className={cn('break-words text-[15px] leading-snug', on && 'font-bold')}>{n.name}</span>
                  <span className="flex flex-wrap items-center gap-2 text-xs text-slep-muted">{n.instrument}{full && <span className={TAG}>Todos sus medios están en un recordatorio</span>}</span>
                </span>
              </label>
              <div className={cn('grid transition-[grid-template-rows,opacity] duration-500 ease-out motion-reduce:transition-none', on ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0')}>
                <div className="min-h-0 overflow-hidden" {...(on ? {} : { inert: '' })}>
                  <div className="mb-2 ml-8 flex flex-col">
                    <p className="mb-0.5 flex items-center gap-2 text-[13px] font-bold text-slep-muted">Medios de verificación
                      <span className={cn('min-w-9 rounded-md px-2 py-px text-center text-xs', mdvIds.length ? 'bg-[#e4f0f9] text-slep-navy' : 'bg-rose-100 text-rose-900')}>{mdvIds.length}/{free.length}</span>
                    </p>
                    {n.mdvs.map((m) => (
                      <label key={m.id} className={cn('flex min-h-11 flex-wrap items-center gap-x-2.5 gap-y-1 py-1 text-sm', m.held ? 'cursor-not-allowed opacity-60' : 'cursor-pointer')}>
                        <input type="checkbox" checked={mdvIds.includes(m.id)} disabled={m.held} onChange={() => onToggleMdv(m.id)} className="size-[18px] shrink-0 accent-[#0872b8]" />
                        <span className="min-w-0 break-words">{m.text}</span>{m.held && <span className={TAG}>En recordatorio</span>}
                      </label>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
        {!loading && shown.length === 0 && <p className="py-3 text-sm text-slep-muted">No hay indicadores con medios libres para este equipo.</p>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ 3. Destinatarios
export function RecipientsStep({ recipients, onChange, groups, external, onGroupSaved }) {
  const [q, setQ] = useState('');
  const [found, setFound] = useState([]);
  const [groupName, setGroupName] = useState('');
  const [msg, setMsg] = useState('');
  const aborter = useRef(null);

  useEffect(() => {
    const text = q.trim();
    if (text.length < 2) { setFound([]); return undefined; }
    const timer = setTimeout(async () => {
      aborter.current?.abort();
      aborter.current = new AbortController();
      try { setFound(await remindersApi.directory(text, aborter.current.signal)); } catch { /* una búsqueda cancelada o caída no frena el formulario */ }
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);

  const add = (person) => {
    const r = addRecipient(recipients, person);
    if (r.reason === 'duplicate') { setMsg('Ese correo ya está en la lista.'); setQ(''); setFound([]); }
    else if (r.reason === 'full') setMsg(`Máximo ${MAX_RECIPIENTS} destinatarios.`);
    else if (r.reason === 'invalid') setMsg('Escribe un correo válido.');
    else { setMsg(''); onChange(r.list); setQ(''); setFound([]); }
  };
  const addGroup = (g) => { const r = addMany(recipients, g.emails); onChange(r.list); setMsg(`${r.added} de ${g.emails.length} agregados.`); };
  const saveGroup = async () => {
    const name = groupName.trim();
    if (!name) return;
    try { const g = await remindersApi.createGroup(name, recipients.map((r) => r.email)); setGroupName(''); onGroupSaved(g); toast.success('Grupo guardado'); } catch (err) { toast.error(parseApiError(err).message); }
  };

  return (
    <div className="flex flex-col gap-3">
      {groups.length > 0 && (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Grupos guardados">
          {groups.map((g) => (
            <button key={g.id} type="button" onClick={() => addGroup(g)}
              className="inline-flex min-h-11 items-center gap-2 rounded-[10px] border border-slep-line bg-white pl-2.5 pr-3.5 text-sm font-bold text-slep-navy transition-colors hover:bg-[#eaf3fa] motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <Plus className="size-4 text-slep-blue" aria-hidden="true" />{g.name}<span className="font-normal text-slep-muted">{g.emails.length}</span>
            </button>
          ))}
        </div>
      )}
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 size-[18px] -translate-y-1/2 text-slep-muted" aria-hidden="true" />
        <input type="text" aria-label="Agregar destinatario" placeholder="Nombre o correo" value={q} onChange={(e) => { setQ(e.target.value); setMsg(''); }}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); if (isValidEmail(q)) add({ email: q }); else if (found[0]) add(found[0]); } }}
          className={cn(FIELD, 'border-slep-line pl-10')} />
        {found.length > 0 && (
          <ul aria-label="Sugerencias" className="mt-1.5 rounded-xl border border-slep-line bg-white p-1 shadow-[0_10px_24px_rgba(23,50,77,.08)]">
            {found.map((p) => (
              <li key={p.email}>
                <button type="button" onClick={() => add(p)} className="flex min-h-11 w-full items-center justify-between gap-3 rounded-lg px-2.5 py-1.5 text-left transition-colors hover:bg-[#f3f8fc] motion-reduce:transition-none focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                  <span className="flex min-w-0 flex-col"><span className="break-words text-[15px] font-bold text-slep-ink">{p.name || p.email}</span><span className="break-all text-[13px] text-slep-muted">{p.email}</span></span>
                  <Plus className="size-4 shrink-0 text-slep-blue" aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p role="status" aria-live="polite" className={cn('min-h-5 text-[13px] text-slep-muted', !msg && 'sr-only')}>{msg}</p>
      <ul className="flex min-h-9 flex-wrap gap-2" aria-label="Destinatarios">
        {recipients.map((p) => (
          <li key={p.email} className={cn('inline-flex min-h-9 max-w-full items-center gap-1 rounded-[10px] border px-1 text-sm', p.kind === 'to' ? 'border-slep-line bg-white' : 'border-dashed border-[#9fc3dd] bg-[#f3f8fc]')}>
            <button type="button" onClick={() => onChange(flipKind(recipients, p.email))} aria-label={`Cambiar entre Para y CC: ${p.email}. Ahora en ${p.kind === 'to' ? 'Para' : 'CC'}`}
              className={cn('min-h-7 rounded-md px-2 text-xs font-bold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', p.kind === 'to' ? 'bg-slep-blue text-white' : 'bg-[#dbe8f2] text-slep-navy')}>{p.kind === 'to' ? 'Para' : 'CC'}</button>
            <span className="min-w-0 break-all px-1">{p.email}</span>
            <button type="button" onClick={() => onChange(removeRecipient(recipients, p.email))} aria-label={`Quitar ${p.email}`}
              className="grid size-7 place-items-center rounded-md text-slep-muted hover:bg-[#eaf3fa] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><X className="size-4" aria-hidden="true" /></button>
          </li>
        ))}
      </ul>
      {external.length > 0 && (
        <p role="status" className="flex items-start gap-2 text-sm text-amber-900"><AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span className="min-w-0 break-all">{external.join(', ')} {external.length === 1 ? 'recibirá' : 'recibirán'} el correo, pero no {external.length === 1 ? 'podrá' : 'podrán'} marcar entregas.</span></p>
      )}
      {recipients.length >= 2 && (
        <input type="text" aria-label="Guardar selección como grupo" placeholder="Guardar como grupo" value={groupName} maxLength={60} onChange={(e) => setGroupName(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); saveGroup(); } }}
          className="min-h-11 max-w-[260px] rounded-[10px] border border-dashed border-[#9fc3dd] bg-transparent px-3 text-sm text-slep-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ 4. Fechas y carpeta
const DATE_LABELS = [['first', 'Primer aviso'], ['second', 'Segundo aviso'], ['due', 'Vencimiento']];
export function DatesStep({ form, onField, today, holidays, minFirst }) {
  const errors = validateDates(form, today, holidays);
  const line = timelineOf(form);
  const driveBad = form.drive.trim() !== '' && !isDriveUrl(form.drive);
  return (
    <div className="flex flex-col gap-5">
      <div className="grid grid-cols-[repeat(auto-fit,minmax(170px,1fr))] gap-x-5 gap-y-4">
        {DATE_LABELS.map(([key, label]) => (
          <div key={key} className="flex flex-col gap-1.5">
            <label htmlFor={`date-${key}`} className="text-[13px] font-bold text-slep-muted">{label}</label>
            <input id={`date-${key}`} type="date" value={form[key]} min={key === 'first' ? minFirst : undefined} onChange={(e) => onField(key, e.target.value)}
              aria-invalid={Boolean(errors[key])} aria-describedby={errors[key] ? `date-${key}-error` : undefined}
              className={cn(FIELD, errors[key] ? 'border-rose-600' : 'border-slep-line')} />
            {errors[key] && <p id={`date-${key}-error`} role="alert" className="break-words text-[13px] text-rose-800">{errors[key]}</p>}
          </div>
        ))}
      </div>
      {line && (
        <div role="img" aria-label={line.map((p) => p.label).join(', ')} className="relative mx-9 mb-1 h-14">
          <div className="absolute inset-x-0 top-[11px] h-0.5 bg-slep-line" />
          {line.map((p) => (
            <React.Fragment key={p.key}>
              <span className="absolute top-[5px] size-3.5 -translate-x-1/2 rounded-full border-2 border-white bg-slep-blue shadow-[0_0_0_1px_#0872b8] transition-[left] duration-500 motion-reduce:transition-none" style={{ left: `${p.left}%` }} />
              <span className="absolute top-7 -translate-x-1/2 whitespace-nowrap text-xs text-slep-muted transition-[left] duration-500 motion-reduce:transition-none" style={{ left: `${p.left}%` }}>{p.label}</span>
            </React.Fragment>
          ))}
        </div>
      )}
      <div className="flex flex-col gap-1.5">
        <label htmlFor="drive-url" className="text-[13px] font-bold text-slep-muted">Carpeta de Drive</label>
        <span className="relative block">
          <FolderOpen className="pointer-events-none absolute left-3 top-1/2 size-[18px] -translate-y-1/2 text-slep-muted" aria-hidden="true" />
          <input id="drive-url" type="url" placeholder="https://drive.google.com/drive/folders/…" value={form.drive} onChange={(e) => onField('drive', e.target.value)}
            aria-invalid={driveBad} aria-describedby={driveBad ? 'drive-error' : undefined} className={cn(FIELD, 'pl-10 pr-10', driveBad ? 'border-rose-600' : 'border-slep-line')} />
          {isDriveUrl(form.drive) && <Check className="absolute right-3 top-1/2 size-[18px] -translate-y-1/2 text-success" aria-label="Enlace válido" />}
        </span>
        {driveBad && <p id="drive-error" role="alert" className="text-[13px] text-rose-800">Debe ser un enlace de drive.google.com.</p>}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ 5. Correo
export function MailStep({ templates, templateId, onTemplate, hasNote, note, onNote, error, canManageTemplates, busy, onCreate, canSubmit }) {
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Plantilla del correo">
        {templates.map((t) => (
          <button key={t.id} type="button" aria-pressed={t.id === templateId} onClick={() => onTemplate(t.id)}
            className={cn(CHOICE, t.id === templateId ? 'border-slep-blue bg-slep-blue text-white' : 'border-slep-line bg-white text-slep-ink hover:bg-[#eaf3fa]')}>{t.name}</button>
        ))}
        {canManageTemplates && (
          <Link to="/recordatorios/plantillas" aria-label="Gestionar plantillas" title="Gestionar plantillas"
            className="grid size-11 place-items-center rounded-[10px] text-slep-muted hover:bg-[#eaf3fa] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"><Settings2 className="size-5" aria-hidden="true" /></Link>
        )}
        {templateId && !hasNote && (
          <p role="alert" className="flex w-full items-start gap-2 rounded-[10px] bg-amber-100 px-3 py-2 text-[13px] text-amber-900">
            <AlertCircle className="mt-px size-4 shrink-0" aria-hidden="true" />Esta plantilla no tiene bloque de comentario: el correo no incluirá lo que escribas.
          </p>
        )}
      </div>
      <div className="relative">
        <textarea aria-label="Comentario adicional" placeholder="Comentario adicional (opcional)" maxLength={NOTE_MAX} rows={3} value={note} disabled={busy} onChange={(e) => onNote(e.target.value)}
          className="min-h-24 w-full resize-y rounded-[10px] border border-slep-line bg-white py-3 pl-3.5 pr-11 text-[15px] leading-normal text-slep-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
        <CharRing used={note.trim().length} />
      </div>
      {error && <p role="alert" className="flex items-start gap-2 rounded-[10px] bg-rose-100 px-3 py-2 text-sm text-rose-900"><AlertCircle className="mt-0.5 size-4 shrink-0" aria-hidden="true" /><span className="min-w-0 break-words">{error}</span></p>}
      <div className="flex flex-wrap justify-end gap-3 pt-1">
        <Button asChild variant="ghost" className="min-h-12 px-4 text-[15px] font-bold text-slep-ink"><Link to="/recordatorios">Cancelar</Link></Button>
        <Button type="button" variant="outline" disabled={!canSubmit || busy} onClick={() => onCreate(true)} className="min-h-12 rounded-[10px] px-5 text-[15px] font-bold text-slep-blue">Crear y enviar ahora</Button>
        <Button type="submit" disabled={!canSubmit || busy} className="min-h-12 rounded-[10px] bg-slep-blue px-5 text-[15px] font-bold text-white hover:bg-slep-blue/90 disabled:bg-[#dfe8ef] disabled:text-[#6b7f90]">Crear recordatorio</Button>
      </div>
    </div>
  );
}
