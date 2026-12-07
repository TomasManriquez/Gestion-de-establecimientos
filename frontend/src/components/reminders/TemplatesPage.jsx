import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle, ChevronDown, ChevronLeft, ChevronUp, Check, Code2, Copy, FolderOpen, Mail, MessageSquare, MousePointerClick,
  Plus, Star, Trash2, Type, ListChecks,
} from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { Switch } from '@/components/ui/switch';
import { parseApiError, remindersApi } from '@/lib/api';
import { cn } from '@/lib/utils';
import { previewEmail } from '@/lib/reminders';
import {
  BLOCK_TYPES, FIXED_LABEL, KINDS, LIMITS, SAMPLE_ITEMS, SAMPLE_NOTE, SAMPLE_REMINDER, VARIABLES, addBlock, buildTemplatePayload, duplicateOf,
  editBlock, insertVariable, isDirty, moveBlock, newDraft, removeBlock, toDraft, toggleDefault, validateDraft,
} from '@/lib/templateForm';
import EmailPreview from './EmailPreview';
import { CARD } from './SummaryCard';

const ICON = { texto: Type, medios: ListChecks, nota: MessageSquare, boton: MousePointerClick, carpeta: FolderOpen };
const FIELD = 'min-h-11 w-full min-w-0 rounded-[10px] border border-slep-line bg-white px-3.5 text-[15px] text-slep-ink outline-none transition-colors focus:border-slep-blue focus-visible:ring-2 focus-visible:ring-slep-blue/30';
const ICON_BTN = 'grid size-11 shrink-0 place-items-center rounded-[10px] text-slep-muted transition-colors hover:bg-slep-wash hover:text-slep-ink disabled:opacity-30 disabled:hover:bg-transparent';
const CONFIRM_LOSS = '¿Descartar los cambios sin guardar?';

/**
 * Plantillas de correo (administrador, ADR-022): una lista por tipo (avisos y rechazos), un editor de bloques y la vista
 * previa con datos de ejemplo. Las reglas se avisan mientras se escribe, pero el servidor las exige al guardar (R25-R28).
 */
export default function TemplatesPage() {
  const [state, setState] = useState({ status: 'loading', list: [], error: '' });
  const [kind, setKind] = useState('aviso');
  const [draft, setDraft] = useState(null);
  const [active, setActive] = useState(0);
  const [busy, setBusy] = useState(false);
  const [serverError, setServerError] = useState('');

  const saved = useMemo(() => state.list.find((t) => t.id === draft?.id) ?? null, [state.list, draft?.id]);

  const load = useCallback(async (selectId) => {
    try {
      const list = await remindersApi.templates();
      setState({ status: 'ready', list, error: '' });
      setDraft((cur) => {
        const pick = list.find((t) => t.id === (selectId ?? cur?.id)) ?? list.find((t) => t.kind === kind && t.default) ?? list.find((t) => t.kind === kind);
        return pick ? toDraft(pick) : newDraft(kind);
      });
    } catch (err) {
      setState({ status: 'error', list: [], error: parseApiError(err).message });
    }
  }, [kind]);
  // Solo al abrir: cambiar de tipo no vuelve a pedir la lista.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, []);

  const dirty = draft ? isDirty(draft, saved) : false;
  const guard = (fn) => { if (!dirty || window.confirm(CONFIRM_LOSS)) { setServerError(''); setActive(0); fn(); } };
  const pickKind = (k) => guard(() => {
    setKind(k);
    const first = state.list.find((t) => t.kind === k && t.default) ?? state.list.find((t) => t.kind === k);
    setDraft(first ? toDraft(first) : newDraft(k));
  });
  const pick = (t) => guard(() => setDraft(toDraft(t)));

  const check = useMemo(() => (draft ? validateDraft(draft) : { errors: {}, warnings: [], ok: false }), [draft]);
  const email = useMemo(() => (draft ? previewEmail(draft, SAMPLE_REMINDER, SAMPLE_ITEMS, SAMPLE_NOTE) : null), [draft]);
  const set = (patch) => { setServerError(''); setDraft((d) => ({ ...d, ...patch })); };

  const save = async (event) => {
    event.preventDefault();
    if (!check.ok || busy || (!dirty && draft.id)) return;
    setBusy(true);
    setServerError('');
    try {
      const body = buildTemplatePayload(draft);
      const res = draft.id ? await remindersApi.updateTemplate(draft.id, body) : await remindersApi.createTemplate(body);
      toast.success('Plantilla guardada');
      await load(res.template.id);
    } catch (err) {
      setServerError(parseApiError(err).message);
    } finally {
      setBusy(false);
    }
  };

  if (state.status === 'loading') {
    return <div className="flex flex-col gap-4" aria-busy="true" aria-live="polite"><span className="sr-only">Cargando plantillas…</span><Skeleton className="h-16 w-72 rounded-2xl" /><Skeleton className="h-96 w-full rounded-2xl" /></div>;
  }
  if (state.status === 'error') {
    return <Alert variant="destructive" role="alert"><AlertDescription>{state.error || 'No se pudieron cargar las plantillas.'}</AlertDescription></Alert>;
  }

  const ofKind = state.list.filter((t) => t.kind === kind);
  const lockDefault = Boolean(saved?.default);
  const unsavedNew = draft && !draft.id;

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center gap-4">
        <Button asChild variant="ghost" size="icon" className="size-11 rounded-full"><Link to="/recordatorios" aria-label="Volver al seguimiento"><ChevronLeft aria-hidden="true" /></Link></Button>
        <span className="grid size-[52px] place-items-center rounded-full bg-slep-wash text-slep-blue" aria-hidden="true"><Mail className="size-6" /></span>
        <h1 className="text-[26px] font-bold leading-tight text-slep-ink">Plantillas de correo</h1>
      </div>

      <div className="flex flex-wrap items-start gap-6">
        <section aria-label="Plantillas" className={cn(CARD, 'w-full overflow-hidden md:w-[250px] md:shrink-0')}>
          <div role="tablist" aria-label="Tipo de plantilla" className="flex gap-5 border-b border-slep-line/70 px-5">
            {KINDS.map((k) => (
              <button key={k.key} type="button" role="tab" aria-selected={kind === k.key} onClick={() => pickKind(k.key)}
                className={cn('-mb-px min-h-12 border-b-[3px] text-[15px] font-bold transition-colors', kind === k.key ? 'border-slep-blue text-slep-navy' : 'border-transparent text-slep-muted hover:text-slep-ink')}>
                {k.label}
              </button>
            ))}
          </div>
          <ul className="flex flex-col gap-0.5 p-2">
            {ofKind.map((t) => (
              <li key={t.id}>
                <button type="button" onClick={() => pick(t)} aria-current={draft?.id === t.id ? 'true' : undefined}
                  className={cn('flex min-h-12 w-full items-center gap-2.5 rounded-[10px] px-3 text-left text-[15px] transition-colors hover:bg-slep-wash/70',
                    draft?.id === t.id ? 'bg-slep-wash font-bold text-slep-ink' : t.active ? 'text-slep-ink' : 'text-slep-muted')}>
                  <span className="min-w-0 flex-1 break-words">{t.name}</span>
                  {t.default && <Star className="size-4 fill-amber-300 text-amber-500" role="img" aria-label="Predeterminada" />}
                  {!t.active && <span className="size-2 rounded-full bg-[#c3d2de]" role="img" aria-label="Inactiva" />}
                </button>
              </li>
            ))}
            {unsavedNew && draft.kind === kind && (
              <li><span className="flex min-h-12 items-center rounded-[10px] bg-slep-wash px-3 text-[15px] font-bold italic text-slep-ink" aria-current="true">{draft.name || 'Sin nombre'}</span></li>
            )}
          </ul>
          <div className="border-t border-slep-line/70 p-2 pb-3">
            <Button type="button" variant="ghost" onClick={() => guard(() => setDraft(newDraft(kind)))}
              className="min-h-11 w-full justify-start gap-2 rounded-[10px] px-3 text-sm font-bold text-slep-blue"><Plus aria-hidden="true" />Nueva plantilla</Button>
          </div>
        </section>

        {draft && (
          <form onSubmit={save} aria-label="Editor" noValidate className={cn(CARD, 'min-w-0 flex-[1_1_380px]')}>
            <div className="flex flex-wrap items-center gap-3 border-b border-slep-line/70 px-6 py-4">
              <input aria-label="Nombre de la plantilla" value={draft.name} maxLength={LIMITS.name} onChange={(e) => set({ name: e.target.value })}
                aria-invalid={Boolean(check.errors.name)} className="min-h-11 min-w-0 flex-[1_1_160px] rounded-[10px] border border-transparent bg-transparent px-2.5 text-lg font-bold text-slep-ink outline-none transition-colors hover:border-slep-line focus:border-slep-blue" />
              <button type="button" aria-pressed={draft.default} aria-label="Predeterminada" title="Predeterminada" disabled={lockDefault && draft.default}
                onClick={() => setDraft(toggleDefault(draft))} className={cn(ICON_BTN, 'disabled:opacity-100')}>
                <Star className={cn('size-[22px]', draft.default && 'fill-amber-300 text-amber-500')} aria-hidden="true" />
              </button>
              <Switch aria-label="Activa" checked={draft.active} disabled={draft.default} onCheckedChange={(active) => set({ active })} />
            </div>

            <div className="flex flex-col gap-5 px-6 py-5">
              <label className="flex flex-col gap-1.5 text-[13px] font-bold text-slep-muted">Asunto
                <input value={draft.subject} maxLength={LIMITS.subject} onChange={(e) => set({ subject: e.target.value })} aria-invalid={Boolean(check.errors.subject)} className={cn(FIELD, 'font-normal')} />
              </label>

              <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Variables">
                <Code2 className="size-[18px] text-slep-blue" aria-hidden="true" />
                {VARIABLES.map((v) => (
                  <button key={v} type="button" onClick={() => setDraft((d) => insertVariable(d, v, active))}
                    className="min-h-9 rounded-lg border border-slep-line bg-white px-2.5 text-[13px] font-bold text-slep-navy transition-colors hover:bg-slep-wash">{`{${v}}`}</button>
                ))}
              </div>
              {check.errors.variable && <p role="alert" className="text-[13px] font-bold text-rose-700">{check.errors.variable}</p>}

              <ol className="flex flex-col gap-2" aria-label="Bloques">
                {draft.blocks.map((b, i) => {
                  const Icon = ICON[b.type] ?? Type;
                  const err = check.errors[`block-${i}`];
                  return (
                    <li key={i} className={cn('flex items-start gap-3 rounded-xl border bg-white py-2.5 pl-3.5 pr-2 transition-colors', err ? 'border-rose-300' : active === i && b.type === 'texto' ? 'border-slep-blue' : 'border-slep-line')}>
                      <Icon className="mt-3 size-[18px] shrink-0 text-slep-blue" aria-hidden="true" />
                      <div className="flex min-h-11 min-w-0 flex-1 flex-col justify-center gap-1">
                        {b.type === 'texto' && (
                          <textarea aria-label={`Texto ${i + 1}`} rows={2} value={b.value} maxLength={LIMITS.text} aria-invalid={Boolean(err)} onFocus={() => setActive(i)}
                            onChange={(e) => set({ blocks: editBlock(draft.blocks, i, e.target.value) })} className="w-full resize-y rounded-lg bg-[#f8fbfe] px-1.5 py-2 text-[15px] leading-snug text-slep-ink outline-none focus-visible:ring-2 focus-visible:ring-slep-blue/30" />
                        )}
                        {b.type === 'boton' && (
                          <input aria-label={`Texto del botón ${i + 1}`} value={b.value} maxLength={LIMITS.button} aria-invalid={Boolean(err)}
                            onChange={(e) => set({ blocks: editBlock(draft.blocks, i, e.target.value) })} className="min-h-11 w-full rounded-lg bg-slep-wash px-2.5 text-[15px] font-bold text-slep-navy outline-none focus-visible:ring-2 focus-visible:ring-slep-blue/30" />
                        )}
                        {FIXED_LABEL[b.type] && <span className="text-sm text-slep-muted">{FIXED_LABEL[b.type]}</span>}
                        {err && <span role="alert" className="text-[13px] font-bold text-rose-700">{err}</span>}
                      </div>
                      <div className="flex flex-col">
                        <button type="button" aria-label={`Subir bloque ${i + 1}`} disabled={i === 0} onClick={() => set({ blocks: moveBlock(draft.blocks, i, -1) })} className="grid h-[22px] w-11 place-items-center rounded-t-lg text-slep-muted transition-colors hover:bg-slep-wash disabled:opacity-30 disabled:hover:bg-transparent"><ChevronUp className="size-4" aria-hidden="true" /></button>
                        <button type="button" aria-label={`Bajar bloque ${i + 1}`} disabled={i === draft.blocks.length - 1} onClick={() => set({ blocks: moveBlock(draft.blocks, i, 1) })} className="grid h-[22px] w-11 place-items-center rounded-b-lg text-slep-muted transition-colors hover:bg-slep-wash disabled:opacity-30 disabled:hover:bg-transparent"><ChevronDown className="size-4" aria-hidden="true" /></button>
                      </div>
                      <button type="button" aria-label={`Quitar bloque ${i + 1}`} onClick={() => { setActive(0); set({ blocks: removeBlock(draft.blocks, i) }); }} className={cn(ICON_BTN, 'text-rose-700 hover:bg-rose-50 hover:text-rose-800')}><Trash2 className="size-[18px]" aria-hidden="true" /></button>
                    </li>
                  );
                })}
              </ol>

              <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Agregar bloque">
                {BLOCK_TYPES.map(({ type, label }) => (
                  <button key={type} type="button" disabled={draft.blocks.length >= LIMITS.blocks} onClick={() => set({ blocks: addBlock(draft.blocks, type) })}
                    className="inline-flex min-h-11 items-center gap-1.5 rounded-[10px] border border-dashed border-[#9fc3dd] px-3 text-[13px] font-bold text-slep-navy transition-colors hover:bg-slep-wash disabled:opacity-40"><Plus className="size-3.5 text-slep-blue" aria-hidden="true" />{label}</button>
                ))}
              </div>

              {(check.errors.medios || check.errors.boton || check.errors.blocks) && (
                <Alert variant="destructive" role="alert"><AlertDescription>{[check.errors.blocks, check.errors.medios, check.errors.boton].filter(Boolean).join('. ')}</AlertDescription></Alert>
              )}
              {check.warnings.includes('no_note_block') && (
                <Alert role="status" className="border-amber-300 bg-amber-50 text-amber-900">
                  <AlertTriangle className="size-4" aria-hidden="true" />
                  <AlertDescription>Sin bloque de comentario, la nota del editor no llegará en el correo.</AlertDescription>
                </Alert>
              )}
              {serverError && <Alert variant="destructive" role="alert"><AlertDescription>{serverError}</AlertDescription></Alert>}
            </div>

            <div className="flex flex-wrap items-center justify-end gap-3 rounded-b-2xl border-t border-slep-line/70 bg-[#f8fbfe] px-6 py-3.5">
              <Button type="button" variant="ghost" onClick={() => guard(() => setDraft(duplicateOf(draft)))} className="min-h-12 gap-2 rounded-[10px] px-4 text-[15px] font-bold text-slep-blue"><Copy aria-hidden="true" />Duplicar</Button>
              <Button type="submit" disabled={!check.ok || busy || (!dirty && Boolean(draft.id))} className="min-h-12 gap-2 rounded-[10px] bg-slep-blue px-5 text-[15px] font-bold text-white hover:bg-slep-blue/90 disabled:bg-[#dfe8ef] disabled:text-[#6b7f90]"><Check aria-hidden="true" />Guardar</Button>
            </div>
          </form>
        )}

        {email && <EmailPreview email={email} to={[]} cc={[]} tone={draft.kind === 'rechazo' ? 'reject' : 'notice'} />}
      </div>
    </div>
  );
}
