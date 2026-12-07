import React, { useEffect, useState } from 'react';
import { CheckCircle2, Mail, XCircle } from 'lucide-react';
import { remindersApi } from '@/lib/api';

const TYPES = { first: 'Primer aviso', second: 'Segundo aviso', final: 'Aviso final', overdue: 'Vencido', manual: 'Envío manual', review: 'Aviso a revisores' };
const ERRORS = { rejection: 'Rechazo' };
const fmt = (at) => {
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('es-CL', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
};

/** Envíos de un recordatorio (solo administración): una línea por correo, con su resultado. Se carga al abrir la fila. */
export default function NoticeLog({ reminderId, refreshKey }) {
  const [state, setState] = useState({ status: 'loading', rows: [] });
  useEffect(() => {
    let live = true;
    remindersApi.notices(reminderId)
      .then((rows) => live && setState({ status: 'ok', rows }))
      .catch(() => live && setState({ status: 'error', rows: [] }));
    return () => { live = false; };
  }, [reminderId, refreshKey]);

  return (
    <section aria-label="Envíos de correo" className="mx-6 mb-2 rounded-xl bg-[#eef5fb] px-5 py-2">
      <h3 className="flex items-center gap-2 text-[13px] font-bold text-slep-navy"><Mail className="size-4" aria-hidden="true" />Envíos</h3>
      {state.status === 'error' && <p role="alert" className="py-1 text-[13px] text-rose-800">No se pudo cargar</p>}
      {state.status === 'ok' && state.rows.length === 0 && <p className="py-1 text-[13px] text-slep-muted">Sin envíos</p>}
      <ul className="max-h-56 overflow-y-auto">
        {state.rows.map((r, i) => {
          const failed = !r.ok;
          const Icon = failed ? XCircle : CheckCircle2;
          return (
            <li key={`${r.at}-${i}`} className="flex min-h-9 flex-wrap items-center gap-x-4 gap-y-0.5 py-1 text-[13px]">
              <Icon className={failed ? 'size-4 shrink-0 text-rose-700' : 'size-4 shrink-0 text-success'} aria-hidden="true" />
              <span className="sr-only">{failed ? 'Falló' : 'Enviado'}</span>
              <span className="min-w-0 flex-[1_1_9rem] break-words font-medium">{TYPES[r.type] ?? r.type}</span>
              <span className="text-slep-muted">{fmt(r.at)}</span>
              {r.ok && <span className="text-slep-muted">{r.recipients} {r.recipients === 1 ? 'destinatario' : 'destinatarios'}</span>}
              {failed && <span className="min-w-0 break-all text-rose-800">{ERRORS[r.error] ?? r.error}</span>}
            </li>
          );
        })}
      </ul>
    </section>
  );
}
