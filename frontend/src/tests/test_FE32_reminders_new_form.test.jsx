/**
 * test_FE32_reminders_new_form.test.jsx — ADR-022, S5d: pantalla «Nuevo recordatorio» (formulario progresivo).
 * La API es la del backend, simulada con axios; la lógica pura está en test_FE31_*.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import NewReminderPage from '@/components/reminders/NewReminderPage';
import RemindersPage from '@/components/reminders/RemindersPage';

vi.mock('axios');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
import { toast } from 'sonner';

const TEAMS = [{ slug: 'gp', name: 'Gestión de personas', indicators: 2 }, { slug: 'daf', name: 'DAF', indicators: 1 }];
const INDICATORS = [
  { id: 'i1', name: 'Inducción oportuna', instrument: 'CDC', team_slugs: ['gp'], mdvs: [{ id: 'm1', text: 'Informe de avance', held: false }, { id: 'm2', text: 'Informe final', held: false }, { id: 'm3', text: 'Listado', held: true }] },
  { id: 'i2', name: 'Plan de capacitación', instrument: 'PMG', team_slugs: ['gp'], mdvs: [{ id: 'm4', text: 'Plan', held: false }] },
  { id: 'i3', name: 'Todo tomado', instrument: 'CDC', team_slugs: ['gp'], mdvs: [{ id: 'm5', text: 'Único', held: true }] },
];
const TEMPLATES = [
  { id: 't1', name: 'Estándar', kind: 'aviso', default: true, subject: '{instrumento} - {indicador}', blocks: [{ type: 'texto', value: 'Estimados(as):' }, { type: 'medios' }, { type: 'nota' }, { type: 'boton', value: 'Entregar' }] },
  { id: 't2', name: 'Breve', kind: 'aviso', default: false, subject: 'Aviso', blocks: [{ type: 'medios' }] },
];
const ctx = (admin = false) => ({ role: admin ? 'admin' : 'editor', actions: admin ? ['view_panel', 'manage_templates'] : ['view_panel'], email_domains: ['slepllanquihue.cl'] });

const mockApi = ({ admin = false, groups = [] } = {}) => axios.get.mockImplementation((url, opts) => {
  if (url.endsWith('/context')) return Promise.resolve({ data: ctx(admin) });
  if (url.endsWith('/catalog/summary')) return Promise.resolve({ data: { teams: TEAMS, instruments: [] } });
  if (url.endsWith('/catalog/indicators')) return Promise.resolve({ data: INDICATORS });
  if (url.endsWith('/holidays')) return Promise.resolve({ data: [] });
  if (url.endsWith('/templates')) return Promise.resolve({ data: TEMPLATES });
  if (url.endsWith('/groups')) return Promise.resolve({ data: groups });
  if (url.endsWith('/directory')) return Promise.resolve({ data: [{ email: 'ana@slepllanquihue.cl', name: 'Ana Pérez' }] });
  return Promise.resolve({ data: [] });
});
const renderPage = () => render(<MemoryRouter initialEntries={['/recordatorios/nuevo']}><Routes>
  <Route path="/recordatorios/nuevo" element={<NewReminderPage />} /><Route path="/recordatorios" element={<p>Seguimiento</p>} /></Routes></MemoryRouter>);

const step = (n) => document.getElementById(`step-${n}-title`).closest('section');
const visible = (n) => !step(n).hasAttribute('inert');

/** Completa los pasos 1-3 con datos válidos. */
async function fillUntilDates(user) {
  await user.click(await screen.findByRole('button', { name: /Gestión de personas/ }));
  await user.click(await screen.findByRole('radio', { name: /Inducción oportuna/ }));
  await user.type(screen.getByLabelText('Agregar destinatario'), 'jefa@slepllanquihue.cl{Enter}');
}
const fillDates = async (user) => {
  const d = (id, v) => { const el = document.getElementById(id); return user.clear(el).then(() => user.type(el, v)); };
  await d('date-first', '2099-01-05'); await d('date-second', '2099-01-12'); await d('date-due', '2099-01-20');
  await user.type(screen.getByLabelText('Carpeta de Drive'), 'https://drive.google.com/drive/folders/abc');
};

beforeEach(() => { vi.resetAllMocks(); });
afterEach(() => { vi.useRealTimers(); });

describe('FE32: formulario progresivo', () => {
  it('FE32-A: solo el primer paso está disponible y cada uno aparece al completar el anterior', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();
    await screen.findByRole('heading', { level: 1, name: 'Nuevo recordatorio' });
    expect([1, 2, 3, 4, 5].map(visible)).toEqual([true, false, false, false, false]);
    await user.click(screen.getByRole('button', { name: /Gestión de personas/ }));
    await waitFor(() => expect(visible(2)).toBe(true));
    expect(visible(3)).toBe(false);
    expect(screen.getByRole('progressbar', { name: 'Progreso del recordatorio' })).toHaveAttribute('aria-valuenow', '20');
  });

  it('FE32-B: pide los indicadores del equipo elegido, marca los medios ocupados y deja sin elegir los indicadores sin medios libres', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole('button', { name: /Gestión de personas/ }));
    await screen.findByRole('radio', { name: /Inducción oportuna/ });
    expect(axios.get).toHaveBeenCalledWith('/api/v1/reminders/catalog/indicators', expect.objectContaining({ params: { teams: ['gp'] } }));
    expect(screen.getByRole('radio', { name: /Todo tomado/ })).toBeDisabled();
    await user.click(screen.getByRole('radio', { name: /Inducción oportuna/ }));
    expect(screen.getByRole('checkbox', { name: /Informe de avance/ })).toBeChecked();
    expect(screen.getByRole('checkbox', { name: /Listado/ })).toBeDisabled();           // «En recordatorio»
    expect(screen.getByText('2/2')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'PMG' }));                       // filtro por instrumento
    expect(screen.queryByRole('radio', { name: /Inducción oportuna/ })).toBeNull();
    expect(screen.getByRole('radio', { name: /Plan de capacitación/ })).toBeInTheDocument();
  });

  it('FE32-C: agrega destinatarios por correo, alterna Para/CC, avisa de otro dominio y no repite', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    const list = screen.getByRole('list', { name: 'Destinatarios' });
    expect(within(list).getByText('jefa@slepllanquihue.cl')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Agregar destinatario'), 'JEFA@slepllanquihue.cl{Enter}');
    expect(screen.getByText('Ese correo ya está en la lista.')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Agregar destinatario'), 'ext@gmail.com{Enter}');
    expect(await screen.findByText(/ext@gmail.com recibirá el correo, pero no podrá marcar entregas/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Cambiar entre Para y CC: ext@gmail.com/ }));
    expect(screen.getByRole('button', { name: /ext@gmail.com. Ahora en CC/ })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Quitar ext@gmail.com' }));
    expect(within(list).queryByText('ext@gmail.com')).toBeNull();
  });

  it('FE32-D: sugiere personas del directorio con espera y las agrega', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await user.type(screen.getByLabelText('Agregar destinatario'), 'ana');
    await user.click(await screen.findByRole('button', { name: /Ana Pérez/ }));
    expect(within(screen.getByRole('list', { name: 'Destinatarios' })).getByText('ana@slepllanquihue.cl')).toBeInTheDocument();
  });

  it('FE32-E: las fechas fuera de regla se explican junto al campo y la carpeta debe ser de Drive', async () => {
    mockApi();
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await waitFor(() => expect(visible(4)).toBe(true));
    const first = document.getElementById('date-first');
    await user.type(first, '2020-01-06');
    expect(await screen.findByText('Debe ser posterior a hoy')).toBeInTheDocument();
    expect(first).toHaveAttribute('aria-invalid', 'true');
    await user.clear(first); await user.type(first, '2099-01-10');                      // sábado
    expect(await screen.findByText('Elige un día hábil')).toBeInTheDocument();
    await user.type(screen.getByLabelText('Carpeta de Drive'), 'https://otro.com/x');
    expect(screen.getByText('Debe ser un enlace de drive.google.com.')).toBeInTheDocument();
  });

  it('FE32-F: con todo completo se habilitan los botones, la vista previa muestra el correo y se crea', async () => {
    mockApi();
    axios.post.mockResolvedValue({ data: { reminder: { id: 'r9' }, warnings: [] } });
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await waitFor(() => expect(visible(4)).toBe(true));
    await fillDates(user);
    await waitFor(() => expect(visible(5)).toBe(true));
    await user.type(screen.getByLabelText('Comentario adicional'), 'Revisar anexo');
    const preview = screen.getByRole('complementary', { name: 'Vista previa del correo' });
    expect(preview).toHaveTextContent('CDC - Inducción oportuna');
    expect(preview).toHaveTextContent('Informe de avance');
    expect(preview).toHaveTextContent('Revisar anexo');
    expect(preview).toHaveTextContent('jefa@slepllanquihue.cl');
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '100');
    await user.click(screen.getByRole('button', { name: 'Crear recordatorio' }));
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders', {
      teams: ['gp'], indicator_id: 'i1', mdv_ids: ['m1', 'm2'], to: ['jefa@slepllanquihue.cl'], cc: [], first_on: '2099-01-05', second_on: '2099-01-12', due_on: '2099-01-20',
      drive_url: 'https://drive.google.com/drive/folders/abc', template_id: 't1', note: 'Revisar anexo', send_now: false });
    expect(await screen.findByText('Seguimiento')).toBeInTheDocument();
    expect(toast.success).toHaveBeenCalled();
  });

  it('FE32-G: «Crear y enviar ahora» envía send_now y, si el correo falla, avisa que el recordatorio quedó creado', async () => {
    mockApi();
    axios.post.mockResolvedValue({ data: { reminder: { id: 'r9' }, warnings: [], notice: { ok: false, failed: true } } });
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await waitFor(() => expect(visible(4)).toBe(true));
    await fillDates(user);
    await waitFor(() => expect(visible(5)).toBe(true));
    await user.click(screen.getByRole('button', { name: 'Crear y enviar ahora' }));
    expect(axios.post.mock.calls[0][1].send_now).toBe(true);
    await waitFor(() => expect(toast.warning).toHaveBeenCalledWith(expect.stringContaining('el correo no salió')));
  });

  it('FE32-H: un error del servidor se muestra en el paso y el formulario no se pierde', async () => {
    mockApi();
    axios.post.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 409, data: { detail: { code: 'mdv_taken', message: 'x' } } } }));
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await waitFor(() => expect(visible(4)).toBe(true));
    await fillDates(user);
    await waitFor(() => expect(visible(5)).toBe(true));
    await user.click(screen.getByRole('button', { name: 'Crear recordatorio' }));
    expect(await screen.findByRole('alert', { name: '' })).toBeDefined();
    expect(await screen.findByText(/ya está en otro recordatorio activo/)).toBeInTheDocument();
    expect(screen.queryByText('Seguimiento')).toBeNull();
    expect(screen.getByRole('button', { name: 'Crear recordatorio' })).toBeEnabled();
  });

  it('FE32-I: una plantilla sin bloque de comentario lo advierte y solo el admin ve el enlace a plantillas', async () => {
    mockApi({ admin: false });
    const user = userEvent.setup();
    const { unmount } = renderPage();
    await fillUntilDates(user);
    await waitFor(() => expect(visible(4)).toBe(true));
    await fillDates(user);
    await waitFor(() => expect(visible(5)).toBe(true));
    expect(screen.queryByRole('link', { name: 'Gestionar plantillas' })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Breve' }));
    expect(await screen.findByText(/no tiene bloque de comentario/)).toBeInTheDocument();
    unmount();
    mockApi({ admin: true });
    const second = userEvent.setup();
    renderPage();
    await fillUntilDates(second);
    await waitFor(() => expect(visible(4)).toBe(true));
    await fillDates(second);
    await waitFor(() => expect(visible(5)).toBe(true));
    expect(screen.getByRole('link', { name: 'Gestionar plantillas' })).toHaveAttribute('href', '/recordatorios/plantillas');
  });

  it('FE32-J: guarda la selección como grupo', async () => {
    mockApi();
    axios.post.mockResolvedValue({ data: { id: 'g1', name: 'Mi grupo', emails: ['a@slepllanquihue.cl', 'b@slepllanquihue.cl'] } });
    const user = userEvent.setup();
    renderPage();
    await fillUntilDates(user);
    await user.type(screen.getByLabelText('Agregar destinatario'), 'b@slepllanquihue.cl{Enter}');
    await user.type(screen.getByLabelText('Guardar selección como grupo'), 'Mi grupo{Enter}');
    expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/groups', { name: 'Mi grupo', emails: ['jefa@slepllanquihue.cl', 'b@slepllanquihue.cl'] });
    expect(await screen.findByRole('button', { name: /Mi grupo/ })).toBeInTheDocument();
  });

  it('FE32-K: si los datos no cargan se ofrece reintentar', async () => {
    axios.get.mockRejectedValue(Object.assign(new Error('x'), { response: { status: 500, data: { detail: 'Caído' } } }));
    renderPage();
    expect(await screen.findByRole('button', { name: 'Reintentar' })).toBeInTheDocument();
  });
});

describe('FE32: acceso desde el seguimiento', () => {
  const editor = { access: [{ platform_id: 'recordatorios', role: 'editor', capabilities: ['read', 'write'] }] };
  const viewer = { access: [{ platform_id: 'recordatorios', role: 'viewer', capabilities: ['read'] }] };
  const REM = { id: 'r1', instrument: 'CDC', teams: [{ slug: 'gp', name: 'GP' }], indicator_name: 'X', status: 'pending', days_left: 9, due_on: '2026-12-18', to: [], cc: [], items: [], cancelled: false, last_notice_on: null };

  it.each([[editor, true], [viewer, false]])('FE32-L: el botón «Nuevo recordatorio» solo lo ve quien puede escribir', async (user, shown) => {
    axios.get.mockResolvedValue({ data: [REM] });
    render(<MemoryRouter><RemindersPage currentUser={user} /></MemoryRouter>);
    await screen.findByRole('heading', { level: 1, name: 'Recordatorios' });
    expect(Boolean(screen.queryByRole('link', { name: /Nuevo recordatorio/ }))).toBe(shown);
  });

  it('FE32-M: sin recordatorios, el editor puede crear el primero desde el estado vacío', async () => {
    axios.get.mockResolvedValue({ data: [] });
    render(<MemoryRouter><RemindersPage currentUser={editor} /></MemoryRouter>);
    expect(await screen.findByRole('link', { name: /Nuevo recordatorio/ })).toHaveAttribute('href', '/recordatorios/nuevo');
  });
});
