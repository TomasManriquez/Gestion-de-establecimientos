import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { Alert, AlertDescription } from '@/components/ui/alert';
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty';
import { Skeleton } from '@/components/ui/skeleton';
import { can } from '@/lib/access';
import { parseApiError, remindersApi } from '@/lib/api';
import { applyFilters, filterOptions, inTab, sortByDue, summarize, tabCounts, teamProgress } from '@/lib/reminders';
import ReminderList from './ReminderList';
import SummaryCard from './SummaryCard';
import TeamProgress from './TeamProgress';

/**
 * Seguimiento de recordatorios (ADR-022). Lee el panel completo (decenas de recordatorios) y calcula resumen,
 * avance por equipo y filtros en el cliente. Aprobar, reabrir, «enviar ahora» y cancelar son comodidad de quien
 * gestiona: el servidor decide (`require_access`) y la pantalla se recarga con lo que éste responde.
 */
export default function RemindersPage({ currentUser }) {
  const canManage = can(currentUser, 'recordatorios', 'write');
  const [data, setData] = useState({ status: 'loading', items: [], error: '' });
  const [tab, setTab] = useState('all');
  const [filters, setFilters] = useState({ team: 'all', instrument: 'all' });
  const [openIds, setOpenIds] = useState({});
  const [busy, setBusy] = useState(false);
  const [toCancel, setToCancel] = useState(null);
  const [toResend, setToResend] = useState(null);

  const load = useCallback(async () => {
    try {
      setData({ status: 'ready', items: await remindersApi.list(), error: '' });
    } catch (err) {
      setData((d) => ({ ...d, status: 'error', error: parseApiError(err).message }));
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const all = data.items;
  const filtered = useMemo(() => applyFilters(all, filters), [all, filters]);
  const counts = useMemo(() => tabCounts(filtered), [filtered]);
  const rows = useMemo(() => sortByDue(inTab(filtered, tab)), [filtered, tab]);
  const summary = useMemo(() => summarize(all), [all]);
  const teams = useMemo(() => teamProgress(all), [all]);
  const options = useMemo(() => filterOptions(all), [all]);

  const toggle = (id) => setOpenIds((o) => ({ ...o, [id]: !o[id] }));

  /** Ejecuta una acción del editor, avisa el resultado y recarga. Un fallo muestra el motivo que dio el servidor. */
  const run = async (action, success) => {
    setBusy(true);
    try {
      const result = await action();
      toast.success(typeof success === 'function' ? success(result) : success);
    } catch (err) {
      toast.error(parseApiError(err).message);
    } finally {
      setBusy(false);
      load();
    }
  };

  const sendNow = (r) => run(() => remindersApi.sendNow(r.id), (res) => `Correo enviado a ${res.recipients} ${res.recipients === 1 ? 'destinatario' : 'destinatarios'}`);

  const rowProps = {
    canManage, canAudit: can(currentUser, 'recordatorios', 'manage'), busy,
    onApprove: (r, item) => run(() => remindersApi.approve(r.id, [item.delivery_id]), 'Medio aprobado'),
    onReopen: (r, item) => run(() => remindersApi.reopen(r.id, [item.delivery_id]), 'Medio reabierto: vuelve a revisión'),
    onSendNow: (r) => (r.notice_today ? setToResend(r) : sendNow(r)),
    onCancel: (r) => setToCancel(r),
  };

  if (data.status === 'loading') {
    return (
      <div className="flex flex-col gap-6" aria-busy="true" aria-live="polite">
        <span className="sr-only">Cargando recordatorios…</span>
        <Skeleton className="h-64 w-full rounded-2xl" /><Skeleton className="h-24 w-full rounded-2xl" /><Skeleton className="h-72 w-full rounded-2xl" />
      </div>
    );
  }
  if (data.status === 'error' && all.length === 0) {
    return (
      <Alert variant="destructive" role="alert" className="flex flex-wrap items-center justify-between gap-3">
        <AlertDescription>{data.error}</AlertDescription>
        <Button type="button" variant="outline" onClick={() => { setData({ status: 'loading', items: [], error: '' }); load(); }}>Reintentar</Button>
      </Alert>
    );
  }
  if (all.length === 0) {
    return (
      <Empty className="py-24">
        <EmptyHeader>
          <EmptyMedia variant="icon"><Bell /></EmptyMedia>
          <EmptyTitle>Aún no hay recordatorios</EmptyTitle>
          <EmptyDescription>Cuando se cree el primero, aquí verás qué se entregó y qué falta.</EmptyDescription>
        </EmptyHeader>
        {canManage && <EmptyContent><Button asChild><Link to="/recordatorios/nuevo"><Plus aria-hidden="true" />Nuevo recordatorio</Link></Button></EmptyContent>}
      </Empty>
    );
  }

  return (
    <div className="flex min-w-0 flex-col gap-6">
      {data.status === 'error' && <Alert variant="destructive" role="alert"><AlertDescription>{data.error}</AlertDescription></Alert>}
      <SummaryCard summary={summary} reminders={all} action={canManage ? (
        <Button asChild className="min-h-11 self-start rounded-[10px] bg-slep-blue font-bold text-white hover:bg-slep-blue/90">
          <Link to="/recordatorios/nuevo"><Plus aria-hidden="true" />Nuevo recordatorio</Link>
        </Button>) : null} />
      <TeamProgress teams={teams} />
      <ReminderList rows={rows} counts={counts} tab={tab} onTab={setTab} filters={filters} options={options}
        onFilter={(key, value) => setFilters((f) => ({ ...f, [key]: value }))} openIds={openIds} onToggle={toggle} rowProps={rowProps} />

      <AlertDialog open={Boolean(toResend)} onOpenChange={(next) => !next && setToResend(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Ya se envió un correo hoy</AlertDialogTitle>
            <AlertDialogDescription className="break-words">
              {toResend?.indicator_name}. Este recordatorio ya envió un correo hoy. ¿Quieres enviar otro igual a sus destinatarios?
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Volver</AlertDialogCancel>
            <AlertDialogAction onClick={() => { const r = toResend; setToResend(null); sendNow(r); }}>Enviar de todos modos</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={Boolean(toCancel)} onOpenChange={(next) => !next && setToCancel(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>¿Cancelar este recordatorio?</AlertDialogTitle>
            <AlertDialogDescription className="break-words">
              {toCancel?.indicator_name}. Dejará de enviar correos y sus medios pendientes quedarán libres para otro recordatorio. Lo ya aprobado se conserva.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Volver</AlertDialogCancel>
            <AlertDialogAction className="bg-rose-700 text-white hover:bg-rose-800"
              onClick={() => { const r = toCancel; setToCancel(null); run(() => remindersApi.cancel(r.id), 'Recordatorio cancelado'); }}>
              Cancelar recordatorio
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
