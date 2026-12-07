/**
 * test_FE29_reminders_delivery.test.jsx — ADR-022, S5b: pantalla «Marcar entrega» (enlace del correo) y acceso
 * a la plataforma `recordatorios` desde Usuarios. La API es la del backend, simulada con axios.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import DeliveryPage from '@/components/reminders/DeliveryPage';
import { deliveryItems, isMarkable } from '@/lib/reminders';
import { permissionChips } from '@/lib/format';

vi.mock('axios');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
import { toast } from 'sonner';

const item = (id, status, extra = {}) => ({ delivery_id: `d-${id}`, mdv_id: `m-${id}`, text: `Medio ${id}`, status, observation: '', ...extra });
const reminder = (items, extra = {}) => ({
  id: 'r1', instrument: 'CDC', teams: [{ slug: 'gp', name: 'Gestión de personas' }], indicator_name: 'Inducción oportuna', status: 'alert',
  days_left: 4, due_on: '2026-12-18', drive_url: 'https://drive.google.com/drive/folders/x', note: '', cancelled: false, to: ['a@slepllanquihue.cl'], cc: [],
  items, ...extra,
});
const ITEMS = [item(1, 'pending'), item(2, 'rejected', { observation: 'Falta la firma de la jefatura.' }), item(3, 'under_review'), item(4, 'approved')];

const renderPage = () => render(<MemoryRouter initialEntries={['/recordatorios/r1']}><Routes><Route path="/recordatorios/:id" element={<DeliveryPage />} /></Routes></MemoryRouter>);
const apiError = (status, code) => Object.assign(new Error(code), { response: { status, data: { detail: { code, message: 'x' } } } });

beforeEach(() => { vi.resetAllMocks(); });

describe('FE29: lógica pura', () => {
  it('FE29-A: solo pendiente y rechazado se pueden marcar; rechazados primero, resueltos al final', () => {
    expect(ITEMS.map(isMarkable)).toEqual([true, true, false, false]);
    expect(deliveryItems(reminder(ITEMS)).map((i) => i.status)).toEqual(['rejected', 'pending', 'under_review', 'approved']);
  });
});

describe('FE29: pantalla de entrega', () => {
  it('FE29-B: muestra el indicador, el plazo, la observación del rechazo y casillas solo donde se puede marcar', async () => {
    axios.get.mockResolvedValue({ data: reminder(ITEMS) });
    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'Inducción oportuna' })).toBeInTheDocument();
    expect(screen.getByText('Vence en 4 d. hábiles')).toBeInTheDocument();
    expect(screen.getByText(/Falta la firma de la jefatura/)).toBeInTheDocument();
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    expect(screen.getByRole('link', { name: /Carpeta de Drive/ })).toHaveAttribute('rel', 'noopener noreferrer');
    expect(screen.getByRole('img', { name: /2 de 4 medios entregados/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Marcar entregado/ })).toBeDisabled();
  });

  it('FE29-C: marca lo elegido, confirma «Entrega registrada» y recarga', async () => {
    const after = reminder([item(1, 'under_review'), ...ITEMS.slice(1)]);
    axios.get.mockResolvedValueOnce({ data: reminder(ITEMS) }).mockResolvedValue({ data: after });
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [] } });
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Medio 1' }));
    const send = screen.getByRole('button', { name: /Marcar entregado/ });
    expect(send).toBeEnabled();
    await userEvent.click(send);
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/mark', { delivery_ids: ['d-1'] });
    expect(await screen.findByText('Entrega registrada')).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole('checkbox')).toHaveLength(1));
  });

  it('FE29-D: si algunos medios no se pudieron marcar, avisa el motivo sin ocultar lo que sí pasó', async () => {
    axios.get.mockResolvedValue({ data: reminder(ITEMS) });
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [{ delivery_id: 'd-2', code: 'invalid_transition' }] } });
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Medio 1' }));
    await userEvent.click(screen.getByRole('checkbox', { name: /^Medio 2/ }));
    await userEvent.click(screen.getByRole('button', { name: /Marcar entregado/ }));
    await waitFor(() => expect(toast.warning).toHaveBeenCalledWith(expect.stringContaining('1 medio no se pudo marcar')));
    expect(await screen.findByText('Entrega registrada')).toBeInTheDocument();
  });

  it('FE29-E: un recordatorio ajeno o inexistente (404) no revela nada', async () => {
    axios.get.mockRejectedValue(apiError(404, 'not_found'));
    renderPage();
    expect(await screen.findByText('No encontramos este recordatorio')).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it('FE29-F: cancelado se avisa y no deja marcar', async () => {
    axios.get.mockResolvedValue({ data: reminder(ITEMS, { cancelled: true, status: 'cancelled' }) });
    renderPage();
    expect(await screen.findByText(/fue cancelado/)).toBeInTheDocument();
    screen.getAllByRole('checkbox').forEach((c) => expect(c).toBeDisabled());
    expect(screen.queryByRole('button', { name: /Marcar entregado/ })).toBeNull();
  });

  it('FE29-G: un nombre larguísimo y una carpeta que no es de Drive no rompen ni se enlazan', async () => {
    const long = 'x'.repeat(180);
    axios.get.mockResolvedValue({ data: reminder([item(1, 'pending', { text: long })], { drive_url: 'javascript:alert(1)' }) });
    renderPage();
    expect(await screen.findByText(long)).toHaveClass('break-words');
    expect(screen.queryByRole('link', { name: /Carpeta de Drive/ })).toBeNull();
  });

  it('FE29-H: sin medios pendientes no hay botón y se ve lo ya entregado', async () => {
    axios.get.mockResolvedValue({ data: reminder([item(3, 'under_review'), item(4, 'approved')], { status: 'review' }) });
    renderPage();
    expect(await screen.findByText('Por revisar')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Marcar entregado/ })).toBeNull();
  });
});

describe('FE29: quién entregó (R43)', () => {
  const two = (extra = {}) => reminder(ITEMS, { to: ['a@slepllanquihue.cl'], cc: ['b@slepllanquihue.cl'], ...extra });

  it('FE29-J: con varios destinatarios se puede indicar quién entregó y viaja en el envío', async () => {
    axios.get.mockResolvedValue({ data: two() });
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [] } });
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Medio 1' }));
    await userEvent.selectOptions(screen.getByLabelText('Entregado por'), 'b@slepllanquihue.cl');
    await userEvent.click(screen.getByRole('button', { name: /Marcar entregado/ }));
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/mark', { delivery_ids: ['d-1'], delivered_by: 'b@slepllanquihue.cl' });
  });

  it('FE29-K: por defecto no se envía `delivered_by` (lo asume el servidor) y con un solo destinatario no hay selector', async () => {
    axios.get.mockResolvedValue({ data: reminder(ITEMS) });
    axios.post.mockResolvedValue({ data: { done: ['d-1'], failed: [] } });
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Medio 1' }));
    expect(screen.queryByLabelText('Entregado por')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Marcar entregado/ }));
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/mark', { delivery_ids: ['d-1'] });
  });

  it('FE29-L: si el servidor rechaza a la persona indicada, se explica', async () => {
    axios.get.mockResolvedValue({ data: two() });
    axios.post.mockRejectedValue(apiError(422, 'invalid_deliverer'));
    renderPage();
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Medio 1' }));
    await userEvent.click(screen.getByRole('button', { name: /Marcar entregado/ }));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(expect.stringContaining('debe ser destinataria')));
  });
});

describe('FE29: acceso desde Usuarios', () => {
  it('FE29-I: el chip de permisos nombra la plataforma «Recordatorios»', () => {
    const chips = permissionChips([{ platform_id: 'recordatorios', role: 'editor' }, { platform_id: 'datos', role: 'viewer' }]);
    expect(chips.map((c) => c.label)).toEqual(['Datos · Viewer', 'Recordatorios · Editor']);
  });
});
