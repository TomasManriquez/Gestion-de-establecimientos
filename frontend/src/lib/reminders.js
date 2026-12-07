/**
 * reminders.js — lógica PURA del seguimiento de recordatorios (ADR-022): estados, conteos, filtros y fechas.
 * No toca la red ni el DOM, así que se prueba sin montar nada (test_FE28_*). Los estados y plazos los calcula el
 * backend (`derive_status`, `business_days_left`); aquí solo se agrupan y se muestran.
 */

/** Estados de un medio de verificación (MdV) dentro de un recordatorio. `dot` y `text` son clases de Tailwind. */
export const ITEM_STATES = {
  approved: { label: 'Aprobado', dot: 'bg-success', text: 'text-success', color: '#0a7a56' },
  under_review: { label: 'Por revisar', dot: 'bg-slep-blue', text: 'text-[#0b5f99]', color: '#0872b8' },
  rejected: { label: 'Rechazado', dot: 'bg-rose-700', text: 'text-rose-800', color: '#be123c' },
  pending: { label: 'Pendiente', dot: 'bg-[#9fb3c4]', text: 'text-slate-600', color: '#9fb3c4' },
};
/** Orden de las barras y de las listas: primero lo resuelto, al final lo que falta. */
export const ITEM_ORDER = ['approved', 'under_review', 'rejected', 'pending'];

/** Estado derivado del recordatorio (lo entrega el backend). */
export const REMINDER_STATES = {
  alert: { label: 'En alerta', dot: 'bg-rose-700', text: 'text-rose-800', color: '#be123c' },
  pending: { label: 'Pendiente', dot: 'bg-[#7d93a6]', text: 'text-slate-600', color: '#7d93a6' },
  review: { label: 'En revisión', dot: 'bg-slep-blue', text: 'text-[#0b5f99]', color: '#0872b8' },
  done: { label: 'Cumplido', dot: 'bg-success', text: 'text-success', color: '#0a7a56' },
  cancelled: { label: 'Cancelado', dot: 'bg-slate-400', text: 'text-slate-600', color: '#94a3b8' },
};

export const TABS = [
  { key: 'all', label: 'Todos' },
  { key: 'alert', label: 'En alerta' },
  { key: 'pending', label: 'Pendientes' },
  { key: 'review', label: 'En revisión' },
  { key: 'done', label: 'Cumplidos' },
  { key: 'cancelled', label: 'Cancelados' },
];

/** Días hábiles que abarca la línea de tiempo y los que forman la zona de alerta (mismo 5 que el backend). */
export const TIMELINE_DAYS = 34;
export const ALERT_DAYS = 5;

const MONTHS = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre', 'octubre',
  'noviembre', 'diciembre'];

/** "2026-12-18" → "18 de diciembre". Se arma a mano para no depender de la zona horaria ni de Intl. */
export function formatDueDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  if (!m) return '—';
  return `${Number(m[3])} de ${MONTHS[Number(m[2]) - 1]}`;
}

const SHORT_MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

/** "2026-12-18" → "18 dic" (o null si no es una fecha). */
export function shortDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  return m ? `${Number(m[3])} ${SHORT_MONTHS[Number(m[2]) - 1]}` : null;
}

/** Hoy en Chile (AAAA-MM-DD): el calendario de avisos es de `America/Santiago`, no del navegador. */
export const todayInSantiago = (now = new Date()) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Santiago' }).format(now);

/**
 * Calendario de avisos de un recordatorio como cuatro pasos para dibujar: primer aviso, segundo, finales y
 * vencimiento. `state`: `sent` (salió), `today` (toca hoy o la ventana está en curso), `missed` (ya pasó sin
 * salir) o `upcoming`. Lo que salió viene del servidor (`reminder.sent`); la fecha de hoy se pasa de afuera.
 */
export function scheduleSteps(reminder, today) {
  const sent = reminder.sent ?? {};
  const finalFrom = reminder.final_from ?? reminder.due_on;
  const done = (on, ok) => (ok ? 'sent' : on < today ? 'missed' : on === today ? 'today' : 'upcoming');
  const finalState = today > reminder.due_on ? (sent.final > 0 ? 'sent' : 'missed') : today >= finalFrom ? 'today' : 'upcoming';
  return [
    { key: 'first', label: '1.er aviso', date: shortDate(reminder.first_on), state: done(reminder.first_on, Boolean(sent.first)),
      detail: sent.first ? `Enviado ${shortDate(sent.first)}` : null },
    { key: 'second', label: '2.º aviso', date: shortDate(reminder.second_on), state: done(reminder.second_on, Boolean(sent.second)),
      detail: sent.second ? `Enviado ${shortDate(sent.second)}` : null },
    { key: 'final', label: 'Finales', date: finalFrom === reminder.due_on ? shortDate(finalFrom) : `${shortDate(finalFrom)} – ${shortDate(reminder.due_on)}`,
      state: finalState, detail: sent.final > 0 ? `${sent.final} ${sent.final === 1 ? 'enviado' : 'enviados'}` : null },
    { key: 'due', label: 'Vence', date: shortDate(reminder.due_on),
      state: today > reminder.due_on ? 'missed' : today === reminder.due_on ? 'today' : 'upcoming',
      detail: sent.overdue > 0 ? `${sent.overdue} ${sent.overdue === 1 ? 'aviso vencido' : 'avisos vencidos'}` : null },
  ];
}

/** Plazo en días hábiles: «Vence hoy», «Vence en 4 d. hábiles», «Venció hace 2 d. hábiles». */
export function dueText(daysLeft) {
  if (daysLeft === 0) return 'Vence hoy';
  if (daysLeft > 0) return `Vence en ${daysLeft} d. hábiles`;
  return `Venció hace ${-daysLeft} d. hábiles`;
}

/** Los recordatorios cancelados no cuentan en el resumen, los gráficos ni la pestaña «Todos». */
export const isLive = (reminder) => reminder.status !== 'cancelled';

/** Estados de los MdV de un recordatorio, sin los cancelados (quitados al editar). */
export const liveItems = (reminder) => reminder.items.filter((i) => i.status !== 'cancelled');

const emptyCounts = () => ({ approved: 0, under_review: 0, rejected: 0, pending: 0 });

/** Conteo de MdV por estado de uno o varios recordatorios. */
export function countItems(reminders) {
  const counts = emptyCounts();
  reminders.forEach((r) => liveItems(r).forEach((i) => { if (i.status in counts) counts[i.status] += 1; }));
  return counts;
}

/** Resumen de la tarjeta superior: entregados = aprobados + por revisar. */
export function summarize(reminders) {
  const live = reminders.filter(isLive);
  const counts = countItems(live);
  const total = ITEM_ORDER.reduce((n, k) => n + counts[k], 0);
  return {
    reminders: live.length,
    alerts: live.filter((r) => r.status === 'alert').length,
    counts,
    total,
    delivered: counts.approved + counts.under_review,
  };
}

/** Avance por equipo: cada recordatorio cuenta para todos sus equipos. Ordenado por nombre. */
export function teamProgress(reminders) {
  const byTeam = new Map();
  reminders.filter(isLive).forEach((r) => r.teams.forEach((t) => {
    if (!byTeam.has(t.slug)) byTeam.set(t.slug, { slug: t.slug, name: t.name, reminders: [] });
    byTeam.get(t.slug).reminders.push(r);
  }));
  return [...byTeam.values()]
    .map(({ slug, name, reminders: list }) => {
      const counts = countItems(list);
      const total = ITEM_ORDER.reduce((n, k) => n + counts[k], 0);
      return { slug, name, counts, total, done: counts.approved + counts.under_review };
    })
    .sort((a, b) => a.name.localeCompare(b.name, 'es'));
}

/** Filtros de la tabla: equipo (slug) e instrumento (sigla); 'all' no filtra. */
export function applyFilters(reminders, { team = 'all', instrument = 'all' } = {}) {
  return reminders.filter((r) => (team === 'all' || r.teams.some((t) => t.slug === team))
    && (instrument === 'all' || r.instrument === instrument));
}

/** Los de una pestaña. «Todos» no incluye los cancelados; «Cancelados» solo ellos. */
export function inTab(reminders, tab) {
  if (tab === 'cancelled') return reminders.filter((r) => r.status === 'cancelled');
  if (tab === 'all') return reminders.filter(isLive);
  return reminders.filter((r) => r.status === tab);
}

/** Cuántos hay en cada pestaña con los filtros de equipo e instrumento ya aplicados. */
export function tabCounts(reminders) {
  const out = {};
  TABS.forEach((t) => { out[t.key] = inTab(reminders, t.key).length; });
  return out;
}

/** Del vencimiento más próximo (o más atrasado) al más lejano. */
export const sortByDue = (reminders) => [...reminders].sort((a, b) => a.days_left - b.days_left || a.id.localeCompare(b.id));

/** Opciones únicas de los filtros, tomadas de lo que hay (no de un catálogo que no se está leyendo). */
export function filterOptions(reminders) {
  const teams = new Map();
  const instruments = new Set();
  reminders.forEach((r) => {
    r.teams.forEach((t) => teams.set(t.slug, t.name));
    if (r.instrument) instruments.add(r.instrument);
  });
  return {
    teams: [...teams.entries()].map(([slug, name]) => ({ slug, name })).sort((a, b) => a.name.localeCompare(b.name, 'es')),
    instruments: [...instruments].sort((a, b) => a.localeCompare(b, 'es')),
  };
}

/**
 * Puntos de la línea de tiempo: posición (0-100 %) según los días hábiles que faltan, acotada a la ventana.
 * Los vencidos y los que vencen hoy quedan en 0; `row` los reparte en tres filas para que no se tapen.
 */
export function timelinePoints(reminders) {
  return sortByDue(reminders.filter(isLive).filter((r) => r.status !== 'done')).map((r, i) => ({
    id: r.id,
    left: Math.min(Math.max(r.days_left, 0), TIMELINE_DAYS) / TIMELINE_DAYS * 100,
    row: i % 3,
    status: r.status,
    title: `${r.indicator_name} — ${formatDueDate(r.due_on)}`,
  }));
}

/** El destinatario solo puede marcar lo pendiente o lo rechazado (R06); lo demás se muestra, sin casilla. */
export const isMarkable = (item) => item.status === 'pending' || item.status === 'rejected';

/** MdV vivos ordenados para la pantalla de entrega: primero lo que se puede marcar (rechazados antes), luego lo resuelto. */
export function deliveryItems(reminder) {
  const rank = { rejected: 0, pending: 1, under_review: 2, approved: 3 };
  return [...liveItems(reminder)].sort((a, b) => (rank[a.status] ?? 9) - (rank[b.status] ?? 9));
}

/** Motivos de un MdV que no se pudo marcar, en palabras (códigos de `ReminderError`). */
export const MARK_ERRORS = {
  not_recipient: 'Tu correo no figura como destinatario de este recordatorio.',
  reminder_cancelled: 'Este recordatorio fue cancelado.',
  invalid_transition: 'Ese medio ya no se puede marcar: otra persona lo entregó o cambió de estado.',
  forbidden_transition: 'Ese medio ya no se puede marcar.',
  invalid_deliverer: 'La persona que entregó debe ser destinataria del recordatorio.',
  not_found: 'No se encontró ese medio en el recordatorio.',
};

/** «Entregó persona@… · 14 nov» (R43); vacío si aún no se entregó. La fecha va en hora de Santiago. */
export function deliveredLabel(item) {
  if (!item?.delivered_by) return '';
  const d = item.delivered_at ? new Date(item.delivered_at) : null;
  const when = d && !Number.isNaN(d.getTime())
    ? new Intl.DateTimeFormat('es-CL', { day: 'numeric', month: 'short', timeZone: 'America/Santiago' }).format(d).replace('.', '') : '';
  return `Entregó ${item.delivered_by}${when ? ` · ${when}` : ''}`;
}

// ------------------------------------------------------------------------------------------------ rechazo
export const NOTE_MIN = 5;
export const NOTE_MAX = 300;
/** Motivos frecuentes: agregan una frase al comentario (se puede editar). */
export const REJECT_REASONS = ['Falta la firma', 'Archivo ilegible', 'Información incompleta', 'Versión desactualizada'];

/** Lo que el editor puede rechazar: lo que el destinatario entregó y espera revisión. */
export const rejectableItems = (reminder) => liveItems(reminder).filter((i) => i.status === 'under_review');

/** Valida el comentario del rechazo (R07: de 5 a 300 caracteres, sin contar espacios de los bordes). */
export const noteLength = (text) => text.trim().length;
export const isValidNote = (text) => noteLength(text) >= NOTE_MIN && noteLength(text) <= NOTE_MAX;

/** Agrega una frase al comentario: «Falta la firma.» (sin duplicar puntos ni pasar de NOTE_MAX). */
export function addReason(text, reason) {
  const base = text.trim().replace(/[.\s]*$/, '');
  return `${base ? `${base}. ` : ''}${reason}.`.slice(0, NOTE_MAX);
}

/** Texto de `{plazo}` (R12), igual que `plazo_text` del backend. */
export function plazoText(daysLeft) {
  if (daysLeft > 1) return `quedan ${daysLeft} días hábiles`;
  if (daysLeft === 1) return 'queda 1 día hábil';
  if (daysLeft === 0) return 'vence hoy';
  if (daysLeft === -1) return 'venció hace 1 día hábil';
  return `venció hace ${-daysLeft} días hábiles`;
}

/** "2026-12-18" → "18 de diciembre de 2026" (R30). */
export function longDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  return m ? `${Number(m[3])} de ${MONTHS[Number(m[2]) - 1]} de ${m[1]}` : '';
}

/**
 * Vista previa del correo con la plantilla elegida. Es una aproximación en texto plano de lo que arma el servidor
 * (`reminders_templates.render`): el correo real lo genera siempre el backend, que escapa y calcula los plazos.
 */
export function previewEmail(template, reminder, items, note) {
  // Sin fecha aún (formulario en curso) las variables de plazo se dejan visibles entre corchetes.
  const known = Boolean(reminder.due_on);
  const values = {
    instrumento: reminder.instrument, indicador: reminder.indicator_name,
    vencimiento: known ? longDate(reminder.due_on) : '[vencimiento]',
    dias_habiles: known ? String(reminder.days_left) : '[días hábiles]', plazo: known ? plazoText(reminder.days_left) : '[plazo]',
  };
  const fill = (s) => (s ?? '').replace(/\{(\w+)\}/g, (all, k) => (k in values ? values[k] : all));
  const blocks = (template?.blocks ?? []).flatMap((b) => {
    if (b.type === 'texto') return [{ type: 'texto', text: fill(b.value) }];
    if (b.type === 'medios') return [{ type: 'medios', items: items.map((i) => i.text) }];
    if (b.type === 'nota') return note.trim() ? [{ type: 'nota', text: note.trim() }] : [{ type: 'nota', text: '', empty: true }];
    if (b.type === 'boton') return [{ type: 'boton', text: b.value }];
    if (b.type === 'carpeta') return [{ type: 'carpeta', text: 'Carpeta de Drive' }];
    return [];
  });
  return { subject: fill(template?.subject).split(/\s+/).join(' ').trim(), blocks, hasNote: (template?.blocks ?? []).some((b) => b.type === 'nota') };
}
