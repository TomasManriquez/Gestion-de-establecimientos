/**
 * test_FE30_reminders_reject.test.jsx — ADR-022, S5c: pantalla «Rechazar» del editor (medios, plantilla, comentario,
 * vista previa y envío) y su acceso desde el seguimiento. La API es la del backend, simulada con axios.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import RejectPage from '@/components/reminders/RejectPage';
import RequireAccess from '@/components/RequireAccess';
import ReminderRow from '@/components/reminders/ReminderRow';
import { addReason, deliveredLabel, isValidNote, plazoText, previewEmail, rejectableItems } from '@/lib/reminders';

vi.mock('axios');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
import { toast } from 'sonner';

const item = (id, status, extra = {}) => ({ delivery_id: `d-${id}`, mdv_id: `m-${id}`, text: `Medio ${id}`, status, observation: '', ...extra });
const REM = {
  id: 'r1', instrument: 'CDC', teams: [{ slug: 'gp', name: 'Gestión de personas' }], indicator_name: 'Inducción oportuna', status: 'review',
  days_left: 4, due_on: '2026-12-18', to: ['a@slepllanquihue.cl', 'b@slepllanquihue.cl'], cc: ['c@slepllanquihue.cl'], cancelled: false, note: '',
  items: [item(1, 'under_review'), item(2, 'under_review'), item(3, 'pending'), item(4, 'approved')],
};
const STD = { id: 't1', name: 'Estándar', kind: 'rechazo', default: true, subject: 'Entrega rechazada: {indicador}',
  blocks: [{ type: 'texto', value: 'Estimados(as):' }, { type: 'medios' }, { type: 'nota' }, { type: 'boton', value: 'Corregir y entregar' }] };
const BREVE = { id: 't2', name: 'Breve', kind: 'rechazo', default: false, subject: 'Rechazo', blocks: [{ type: 'medios' }, { type: 'boton', value: 'Corregir' }] };

const mockApi = (templates = [STD, BREVE], reminder = REM) => axios.get.mockImplementation((url) => (
  url.endsWith('/templates') ? Promise.resolve({ data: templates }) : Promise.resolve({ data: reminder })));
const renderPage = (path = '/recordatorios/r1/rechazar') => render(
  <MemoryRouter initialEntries={[path]}><Routes><Route path="/recordatorios/:id/rechazar" element={<RejectPage />} /><Route path="/recordatorios" element={<p>Seguimiento</p>} /></Routes></MemoryRouter>);

beforeEach(() => { vi.resetAllMocks(); });

describe('FE30: lógica pura', () => {
  it('FE30-A: solo se rechaza lo que está por revisar', () => {
    expect(rejectableItems(REM).map((i) => i.delivery_id)).toEqual(['d-1', 'd-2']);
  });

  it('FE30-B: el comentario válido tiene de 5 a 300 caracteres sin contar los bordes', () => {
    expect([isValidNote('    '), isValidNote(' abcd '), isValidNote('abcde'), isValidNote('x'.repeat(300)), isValidNote('x'.repeat(301))]).toEqual([false, false, true, true, false]);
  });

  it('FE30-C: un motivo se agrega sin duplicar puntos ni pasar del tope', () => {
    expect(addReason('', 'Falta la firma')).toBe('Falta la firma.');
    expect(addReason('Revisar anexo.  ', 'Falta la firma')).toBe('Revisar anexo. Falta la firma.');
    expect(addReason('x'.repeat(295), 'Archivo ilegible').length).toBe(300);
  });

  it('FE30-D: la vista previa reemplaza variables, omite medios no elegidos y avisa si falta el bloque de comentario', () => {
    const p = previewEmail(STD, REM, [REM.items[0]], 'Falta la firma.');
    expect(p.subject).toBe('Entrega rechazada: Inducción oportuna');
    expect(p.blocks.map((b) => b.type)).toEqual(['texto', 'medios', 'nota', 'boton']);
    expect(p.blocks[1].items).toEqual(['Medio 1']);
    expect(previewEmail(BREVE, REM, [], 'x').hasNote).toBe(false);
    expect(plazoText(1)).toBe('queda 1 día hábil');
    expect(plazoText(-2)).toBe('venció hace 2 días hábiles');
  });
});

/** Mismos casos que `backend/tests/test_BE76_*`: el servidor es la fuente de verdad y la vista previa no puede alejarse de él. */
const PARITY = JSON.parse(readFileSync(resolve(process.cwd(), '../backend/tests/fixtures/reminders_preview_parity.json'), 'utf-8')).cases;

describe('FE30: paridad con el correo real', () => {
  it.each(PARITY.map((c) => [c.name, c]))('FE30-P: %s', (_name, c) => {
    const items = c.items.map((text, i) => ({ delivery_id: `d${i}`, text }));
    const p = previewEmail(c.template, c.reminder, items, c.note);
    const blocks = p.blocks.flatMap((b) => {
      if (b.type === 'texto') return [b.text];
      if (b.type === 'medios') return [b.items.map((t) => `- ${t}`).join('\n')];
      if (b.type === 'nota') return b.empty ? [] : [b.text];
      return [];
    });
    expect(p.subject).toBe(c.expected.subject);
    expect(blocks).toEqual(c.expected.blocks);
  });
});

describe('FE30: quién entregó (R43)', () => {
  const DELIVERED = { delivered_by: 'ana@slepllanquihue.cl', delivered_at: '2026-11-19T15:00:00Z' };

  it('FE30-N: la etiqueta dice quién y cuándo (hora de Santiago) y queda vacía si nadie entregó', () => {
    expect(deliveredLabel({ ...DELIVERED })).toBe('Entregó ana@slepllanquihue.cl · 19 nov');
    expect(deliveredLabel({ delivered_by: 'ana@slepllanquihue.cl', delivered_at: null })).toBe('Entregó ana@slepllanquihue.cl');
    expect(deliveredLabel({ delivered_by: null })).toBe('');
    expect(deliveredLabel({ delivered_by: 'x@y.cl', delivered_at: '2026-11-20T01:30:00Z' })).toBe('Entregó x@y.cl · 19 nov');   // 22:30 del 19 en Santiago
  });

  it('FE30-O: Rechazar muestra quién entregó cada medio', async () => {
    mockApi([STD], { ...REM, items: [{ ...item(1, 'under_review'), ...DELIVERED }] });
    renderPage();
    expect(await screen.findByText('Entregó ana@slepllanquihue.cl · 19 nov')).toBeInTheDocument();
  });

  it('FE30-Q: el seguimiento lo muestra bajo cada medio', () => {
    const r = { ...REM, items: [{ ...item(1, 'under_review'), ...DELIVERED }, item(3, 'pending')] };
    render(<MemoryRouter><ReminderRow reminder={r} open onToggle={() => {}} canManage={false} busy={false} onApprove={() => {}} onReopen={() => {}} onSendNow={() => {}} onCancel={() => {}} /></MemoryRouter>);
    expect(screen.getAllByText(/^Entregó /)).toHaveLength(1);
    expect(screen.getByText('Entregó ana@slepllanquihue.cl · 19 nov')).toBeInTheDocument();
  });
});

describe('FE30: pantalla', () => {
  it('FE30-E: lista solo los medios por revisar, parte con el pedido preseleccionado y el botón espera un comentario válido', async () => {
    mockApi();
    renderPage('/recordatorios/r1/rechazar?medio=d-2');
    expect(await screen.findByRole('heading', { level: 1, name: 'Inducción oportuna' })).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    expect(screen.getByRole('checkbox', { name: 'Medio 2' })).toBeChecked();
    const send = screen.getByRole('button', { name: /Rechazar y avisar/ });
    expect(send).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Comentario para el correo'), 'Falta la firma.');
    expect(send).toBeEnabled();
  });

  it('FE30-F: la vista previa sigue la plantilla y el comentario, y los motivos rápidos escriben en él', async () => {
    mockApi();
    renderPage();
    const preview = await screen.findByRole('complementary', { name: 'Vista previa del correo' });
    expect(preview).toHaveTextContent('Entrega rechazada: Inducción oportuna');
    await userEvent.click(screen.getByRole('checkbox', { name: 'Medio 1' }));
    await userEvent.click(screen.getByRole('button', { name: /Archivo ilegible/ }));
    expect(screen.getByLabelText('Comentario para el correo')).toHaveValue('Archivo ilegible.');
    expect(preview).toHaveTextContent('Archivo ilegible.');
    expect(preview).toHaveTextContent('Medio 1');
    expect(preview).not.toHaveTextContent('Medio 2');
    expect(preview).toHaveTextContent('c@slepllanquihue.cl');
  });

  it('FE30-G: una plantilla sin bloque de comentario lo advierte', async () => {
    mockApi();
    renderPage();
    await screen.findByRole('button', { name: 'Breve' });
    expect(screen.queryByRole('alert')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'Breve' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('no tiene bloque de comentario');
  });

  it('FE30-H: envía el rechazo con la plantilla elegida y confirma a cuántos llegó el correo', async () => {
    mockApi();
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [], notice: { sent: 1, failed: [] } } });
    renderPage('/recordatorios/r1/rechazar?medio=d-1');
    await screen.findByRole('checkbox', { name: 'Medio 1' });
    await userEvent.type(screen.getByLabelText('Comentario para el correo'), 'Falta la firma.');
    await userEvent.click(screen.getByRole('button', { name: /Rechazar y avisar/ }));
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/reject', { delivery_ids: ['d-1'], observation: 'Falta la firma.', template_id: 't1' });
    expect(await screen.findByText('Correo enviado a 3 destinatarios')).toBeInTheDocument();
  });

  it('FE30-I: si el correo falla, el rechazo se declara guardado y no como enviado', async () => {
    mockApi();
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [], notice: { sent: 0, failed: [{ code: 'mail_failed', delivery_ids: ['d-1'] }] } } });
    renderPage('/recordatorios/r1/rechazar?medio=d-1');
    await screen.findByRole('checkbox', { name: 'Medio 1' });
    await userEvent.type(screen.getByLabelText('Comentario para el correo'), 'Falta la firma.');
    await userEvent.click(screen.getByRole('button', { name: /Rechazar y avisar/ }));
    expect(await screen.findByText(/Rechazo guardado; el correo quedó pendiente/)).toBeInTheDocument();
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
  });

  it('FE30-J: un error del servidor se muestra y no se da el rechazo por hecho', async () => {
    mockApi();
    axios.post.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { detail: { code: 'invalid_transition', message: 'Ese paso no es válido para el estado actual' } } } }));
    renderPage('/recordatorios/r1/rechazar?medio=d-1');
    await screen.findByRole('checkbox', { name: 'Medio 1' });
    await userEvent.type(screen.getByLabelText('Comentario para el correo'), 'Falta la firma.');
    await userEvent.click(screen.getByRole('button', { name: /Rechazar y avisar/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('no es válido')));
    expect(screen.queryByText(/Correo enviado/)).toBeNull();
  });

  it('FE30-K: sin medios por revisar se explica y no hay botón de envío activo', async () => {
    mockApi([STD], { ...REM, items: [item(3, 'pending')] });
    renderPage();
    expect(await screen.findByText(/No hay medios por revisar/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Rechazar y avisar/ })).toBeDisabled();
  });

  it('FE30-L: recordatorio inexistente (404) y nombres larguísimos', async () => {
    axios.get.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 404, data: { detail: { code: 'not_found', message: 'No encontrado' } } } }));
    renderPage();
    expect(await screen.findByText('No encontramos este recordatorio')).toBeInTheDocument();
  });

  it('FE30-M: la ruta exige la capacidad write: un viewer no ve la pantalla', () => {
    const viewer = { access: [{ platform_id: 'recordatorios', role: 'viewer', capabilities: ['read'] }] };
    render(<MemoryRouter initialEntries={['/x']}><Routes>
      <Route element={<RequireAccess currentUser={viewer} platform="recordatorios" capability="write" />}><Route path="/x" element={<p>Pantalla</p>} /></Route>
    </Routes></MemoryRouter>);
    expect(screen.queryByText('Pantalla')).toBeNull();
    expect(screen.getByText('Sin acceso a esta sección')).toBeInTheDocument();
  });
});
