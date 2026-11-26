import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ChevronLeft } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import { parseApiError, remindersApi } from '@/lib/api';
import { previewEmail } from '@/lib/reminders';
import {
  EMPTY_FORM, FORM_ERRORS, buildPayload, businessDaysLeft, externalEmails, nextBusinessDay, progressOf, recipientsOf, stepsDone, todayInSantiago, visibleCount,
} from '@/lib/reminderForm';
import EmailPreview from './EmailPreview';
import Step from './Stepper';
import { DatesStep, IndicatorStep, MailStep, RecipientsStep, TeamStep } from './NewReminderSteps';

const TITLES = ['Equipo', 'Indicador', 'Destinatarios', 'Fechas y carpeta', 'Correo'];

/**
 * «Nuevo recordatorio» (editor, ADR-022): formulario progresivo — equipo, indicador y medios, destinatarios, fechas y
 * carpeta, correo —, donde cada paso aparece al completar el anterior, con la vista previa del correo al lado. Las
 * validaciones de aquí guían; el servidor decide al crear (R16-R22) y su mensaje se muestra junto al paso.
 */
export default function NewReminderPage() {
  const navigate = useNavigate();
  const [boot, setBoot] = useState({ status: 'loading', error: '' });
  const [data, setData] = useState({ teams: [], holidays: new Set(), templates: [], groups: [], domains: [], admin: false });
  const [form, setForm] = useState(EMPTY_FORM);
  const [indicators, setIndicators] = useState({ list: [], loading: false });
  const [instrument, setInstrument] = useState('all');
  const [busy, setBusy] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const today = todayInSantiago();

  const load = useCallback(async () => {
    try {
      const [ctx, catalog, holidays, templates, groups] = await Promise.all([
        remindersApi.context(), remindersApi.catalog(), remindersApi.holidays(), remindersApi.templates('aviso'), remindersApi.groups(),
      ]);
      setData({ teams: catalog.teams.filter((t) => t.indicators > 0), holidays: new Set(holidays.map((h) => h.date)), templates, groups,
        domains: ctx.email_domains ?? [], admin: ctx.actions?.includes('manage_templates') ?? false });
      setForm((f) => ({ ...f, templateId: f.templateId || (templates.find((t) => t.default) ?? templates[0])?.id || '' }));
      setBoot({ status: 'ready', error: '' });
    } catch (err) {
      setBoot({ status: 'error', error: parseApiError(err).message });
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  // Los indicadores se piden al elegir equipos (R16); si el elegido deja de ofrecerse, se limpia.
  const teamsKey = form.teams.join(',');
  useEffect(() => {
    if (form.teams.length === 0) { setIndicators({ list: [], loading: false }); return undefined; }
    let alive = true;
    setIndicators((s) => ({ ...s, loading: true }));
    remindersApi.indicators(form.teams).then((list) => {
      if (!alive) return;
      setIndicators({ list, loading: false });
      setForm((f) => (list.some((i) => i.id === f.indicatorId) ? f : { ...f, indicatorId: '', mdvIds: [] }));
    }).catch((err) => { if (alive) { setIndicators({ list: [], loading: false }); toast.error(parseApiError(err).message); } });
    return () => { alive = false; };
  }, [teamsKey]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (patch) => { setSubmitError(''); setForm((f) => ({ ...f, ...patch })); };
  const done = stepsDone(form, { today, holidays: data.holidays, templates: data.templates });
  const shown = visibleCount(done);
  const indicator = indicators.list.find((i) => i.id === form.indicatorId);
  const template = data.templates.find((t) => t.id === form.templateId);
  const chosenMdvs = (indicator?.mdvs ?? []).filter((m) => form.mdvIds.includes(m.id));
  const to = recipientsOf(form.recipients, 'to');
  const cc = recipientsOf(form.recipients, 'cc');

  const email = useMemo(() => {
    if (!template) return { subject: '', blocks: [], hasNote: true };
    const reminder = { instrument: indicator?.instrument ?? '', indicator_name: indicator?.name ?? '', due_on: form.due, days_left: businessDaysLeft(today, form.due, data.holidays) };
    return previewEmail(template, reminder, chosenMdvs, form.note);
  }, [template, indicator, form.due, form.note, chosenMdvs, today, data.holidays]);

  const create = async (sendNow) => {
    setBusy(true);
    setSubmitError('');
    try {
      const res = await remindersApi.create(buildPayload(form, sendNow));
      if (res.notice?.failed || res.notice?.ok === false) toast.warning('Recordatorio creado, pero el correo no salió. Puedes reintentarlo con «Enviar ahora».');
      else toast.success(sendNow ? 'Recordatorio creado y enviado' : 'Recordatorio creado');
      navigate('/recordatorios');
    } catch (err) {
      const e = parseApiError(err);
      const known = FORM_ERRORS[err?.response?.data?.detail?.code];
      setSubmitError(known ? known[1] : e.message);
    } finally {
      setBusy(false);
    }
  };

  if (boot.status === 'loading') {
    return <div className="flex flex-col gap-4" aria-busy="true" aria-live="polite"><span className="sr-only">Cargando el formulario…</span><Skeleton className="h-16 w-full rounded-2xl" /><Skeleton className="h-96 w-full rounded-2xl" /></div>;
  }
  if (boot.status === 'error') {
    return (
      <Alert variant="destructive" role="alert" className="flex flex-wrap items-center justify-between gap-3">
        <AlertDescription>{boot.error}</AlertDescription>
        <Button type="button" variant="outline" onClick={() => { setBoot({ status: 'loading', error: '' }); load(); }}>Reintentar</Button>
      </Alert>
    );
  }

  const pct = progressOf(done);
  const progress = (
    <div role="progressbar" aria-label="Progreso del recordatorio" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} className="h-1.5 overflow-hidden rounded-full bg-slep-line">
      <div className="h-full rounded-full transition-[width,background-color] duration-700 ease-out motion-reduce:transition-none" style={{ width: `${pct}%`, background: pct === 100 ? '#0a7a56' : '#0872b8' }} />
    </div>
  );

  return (
    <div className="mx-auto flex w-full min-w-0 max-w-[1120px] flex-col gap-4">
      <div>
        <Link to="/recordatorios" className="inline-flex min-h-11 items-center gap-1.5 text-sm font-bold text-slep-blue hover:underline"><ChevronLeft className="size-4" aria-hidden="true" />Volver al seguimiento</Link>
        <h1 className="text-[26px] font-bold leading-tight text-slep-ink">Nuevo recordatorio</h1>
      </div>
      <div className="flex flex-wrap items-start gap-8">
        <form noValidate onSubmit={(e) => { e.preventDefault(); if (done.every(Boolean)) create(false); }} className="min-w-0 flex-[999_1_600px]" aria-label="Nuevo recordatorio">
          <Step index={1} title={TITLES[0]} visible done={done[0]} nextVisible={shown > 1}>
            <TeamStep teams={data.teams} selected={form.teams} onToggle={(slug) => set({ teams: form.teams.includes(slug) ? form.teams.filter((s) => s !== slug) : [...form.teams, slug] })} />
          </Step>
          <Step index={2} title={TITLES[1]} visible={shown > 1} done={done[1]} nextVisible={shown > 2}>
            <IndicatorStep indicators={indicators.list} loading={indicators.loading} instrument={instrument} onInstrument={setInstrument} indicatorId={form.indicatorId} mdvIds={form.mdvIds}
              onPick={(n) => set({ indicatorId: n.id, mdvIds: n.mdvs.filter((m) => !m.held).map((m) => m.id) })}
              onToggleMdv={(id) => set({ mdvIds: form.mdvIds.includes(id) ? form.mdvIds.filter((m) => m !== id) : [...form.mdvIds, id] })} />
          </Step>
          <Step index={3} title={TITLES[2]} visible={shown > 2} done={done[2]} nextVisible={shown > 3}>
            <RecipientsStep recipients={form.recipients} onChange={(recipients) => set({ recipients })} groups={data.groups} external={externalEmails(form.recipients, data.domains)}
              onGroupSaved={(g) => setData((d) => ({ ...d, groups: [...d.groups, g].sort((a, b) => a.name.localeCompare(b.name, 'es')) }))} />
          </Step>
          <Step index={4} title={TITLES[3]} visible={shown > 3} done={done[3]} nextVisible={shown > 4}>
            <DatesStep form={form} onField={(k, v) => set({ [k]: v })} today={today} holidays={data.holidays} minFirst={nextBusinessDay(today, data.holidays)} />
          </Step>
          <Step index={5} title={TITLES[4]} visible={shown > 4} done={done[4]} nextVisible={false} last>
            <MailStep templates={data.templates} templateId={form.templateId} onTemplate={(id) => set({ templateId: id })} hasNote={email.hasNote} note={form.note}
              onNote={(note) => set({ note })} error={submitError} canManageTemplates={data.admin} busy={busy} onCreate={create} canSubmit={done.every(Boolean)} />
          </Step>
        </form>
        <EmailPreview email={email} to={to} cc={cc} tone="notice" before={progress} />
      </div>
    </div>
  );
}
