import React, { useState } from 'react';
import { Check, Circle, CircleDot, Mail, TriangleAlert } from 'lucide-react';
import { cn } from '@/lib/utils';
import { scheduleSteps, todayInSantiago } from '@/lib/reminders';

const STEP = {
  sent: { Icon: Check, node: 'bg-success text-white', text: 'Enviado' },
  today: { Icon: CircleDot, node: 'bg-slep-blue text-white', text: 'Hoy' },
  missed: { Icon: TriangleAlert, node: 'bg-rose-100 text-rose-800', text: 'Sin envío' },
  upcoming: { Icon: Circle, node: 'bg-white text-slep-muted ring-1 ring-slep-line', text: 'Por enviar' },
};
const SHOWN = 6;

/** Calendario de avisos: cuatro pasos con su fecha y si ya salieron. Gráfico; el estado también va en texto. */
export function Schedule({ reminder, today = todayInSantiago() }) {
  const steps = scheduleSteps(reminder, today);
  return (
    <ol aria-label="Calendario de avisos" className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
      {steps.map((s) => {
        const st = STEP[s.state];
        const overdue = s.key === 'due' && s.state === 'missed';
        return (
          <li key={s.key} className="flex min-w-0 items-start gap-2.5">
            <span className={cn('mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full', st.node)} aria-hidden="true">
              <st.Icon className="size-3.5" />
            </span>
            <span className="min-w-0 leading-snug">
              <span className="block text-[13px] text-slep-muted">{s.label}</span>
              <b className="block break-words text-sm text-slep-ink">{s.date}</b>
              <span className={cn('block break-words text-[12.5px]', s.state === 'missed' ? 'text-rose-800' : 'text-slep-muted')}>
                {s.detail ?? (overdue ? 'Vencido' : st.text)}
              </span>
            </span>
          </li>
        );
      })}
    </ol>
  );
}

function Chips({ label, emails }) {
  const [all, setAll] = useState(false);
  if (!emails.length) return null;
  const shown = all ? emails : emails.slice(0, SHOWN);
  return (
    <div className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
      <span className="w-9 shrink-0 pt-1 text-[13px] text-slep-muted">{label}</span>
      <ul aria-label={`Destinatarios ${label}`} className="flex min-w-0 flex-1 flex-wrap gap-1.5">
        {shown.map((e) => (
          <li key={e} className="max-w-full break-all rounded-lg bg-white px-2.5 py-1 text-[13px] ring-1 ring-slep-line">{e}</li>
        ))}
        {emails.length > SHOWN && (
          <li>
            <button type="button" aria-expanded={all} onClick={() => setAll((v) => !v)}
              className="min-h-8 rounded-lg px-2.5 text-[13px] text-slep-blue transition-colors hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring motion-reduce:transition-none">
              {all ? 'Ver menos' : `+${emails.length - SHOWN} más`}
            </button>
          </li>
        )}
      </ul>
    </div>
  );
}

/** A quién llega el recordatorio: Para y CC como chips (se pliegan si son muchos). */
export function Recipients({ reminder }) {
  return (
    <section aria-label="Destinatarios" className="flex flex-col gap-1.5">
      <Chips label="Para" emails={reminder.to} />
      <Chips label="CC" emails={reminder.cc} />
    </section>
  );
}

/** Calendario y destinatarios de un recordatorio abierto. */
export default function ReminderSchedule({ reminder }) {
  return (
    <div className="mx-6 mb-2 mt-1.5 flex flex-col gap-3.5 rounded-xl bg-[#eef5fb] px-5 py-3.5">
      <Schedule reminder={reminder} />
      <div className="flex items-center gap-2 border-t border-slep-line/70 pt-3 text-[13px] text-slep-muted">
        <Mail className="size-4 shrink-0" aria-hidden="true" /><span>Llega a</span>
      </div>
      <Recipients reminder={reminder} />
    </div>
  );
}
