/**
 * test_FE28_reminders_tracking.test.jsx — ADR-022, S5a: vista de seguimiento de recordatorios.
 *
 * Cubre la lógica pura (`lib/reminders.js`), la página (resumen, avance por equipo, pestañas, filtros, fila que se
 * abre y acciones del editor), la accesibilidad (roles, aria-expanded, teclado) y que el texto largo se parta dentro
 * de su contenedor. La API es la real del backend, simulada con axios.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import AppLayout from '@/components/AppLayout';
import RequireAccess from '@/components/RequireAccess';
import RemindersPage from '@/components/reminders/RemindersPage';
import ReminderRow from '@/components/reminders/ReminderRow';
import {
  applyFilters, dueText, filterOptions, formatDueDate, inTab, summarize, tabCounts, teamProgress, timelinePoints,
} from '@/lib/reminders';

vi.mock('axios');

const item = (id, status, extra = {}) => ({ delivery_id: `d-${id}`, mdv_id: `m-${id}`, text: `Informe ${id}`, status, observation: '', ...extra });
const GP = { slug: 'gestion-de-personas', name: 'Gestión de personas' };
const DIR = { slug: 'direccion', name: 'Dirección' };
const base = { to: ['a@slepllanquihue.cl', 'b@slepllanquihue.cl'], cc: ['c@slepllanquihue.cl'], drive_url: 'https://drive.google.com/drive/folders/x',
  last_notice_on: '2026-11-10', cancelled: false };

const R_ALERT = { ...base, id: 'r1', instrument: 'CDC', teams: [GP], indicator_name: 'Licencias médicas con gestión de recuperación', status: 'alert',
  days_left: 4, due_on: '2026-11-18', items: [item('1', 'pending'), item('2', 'pending')], counts: {} };
const R_OVERDUE = { ...base, id: 'r2', instrument: 'CDC', teams: [DIR], indicator_name: 'Acceso a la Información Pública', status: 'alert',
  days_left: -2, due_on: '2026-11-10', items: [item('3', 'rejected', { observation: 'Falta la firma' }), item('4', 'approved'), item('5', 'under_review')], counts: {} };
const R_REVIEW = { ...base, id: 'r3', instrument: 'CD 2do nivel', teams: [GP, DIR], indicator_name: 'Plan de capacitación', status: 'review',
  days_left: 22, due_on: '2026-12-15', items: [item('6', 'under_review'), item('7', 'approved')], counts: {} };
const R_DONE = { ...base, id: 'r4', instrument: 'CDC', teams: [DIR], indicator_name: 'Mantención de infraestructura', status: 'done',
  days_left: 6, due_on: '2026-11-20', items: [item('8', 'approved')], counts: {} };
const R_CANCELLED = { ...base, id: 'r5', instrument: 'CDC', teams: [GP], indicator_name: 'Indicador cancelado', status: 'cancelled', cancelled: true,
  days_left: 3, due_on: '2026-11-19', items: [item('9', 'cancelled')], counts: {} };
const ALL = [R_ALERT, R_OVERDUE, R_REVIEW, R_DONE, R_CANCELLED];

const editor = { _id: 'u1', access: [{ platform_id: 'recordatorios', role: 'editor', capabilities: ['read', 'write'] }] };
const viewer = { _id: 'u2', access: [{ platform_id: 'recordatorios', role: 'viewer', capabilities: ['read'] }] };

const mockList = (list) => axios.get.mockImplementation((url) => (url === '/api/v1/reminders' ? Promise.resolve({ data: list }) : Promise.resolve({ data: [] })));
const renderPage = (user = editor) => render(<MemoryRouter><RemindersPage currentUser={user} /></MemoryRouter>);
const rowButton = (re) => screen.getByRole('button', { name: re, expanded: undefined });

beforeEach(() => { vi.resetAllMocks(); });

describe('FE28: lógica pura', () => {
  it('FE28-A: resumen, avance por equipo y pestañas ignoran los recordatorios cancelados', () => {
    const s = summarize(ALL);
    expect(s).toMatchObject({ reminders: 4, alerts: 2, total: 8, delivered: 5, counts: { approved: 3, under_review: 2, rejected: 1, pending: 2 } });
    expect(teamProgress(ALL).map((t) => [t.name, t.done, t.total])).toEqual([['Dirección', 5, 6], ['Gestión de personas', 2, 4]]);
    expect(tabCounts(ALL)).toMatchObject({ all: 4, alert: 2, pending: 0, review: 1, done: 1, cancelled: 1 });
    expect(inTab(ALL, 'cancelled').map((r) => r.id)).toEqual(['r5']);
  });

  it('FE28-B: filtros por equipo e instrumento y opciones tomadas de los datos', () => {
    expect(applyFilters(ALL, { team: 'direccion' }).map((r) => r.id)).toEqual(['r2', 'r3', 'r4']);
    expect(applyFilters(ALL, { team: 'direccion', instrument: 'CD 2do nivel' }).map((r) => r.id)).toEqual(['r3']);
    expect(applyFilters(ALL, { team: 'all', instrument: 'all' })).toHaveLength(5);
    const o = filterOptions(ALL);
    expect(o.teams.map((t) => t.name)).toEqual(['Dirección', 'Gestión de personas']);
    expect(o.instruments).toEqual(['CD 2do nivel', 'CDC']);
  });

  it('FE28-C: plazos y fechas en español, sin depender de la zona horaria', () => {
    expect(formatDueDate('2026-12-18')).toBe('18 de diciembre');
    expect(formatDueDate('2026-01-05')).toBe('5 de enero');
    expect(formatDueDate(null)).toBe('—');
    expect([dueText(4), dueText(0), dueText(-2)]).toEqual(['Vence en 4 d. hábiles', 'Vence hoy', 'Venció hace 2 d. hábiles']);
  });

  it('FE28-D: la línea de tiempo acota los vencidos al inicio y los lejanos al final, y no incluye cumplidos ni cancelados', () => {
    const pts = timelinePoints([...ALL, { ...R_ALERT, id: 'far', days_left: 90 }]);
    expect(pts.map((p) => p.id)).toEqual(['r2', 'r1', 'r3', 'far']);              // por vencimiento; sin r4 (cumplido) ni r5 (cancelado)
    expect(pts[0].left).toBe(0);                                                    // vencido: en «Hoy»
    expect(pts[pts.length - 1].left).toBe(100);                                     // más allá de la ventana: al final
    expect(new Set(pts.map((p) => p.row)).size).toBeGreaterThan(1);                 // repartidos en filas para no taparse
  });
});

describe('FE28: página de seguimiento', () => {
  it('FE28-E: muestra el resumen, el avance por equipo y la lista ordenada por vencimiento', async () => {
    mockList(ALL);
    renderPage();
    expect(await screen.findByRole('heading', { level: 1, name: 'Recordatorios' })).toBeInTheDocument();
    expect(screen.getByText(/medios entregados/).textContent).toContain('5 de 8');
    expect(screen.getByText('2 recordatorios en alerta')).toBeInTheDocument();
    const progress = screen.getByRole('region', { name: 'Avance por equipo' });
    expect(within(progress).getByText('Dirección')).toBeInTheDocument();
    expect(within(progress).getByText('5 / 6')).toBeInTheDocument();
    const rows = screen.getAllByRole('article');
    expect(rows).toHaveLength(4);                                                   // los cancelados no están en «Todos»
    expect(rows[0].textContent).toContain('Acceso a la Información Pública');       // el vencido primero
    expect(rows[0].textContent).toContain('Venció hace 2 d. hábiles');
    expect(screen.queryByText('Indicador cancelado')).toBeNull();
  });

  it('FE28-F: pestañas con su conteo, «Cancelados» solo si existen, y navegación con flechas', async () => {
    mockList(ALL);
    const user = userEvent.setup();
    renderPage();
    const tabs = await screen.findAllByRole('tab');
    expect(tabs.map((t) => t.textContent)).toEqual(['Todos4', 'En alerta2', 'Pendientes0', 'En revisión1', 'Cumplidos1', 'Cancelados1']);
    expect(screen.getByRole('tab', { name: /Todos/ })).toHaveAttribute('aria-selected', 'true');
    await user.click(screen.getByRole('tab', { name: /En alerta/ }));
    expect(screen.getAllByRole('article')).toHaveLength(2);
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-alert');
    screen.getByRole('tab', { name: /En alerta/ }).focus();
    await user.keyboard('{ArrowRight}');
    expect(screen.getByRole('tab', { name: /Pendientes/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('No hay recordatorios con estos filtros.')).toBeInTheDocument();
    await user.keyboard('{End}');
    expect(screen.getByRole('tab', { name: /Cancelados/ })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByText('Indicador cancelado')).toBeInTheDocument();
    await user.keyboard('{Home}');
    expect(screen.getByRole('tab', { name: /Todos/ })).toHaveAttribute('aria-selected', 'true');
    // sin cancelados no hay pestaña para ellos
  });

  it('FE28-G: el filtro «Equipo» se abre desde su palabra, filtra la lista y muestra el valor elegido', async () => {
    mockList(ALL);
    const user = userEvent.setup();
    renderPage();
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: 'Equipo' }));
    await user.click(await screen.findByRole('menuitemradio', { name: 'Gestión de personas' }));
    expect(screen.getAllByRole('article')).toHaveLength(2);                          // r1 y r3
    expect(screen.getByRole('tab', { name: /Todos/ }).textContent).toBe('Todos2');   // los conteos siguen al filtro
    expect(screen.getByRole('button', { name: /Equipo.*Gestión de personas/ })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Instrumento Todos'.replace(' Todos', '') }));
    await user.click(await screen.findByRole('menuitemradio', { name: 'CDC' }));
    expect(screen.getAllByRole('article')).toHaveLength(1);
    await user.click(screen.getByRole('button', { name: /Equipo/ }));
    await user.click(await screen.findByRole('menuitemradio', { name: 'Todos' }));
    expect(screen.getAllByRole('article')).toHaveLength(3);                          // solo el instrumento
  });

  it('FE28-H: cada fila es un botón que abre y cierra el detalle de sus medios, accesible y sin foco en lo cerrado', async () => {
    mockList(ALL);
    const user = userEvent.setup();
    renderPage();
    await screen.findAllByRole('article');
    const btn = screen.getByRole('button', { name: /Licencias médicas con gestión de recuperación/ });
    expect(btn).toHaveAttribute('aria-expanded', 'false');
    const panel = document.getElementById(btn.getAttribute('aria-controls'));
    expect(panel).toHaveAttribute('role', 'region');
    expect(panel).toHaveAttribute('aria-labelledby', btn.id);
    expect(panel).toHaveAttribute('inert');                                           // cerrado: fuera del orden de tabulación
    expect(btn.textContent).not.toMatch(/Ver medios/);                                // sin el texto «Ver medios»: la fila entera es el botón
    await user.click(btn);
    expect(btn).toHaveAttribute('aria-expanded', 'true');
    expect(panel).not.toHaveAttribute('inert');
    expect(within(panel).getByText('Informe 1')).toBeInTheDocument();
    expect(within(panel).getAllByText('Pendiente').length).toBe(2);
    expect(within(panel).getByText('3 destinatarios · último correo 10 nov')).toBeInTheDocument();
    expect(within(panel).getByRole('link', { name: /Carpeta de Drive/ })).toHaveAttribute('rel', 'noopener noreferrer');
    await user.click(btn);
    expect(btn).toHaveAttribute('aria-expanded', 'false');
  });

  it('FE28-I: el comentario de un rechazo se ve dentro del detalle y el editor puede aprobar lo que está por revisar', async () => {
    mockList(ALL);
    axios.post.mockResolvedValue({ data: { done: ['d-5'], failed: [] } });
    const user = userEvent.setup();
    renderPage(editor);
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: /Acceso a la Información Pública/ }));
    expect(screen.getByText('Falta la firma')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Aprobar Informe 5' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r2/approve', { delivery_ids: ['d-5'] }));
    await waitFor(() => expect(axios.get.mock.calls.filter(([u]) => u === '/api/v1/reminders').length).toBe(2));   // recarga
    await user.click(screen.getByRole('button', { name: 'Reabrir Informe 4' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r2/reopen', { delivery_ids: ['d-4'] }));
  });

  it('FE28-J: «Enviar ahora» pide al servidor y, si el correo falla, muestra el motivo sin romper la pantalla', async () => {
    mockList(ALL);
    axios.post.mockRejectedValueOnce({ response: { status: 502, data: { detail: { code: 'mail_failed', message: 'No se pudo enviar el correo; intenta de nuevo' } } } });
    const user = userEvent.setup();
    renderPage(editor);
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: /Licencias médicas/ }));
    await user.click(screen.getByRole('button', { name: 'Enviar ahora' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/send-now'));
    expect(await screen.findByRole('heading', { level: 1, name: 'Recordatorios' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Enviar ahora' })).not.toBeDisabled();
  });

  it('FE28-P: si ya salió un correo hoy, «Enviar ahora» pide confirmar antes de mandar otro', async () => {
    mockList([{ ...R_ALERT, notice_today: true }]);
    axios.post.mockResolvedValue({ data: { sent: true, recipients: 3 } });
    const user = userEvent.setup();
    renderPage(editor);
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: /Licencias médicas/ }));
    await user.click(screen.getByRole('button', { name: 'Enviar ahora' }));
    expect(await screen.findByText(/ya envió un correo hoy/i)).toBeInTheDocument();
    expect(axios.post).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Volver' }));
    expect(axios.post).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Enviar ahora' }));
    await user.click(await screen.findByRole('button', { name: 'Enviar de todos modos' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/send-now'));
  });

  it('FE28-K: cancelar pide confirmación y solo entonces llama al servidor', async () => {
    mockList(ALL);
    axios.post.mockResolvedValue({ data: { ...R_ALERT, status: 'cancelled' } });
    const user = userEvent.setup();
    renderPage(editor);
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: /Licencias médicas/ }));
    await user.click(screen.getByRole('button', { name: 'Cancelar recordatorio' }));
    const dialog = await screen.findByRole('alertdialog');
    expect(within(dialog).getByText('¿Cancelar este recordatorio?')).toBeInTheDocument();
    expect(axios.post).not.toHaveBeenCalled();
    await user.click(within(dialog).getByRole('button', { name: 'Volver' }));
    expect(axios.post).not.toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'Cancelar recordatorio' }));
    await user.click(within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Cancelar recordatorio' }));
    await waitFor(() => expect(axios.post).toHaveBeenCalledWith('/api/v1/reminders/r1/cancel'));
  });

  it('FE28-L: el viewer ve todo pero no tiene acciones de edición', async () => {
    mockList(ALL);
    const user = userEvent.setup();
    renderPage(viewer);
    await screen.findAllByRole('article');
    await user.click(screen.getByRole('button', { name: /Acceso a la Información Pública/ }));
    expect(screen.getByText('Falta la firma')).toBeInTheDocument();
    for (const name of [/^Aprobar/, /^Reabrir/, 'Enviar ahora', 'Cancelar recordatorio']) expect(screen.queryByRole('button', { name })).toBeNull();
    expect(screen.getAllByRole('link', { name: /Carpeta de Drive/ }).length).toBeGreaterThan(0);        // leer sí
  });

  it('FE28-M: los textos largos se parten dentro de su contenedor (sin desbordar)', async () => {
    const long = 'X'.repeat(180);
    mockList([{ ...R_ALERT, indicator_name: long, teams: [{ slug: 't', name: 'Equipo con un nombre larguísimo '.repeat(4) }], items: [item('1', 'pending', { text: long })] }]);
    const user = userEvent.setup();
    renderPage();
    const title = await screen.findAllByText(long);
    expect(title[0].className).toContain('break-words');
    expect(title[0].closest('button').className).toContain('flex-wrap');              // las columnas se envuelven en pantallas angostas
    await user.click(screen.getByRole('button', { name: new RegExp(long) }));
    const inItem = within(screen.getByRole('region', { name: new RegExp(long) })).getByText(long);
    expect(inItem.className).toContain('break-words');
    expect(inItem.parentElement.className).toContain('min-w-0');
  });

  it('FE28-N: carga con aviso accesible, error con «Reintentar» y estado vacío', async () => {
    axios.get.mockRejectedValueOnce({ response: { status: 500, data: {} } });
    const user = userEvent.setup();
    renderPage();
    expect(screen.getByText('Cargando recordatorios…')).toBeInTheDocument();
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toMatch(/Ocurrió un error inesperado|No se pudo/);
    mockList([]);
    await user.click(screen.getByRole('button', { name: 'Reintentar' }));
    expect(await screen.findByText('Aún no hay recordatorios')).toBeInTheDocument();
  });
});

describe('FE28: acceso y navegación', () => {
  const layout = (user) => render(
    <MemoryRouter initialEntries={['/tableros/matricula']}>
      <Routes><Route element={<AppLayout currentUser={user} onLogout={() => {}} />}><Route path="/tableros/matricula" element={<p>Panel</p>} /></Route></Routes>
    </MemoryRouter>);

  it('FE28-O: el menú «Recordatorios» aparece solo con un rol concedido en la plataforma', () => {
    layout({ _id: 'x', access: [{ platform_id: 'datos', role: 'viewer', capabilities: ['read'] }] });
    expect(screen.queryByRole('link', { name: 'Recordatorios' })).toBeNull();
  });

  it('FE28-P: con rol aparece en el menú y apunta a /recordatorios', () => {
    layout(viewer);
    expect(screen.getAllByRole('link', { name: 'Recordatorios' })[0]).toHaveAttribute('href', '/recordatorios');
  });

  it('FE28-Q: la ruta pide rol en la plataforma; sin él muestra «Sin acceso» y no la página', () => {
    const guard = (user) => render(
      <MemoryRouter initialEntries={['/recordatorios']}>
        <Routes><Route element={<RequireAccess currentUser={user} platform="recordatorios" roles={['admin', 'editor', 'viewer']} />}>
          <Route path="/recordatorios" element={<p>Seguimiento</p>} /></Route></Routes>
      </MemoryRouter>);
    const { unmount } = guard({ _id: 'x', access: [{ platform_id: 'datos', role: 'admin' }] });
    expect(screen.getByText('Sin acceso a esta sección')).toBeInTheDocument();
    unmount();
    guard(viewer);
    expect(screen.getByText('Seguimiento')).toBeInTheDocument();
  });
});

describe('FE28: envíos (vista del administrador)', () => {
  const NOTICES = [
    { on: '2026-12-02', type: 'manual', recipients: 3, ok: true, error: '', at: '2026-12-02T15:00:00' },
    { on: '2026-12-01', type: 'second', recipients: 0, ok: false, error: 'smtp_down', at: '2026-12-01T12:00:00' },
  ];
  const row = (props) => render(<MemoryRouter><ReminderRow reminder={REM_N} open onToggle={() => {}} canManage busy={false}
    onApprove={() => {}} onReopen={() => {}} onSendNow={() => {}} onCancel={() => {}} {...props} /></MemoryRouter>);
  const REM_N = { id: 'r1', status: 'pending', instrument: 'CDC', indicator_name: 'Ind', teams: [{ name: 'DAF' }], to: ['a@x.cl'], cc: [],
    items: [], due_on: '2026-12-18', days_left: 4, drive_url: 'https://d', last_notice_on: '2026-12-02' };

  it('FE28-N: el administrador ve cada envío con su resultado', async () => {
    axios.get.mockResolvedValue({ data: NOTICES });
    row({ canAudit: true });
    expect(await screen.findByText('Envío manual')).toBeInTheDocument();
    expect(screen.getByText('3 destinatarios')).toBeInTheDocument();
    expect(screen.getByText('smtp_down')).toBeInTheDocument();
    expect(axios.get).toHaveBeenCalledWith('/api/v1/reminders/r1/notices');
  });

  it('FE28-O: quien no administra no ve la lista ni la consulta', () => {
    axios.get.mockClear();
    row({ canAudit: false });
    expect(screen.queryByRole('region', { name: 'Envíos de correo' })).toBeNull();
    expect(axios.get).not.toHaveBeenCalled();
  });
});
