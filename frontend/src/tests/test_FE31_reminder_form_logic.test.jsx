/**
 * test_FE31_reminder_form_logic.test.jsx — ADR-022, S5d: lógica pura del formulario «Nuevo recordatorio»
 * (`lib/reminderForm.js`): correos, fechas hábiles, pasos progresivos y carga útil. Los componentes: test_FE32_*.
 */
import { describe, it, expect } from 'vitest';
import {
  EMPTY_FORM, MAX_RECIPIENTS, addMany, addRecipient, buildPayload, datesOk, externalEmails, flipKind, formatShort, isBusinessDay, isDriveUrl,
  isValidEmail, nextBusinessDay, progressOf, recipientsOf, removeRecipient, stepsDone, timelineOf, todayInSantiago, validateDates, visibleCount,
} from '@/lib/reminderForm';

const HOL = new Set(['2026-12-08']);          // feriado un martes
const TODAY = '2026-11-26';                    // jueves

describe('FE31: correos', () => {
  it('FE31-A: valida, normaliza y no repite sin distinguir mayúsculas', () => {
    expect([isValidEmail('a@slep.cl'), isValidEmail('sin-arroba'), isValidEmail('a@b'), isValidEmail(' A@Slep.cl ')]).toEqual([true, false, false, true]);
    let r = addRecipient([], { email: ' Ana@Slep.cl ', name: 'Ana' });
    expect(r.list).toEqual([{ email: 'ana@slep.cl', name: 'Ana', kind: 'to' }]);
    expect(addRecipient(r.list, { email: 'ANA@slep.cl' }).reason).toBe('duplicate');
    expect(addRecipient(r.list, { email: 'xx' }).reason).toBe('invalid');
  });

  it('FE31-B: tope de destinatarios, grupos y cambio entre Para y CC', () => {
    const many = addMany([], Array.from({ length: MAX_RECIPIENTS + 5 }, (_, i) => `p${i}@slep.cl`));
    expect(many.added).toBe(MAX_RECIPIENTS);
    expect(addRecipient(many.list, { email: 'otro@slep.cl' }).reason).toBe('full');
    const two = addMany([], ['a@slep.cl', 'b@slep.cl', 'a@slep.cl']);
    expect(two.added).toBe(2);
    const flipped = flipKind(two.list, 'b@slep.cl');
    expect([recipientsOf(flipped, 'to'), recipientsOf(flipped, 'cc')]).toEqual([['a@slep.cl'], ['b@slep.cl']]);
    expect(removeRecipient(flipped, 'a@slep.cl')).toHaveLength(1);
  });

  it('FE31-C: marca los correos de otro dominio y no avisa si no se conocen los dominios', () => {
    const list = [{ email: 'a@slepllanquihue.cl' }, { email: 'x@gmail.com' }];
    expect(externalEmails(list, ['slepllanquihue.cl'])).toEqual(['x@gmail.com']);
    expect(externalEmails(list, [])).toEqual([]);
  });
});

describe('FE31: fechas hábiles', () => {
  it('FE31-D: día hábil = lunes a viernes sin feriado; hoy en Santiago y siguiente día hábil', () => {
    expect([isBusinessDay('2026-11-27', HOL), isBusinessDay('2026-11-28', HOL), isBusinessDay('2026-11-29', HOL), isBusinessDay('2026-12-08', HOL), isBusinessDay('x', HOL)])
      .toEqual([true, false, false, false, false]);
    expect(nextBusinessDay('2026-11-27')).toBe('2026-11-30');                // viernes → lunes
    expect(nextBusinessDay('2026-12-07', HOL)).toBe('2026-12-09');           // salta el feriado
    expect(todayInSantiago(new Date('2026-11-27T01:30:00Z'))).toBe('2026-11-26');   // 22:30 del jueves en Santiago
    expect(formatShort('2026-11-03')).toBe('3 nov');
  });

  it('FE31-E: replica R18 — posterior a hoy, orden entre avisos y día hábil, un mensaje por fecha', () => {
    expect(validateDates({ first: '2026-11-26', second: '', due: '' }, TODAY, HOL).first).toBe('Debe ser posterior a hoy');
    expect(validateDates({ first: '2026-11-28', second: '', due: '' }, TODAY, HOL).first).toBe('Elige un día hábil');
    const v = validateDates({ first: '2026-11-30', second: '2026-11-30', due: '2026-11-27' }, TODAY, HOL);
    expect(v.second).toBe('Debe ser posterior al primer aviso');
    expect(v.due).toMatch(/anterior al segundo/);
    expect(validateDates({ first: '2026-11-30', second: '2026-12-03', due: '2026-12-18' }, TODAY, HOL)).toEqual({ first: '', second: '', due: '' });
    expect(datesOk({ first: '2026-11-30', second: '2026-12-03', due: '2026-12-18' }, TODAY, HOL)).toBe(true);
    expect(datesOk({ first: '2026-11-30', second: '', due: '2026-12-18' }, TODAY, HOL)).toBe(false);
    expect(validateDates({ first: '', second: '', due: '' }, TODAY, HOL)).toEqual({ first: '', second: '', due: '' });
  });

  it('FE31-F: la línea de tiempo solo existe con fechas coherentes y posiciona el segundo aviso', () => {
    expect(timelineOf({ first: '2026-11-30', second: '', due: '2026-12-18' })).toBeNull();
    expect(timelineOf({ first: '2026-12-03', second: '2026-11-30', due: '2026-12-18' })).toBeNull();
    const t = timelineOf({ first: '2026-11-30', second: '2026-12-09', due: '2026-12-18' });
    expect(t.map((p) => p.left)).toEqual([0, 50, 100]);
    expect(t[0].label).toBe('1.er aviso · 30 nov');
  });

  it('FE31-G: la carpeta debe ser de Drive', () => {
    expect([isDriveUrl('https://drive.google.com/drive/folders/x'), isDriveUrl('http://drive.google.com/x'), isDriveUrl('https://evil.com/drive.google.com/x'), isDriveUrl('')])
      .toEqual([true, false, false, false]);
  });
});

describe('FE31: pasos progresivos y carga útil', () => {
  const ctx = { today: TODAY, holidays: HOL, templates: [{ id: 't1' }] };
  const full = { ...EMPTY_FORM, teams: ['gp'], indicatorId: 'i1', mdvIds: ['m1'], recipients: [{ email: 'a@slep.cl', kind: 'to' }, { email: 'b@slep.cl', kind: 'cc' }],
    first: '2026-11-30', second: '2026-12-03', due: '2026-12-18', drive: 'https://drive.google.com/drive/folders/x', templateId: 't1', note: '  Revisar  ' };

  it('FE31-H: cada paso aparece cuando el anterior está completo y el avance se calcula de ahí', () => {
    expect(stepsDone(EMPTY_FORM, ctx)).toEqual([false, false, false, false, false]);
    expect(visibleCount(stepsDone(EMPTY_FORM, ctx))).toBe(1);
    const d2 = stepsDone({ ...EMPTY_FORM, teams: ['gp'] }, ctx);
    expect([visibleCount(d2), progressOf(d2)]).toEqual([2, 20]);
    expect(visibleCount(stepsDone(full, ctx))).toBe(5);
    expect(progressOf(stepsDone(full, ctx))).toBe(100);
  });

  it('FE31-I: un indicador sin medios, destinatarios solo en CC o una carpeta ajena dejan el paso incompleto', () => {
    expect(stepsDone({ ...full, mdvIds: [] }, ctx)[1]).toBe(false);
    expect(stepsDone({ ...full, recipients: [{ email: 'b@slep.cl', kind: 'cc' }] }, ctx)[2]).toBe(false);
    expect(stepsDone({ ...full, drive: 'https://otro.com/x' }, ctx)[3]).toBe(false);
    expect(stepsDone({ ...full, templateId: 'zzz' }, ctx)[4]).toBe(false);
    expect(stepsDone({ ...full, teams: [] }, ctx)).toEqual([false, false, false, false, false]);           // acumulativo: sin equipo, nada cuenta
  });

  it('FE31-J: arma el cuerpo de creación con Para y CC separados y el comentario sin espacios sobrantes', () => {
    expect(buildPayload(full, true)).toEqual({
      teams: ['gp'], indicator_id: 'i1', mdv_ids: ['m1'], to: ['a@slep.cl'], cc: ['b@slep.cl'], first_on: '2026-11-30', second_on: '2026-12-03',
      due_on: '2026-12-18', drive_url: 'https://drive.google.com/drive/folders/x', template_id: 't1', note: 'Revisar', send_now: true,
    });
  });
});
