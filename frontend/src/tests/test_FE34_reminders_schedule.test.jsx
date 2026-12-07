/**
 * test_FE34_reminders_schedule.test.jsx — seguimiento: calendario de avisos y destinatarios de cada recordatorio
 * (qué avisos ya salieron, cuándo toca el próximo y a quién llega). Lógica pura + el panel del recordatorio abierto.
 */
import { describe, it, expect } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import ReminderRow from '@/components/reminders/ReminderRow';
import { scheduleSteps, shortDate, todayInSantiago } from '@/lib/reminders';

const REM = {
  id: 'r1', status: 'pending', instrument: 'CDC', indicator_name: 'Inducción', teams: [{ name: 'DAF' }], items: [], counts: {},
  to: ['ana@slepllanquihue.cl', 'b@slepllanquihue.cl'], cc: ['jefa@slepllanquihue.cl'], drive_url: 'https://d',
  first_on: '2026-12-09', second_on: '2026-12-11', final_from: '2026-12-16', due_on: '2026-12-22', days_left: 4, last_notice_on: '2026-12-11',
  sent: { first: '2026-12-09', second: '2026-12-11', final: 0, overdue: 0 },
};
const states = (r, today) => Object.fromEntries(scheduleSteps(r, today).map((s) => [s.key, s.state]));

describe('FE34: lógica pura', () => {
  it('FE34-A: fechas cortas y hoy en Chile', () => {
    expect(shortDate('2026-12-09')).toBe('9 dic');
    expect(shortDate('x')).toBeNull();
    expect(todayInSantiago(new Date('2026-12-10T02:30:00Z'))).toBe('2026-12-09');     // 23:30 en Santiago: aún es el 9
  });

  it('FE34-B: cada paso sale como enviado, hoy, pendiente o sin envío', () => {
    expect(states(REM, '2026-12-14')).toEqual({ first: 'sent', second: 'sent', final: 'upcoming', due: 'upcoming' });
    expect(states(REM, '2026-12-17').final).toBe('today');
    expect(states(REM, '2026-12-22').due).toBe('today');
    expect(states(REM, '2026-12-23')).toMatchObject({ final: 'missed', due: 'missed' });
    const failed = { ...REM, sent: { first: null, second: null, final: 0, overdue: 0 } };
    expect(states(failed, '2026-12-14')).toMatchObject({ first: 'missed', second: 'missed' });         // pasó la fecha y no salió
    expect(states(failed, '2026-12-09').first).toBe('today');
    expect(states({ ...REM, sent: { ...REM.sent, final: 3 } }, '2026-12-23').final).toBe('sent');
  });

  it('FE34-C: la ventana final se muestra como rango y con cuántos salieron', () => {
    const [, , fin, due] = scheduleSteps({ ...REM, sent: { ...REM.sent, final: 2, overdue: 1 } }, '2026-12-23');
    expect(fin).toMatchObject({ date: '16 dic – 22 dic', detail: '2 enviados' });
    expect(due.detail).toBe('1 aviso vencido');
  });
});

describe('FE34: panel del recordatorio', () => {
  const open = (r = REM) => render(<MemoryRouter><ReminderRow reminder={r} open onToggle={() => {}} canManage={false} busy={false}
    onApprove={() => {}} onReopen={() => {}} onSendNow={() => {}} onCancel={() => {}} /></MemoryRouter>);

  it('FE34-D: muestra el calendario de avisos y a quién llega (Para y CC)', () => {
    open();
    const cal = screen.getByRole('list', { name: 'Calendario de avisos' });
    expect(within(cal).getByText('9 dic')).toBeInTheDocument();
    expect(within(cal).getAllByText(/^Enviado/)).toHaveLength(2);
    expect(within(cal).getByText('16 dic – 22 dic')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Destinatarios Para' })).getAllByRole('listitem').map((l) => l.textContent))
      .toEqual(['ana@slepllanquihue.cl', 'b@slepllanquihue.cl']);
    expect(within(screen.getByRole('list', { name: 'Destinatarios CC' })).getByText('jefa@slepllanquihue.cl')).toBeInTheDocument();
    expect(screen.getByText('Último correo 11 dic')).toBeInTheDocument();
  });

  it('FE34-E: con muchos destinatarios se pliegan y se pueden desplegar', async () => {
    const many = Array.from({ length: 9 }, (_, i) => `p${i}@slepllanquihue.cl`);
    open({ ...REM, to: many });
    const para = screen.getByRole('list', { name: 'Destinatarios Para' });
    expect(within(para).getAllByRole('listitem')).toHaveLength(7);                              // 6 + el botón
    await userEvent.click(screen.getByRole('button', { name: '+3 más' }));
    expect(within(para).getByText('p8@slepllanquihue.cl')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ver menos' })).toHaveAttribute('aria-expanded', 'true');
  });

  it('FE34-F: un recordatorio cancelado no muestra el calendario', () => {
    open({ ...REM, status: 'cancelled', cancelled: true });
    expect(screen.queryByRole('list', { name: 'Calendario de avisos' })).toBeNull();
  });
});
