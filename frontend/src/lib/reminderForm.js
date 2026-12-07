/**
 * reminderForm.js — lógica PURA del formulario «Nuevo recordatorio» (ADR-022): pasos que aparecen de a uno, fechas
 * en días hábiles, destinatarios y carga útil. No toca la red ni el DOM (se prueba sin montar nada, test_FE31_*).
 * Las reglas replican R16-R21 del backend para guiar al usuario; el servidor las vuelve a validar al crear y su
 * respuesta manda (`FORM_ERRORS` traduce sus códigos a un mensaje junto al campo).
 */
import { NOTE_MAX } from '@/lib/reminders';

export const MAX_RECIPIENTS = 50;                                  // R19 (propuesta: tope por seguridad, no verificado)
export const STEPS = ['team', 'indicator', 'recipients', 'dates', 'mail'];
const MONTHS_SHORT = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];

export const EMPTY_FORM = {
  teams: [], indicatorId: '', mdvIds: [], recipients: [], first: '', second: '', due: '', drive: '', templateId: '', note: '',
};

// ------------------------------------------------------------------------------------------------ correos
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export const normEmail = (value) => (value ?? '').trim().toLowerCase();
export const isValidEmail = (value) => EMAIL_RE.test(normEmail(value));

/** Correos fuera de los dominios permitidos: reciben el aviso pero no pueden iniciar sesión ni marcar (R19). */
export const externalEmails = (recipients, domains) => {
  const allowed = new Set((domains ?? []).map((d) => d.toLowerCase()));
  return allowed.size === 0 ? [] : recipients.map((r) => r.email).filter((e) => !allowed.has(e.split('@')[1]));
};

/**
 * Agrega un destinatario (por defecto en «Para»). Sin repetir, sin distinguir mayúsculas, hasta MAX_RECIPIENTS.
 * Devuelve la lista nueva y el motivo si no se pudo: 'invalid' | 'duplicate' | 'full'.
 */
export function addRecipient(list, { email, name = '' }, kind = 'to') {
  const e = normEmail(email);
  if (!isValidEmail(e)) return { list, reason: 'invalid' };
  if (list.some((r) => r.email === e)) return { list, reason: 'duplicate' };
  if (list.length >= MAX_RECIPIENTS) return { list, reason: 'full' };
  return { list: [...list, { email: e, name, kind }], reason: '' };
}

/** Agrega varios (un grupo) y cuenta cuántos entraron. */
export function addMany(list, emails, kind = 'to') {
  let current = list;
  let added = 0;
  emails.forEach((email) => {
    const r = addRecipient(current, { email }, kind);
    if (!r.reason) { current = r.list; added += 1; }
  });
  return { list: current, added };
}

export const flipKind = (list, email) => list.map((r) => (r.email === email ? { ...r, kind: r.kind === 'to' ? 'cc' : 'to' } : r));
export const removeRecipient = (list, email) => list.filter((r) => r.email !== email);
export const recipientsOf = (list, kind) => list.filter((r) => r.kind === kind).map((r) => r.email);

// ------------------------------------------------------------------------------------------------ fechas
/** Hoy en Santiago como AAAA-MM-DD (R10), sin depender de la zona del navegador. */
export const todayInSantiago = (now = new Date()) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Santiago' }).format(now);

/** Día hábil: lunes a viernes que no sea feriado (R11). `holidays` es un Set de AAAA-MM-DD. */
export function isBusinessDay(iso, holidays = new Set()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  if (!m) return false;
  const dow = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
  return dow !== 0 && dow !== 6 && !holidays.has(iso);
}

/** R12: días hábiles después de hoy hasta la fecha límite inclusive; 0 = vence hoy; negativo = vencido. */
export function businessDaysLeft(today, due, holidays = new Set()) {
  if (!today || !due) return 0;
  const sign = due >= today ? 1 : -1;
  const [from, to] = sign === 1 ? [today, due] : [due, today];
  let n = 0;
  let cursor = from;
  while (cursor < to) {
    const [y, m, d] = cursor.split('-').map(Number);
    const t = new Date(Date.UTC(y, m - 1, d + 1));
    cursor = t.toISOString().slice(0, 10);
    if (isBusinessDay(cursor, holidays)) n += 1;
  }
  return sign * n;
}

/** «23 nov». */
export function formatShort(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? '');
  return m ? `${Number(m[3])} ${MONTHS_SHORT[Number(m[2]) - 1]}` : '';
}

/** Primer día hábil posterior a `iso`. */
export function nextBusinessDay(iso, holidays = new Set()) {
  const [y, m, d] = iso.split('-').map(Number);
  const t = new Date(Date.UTC(y, m - 1, d));
  do { t.setUTCDate(t.getUTCDate() + 1); } while (!isBusinessDay(t.toISOString().slice(0, 10), holidays));
  return t.toISOString().slice(0, 10);
}

/** R18: un mensaje por fecha ya escrita que no cumple; '' si está bien o aún no se puede juzgar. */
export function validateDates({ first, second, due }, today, holidays = new Set()) {
  const out = { first: '', second: '', due: '' };
  if (first) out.first = first <= today ? 'Debe ser posterior a hoy' : (isBusinessDay(first, holidays) ? '' : 'Elige un día hábil');
  if (second) {
    if (first && second <= first) out.second = 'Debe ser posterior al primer aviso';
    else out.second = isBusinessDay(second, holidays) ? '' : 'Elige un día hábil';
  }
  if (due) {
    if (second && due < second) out.due = 'No puede ser anterior al segundo aviso';
    else out.due = isBusinessDay(due, holidays) ? '' : 'Elige un día hábil';
  }
  return out;
}
export const datesOk = (dates, today, holidays) => Boolean(dates.first && dates.second && dates.due)
  && Object.values(validateDates(dates, today, holidays)).every((m) => !m);

/** Puntos de la línea de tiempo (0-100 %) entre el primer aviso y el vencimiento; null si las fechas aún no sirven. */
export function timelineOf({ first, second, due }) {
  if (!first || !second || !due || !(first < second && second <= due)) return null;
  const t = (iso) => Date.parse(`${iso}T00:00:00Z`);
  const span = Math.max(t(due) - t(first), 1);
  const pos = (iso) => ((t(iso) - t(first)) / span) * 100;
  return [
    { key: 'first', label: `1.er aviso · ${formatShort(first)}`, left: 0 },
    { key: 'second', label: `2.º aviso · ${formatShort(second)}`, left: pos(second) },
    { key: 'due', label: `Vence · ${formatShort(due)}`, left: 100 },
  ];
}

// ------------------------------------------------------------------------------------------------ carpeta
export const isDriveUrl = (url) => /^https:\/\/drive\.google\.com\/.+/.test((url ?? '').trim());

// ------------------------------------------------------------------------------------------------ pasos
/** ¿Cada paso está completo? Cada uno solo se muestra cuando los anteriores lo están (aparición progresiva). */
export function stepsDone(form, { today, holidays, templates = [] }) {
  const own = [
    form.teams.length > 0,
    Boolean(form.indicatorId) && form.mdvIds.length > 0,
    recipientsOf(form.recipients, 'to').length > 0,
    datesOk(form, today, holidays) && isDriveUrl(form.drive),
    Boolean(form.templateId) && templates.some((t) => t.id === form.templateId) && form.note.length <= NOTE_MAX,
  ];
  // Acumulativo: un paso solo cuenta como completo si lo están todos los anteriores (la plantilla viene elegida de entrada).
  return own.map((ok, i) => ok && own.slice(0, i).every(Boolean));
}
/** Cuántos pasos se muestran: el primero siempre, y uno más por cada paso anterior completo. */
export function visibleCount(done) {
  const firstOpen = done.indexOf(false);
  return firstOpen === -1 ? done.length : firstOpen + 1;
}
export const progressOf = (done) => Math.round((done.filter(Boolean).length / done.length) * 100);

/** Cuerpo de `POST /api/v1/reminders`. */
export function buildPayload(form, sendNow = false) {
  return {
    teams: form.teams, indicator_id: form.indicatorId, mdv_ids: form.mdvIds,
    to: recipientsOf(form.recipients, 'to'), cc: recipientsOf(form.recipients, 'cc'),
    first_on: form.first, second_on: form.second, due_on: form.due, drive_url: form.drive.trim(),
    template_id: form.templateId, note: form.note.trim(), send_now: sendNow,
  };
}

/** Códigos del servidor → mensaje y paso donde corregirlo. */
export const FORM_ERRORS = {
  indicator_not_found: ['indicator', 'El indicador ya no está disponible. Elige otro.'],
  mdv_required: ['indicator', 'Elige al menos un medio de verificación.'],
  mdv_taken: ['indicator', 'Un medio de verificación ya está en otro recordatorio activo.'],
  mdv_not_in_indicator: ['indicator', 'Un medio elegido no pertenece al indicador.'],
  recipients_required: ['recipients', 'Agrega al menos un destinatario en «Para».'],
  too_many_recipients: ['recipients', `Hay demasiados destinatarios (máximo ${MAX_RECIPIENTS}).`],
  invalid_email: ['recipients', 'Hay un correo que no es válido.'],
  first_not_after_today: ['dates', 'El primer aviso debe ser posterior a hoy.'],
  second_not_after_first: ['dates', 'El segundo aviso debe ser posterior al primero.'],
  due_before_second: ['dates', 'El vencimiento no puede ser anterior al segundo aviso.'],
  first_not_business_day: ['dates', 'El primer aviso debe caer en día hábil.'],
  second_not_business_day: ['dates', 'El segundo aviso debe caer en día hábil.'],
  due_not_business_day: ['dates', 'El vencimiento debe caer en día hábil.'],
  invalid_drive_url: ['dates', 'La carpeta debe ser un enlace de drive.google.com.'],
  template_invalid: ['mail', 'Elige una plantilla de aviso activa.'],
  note_too_long: ['mail', `El comentario admite hasta ${NOTE_MAX} caracteres.`],
};
