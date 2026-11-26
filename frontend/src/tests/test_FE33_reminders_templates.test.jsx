/**
 * test_FE33_reminders_templates.test.jsx — ADR-022, S5e: pantalla «Plantillas» del administrador (lista por tipo,
 * editor de bloques, vista previa y guardado). La API es la del backend, simulada con axios.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import axios from 'axios';
import TemplatesPage from '@/components/reminders/TemplatesPage';
import RequireAccess from '@/components/RequireAccess';
import {
  addBlock, buildTemplatePayload, duplicateOf, insertVariable, isDirty, moveBlock, newDraft, removeBlock, toDraft, toggleDefault, unknownVariables, validateDraft,
} from '@/lib/templateForm';

vi.mock('axios');
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));
import { toast } from 'sonner';

const STD = { id: 't1', kind: 'aviso', name: 'Estándar', default: true, active: true, subject: '{instrumento} - {indicador}',
  blocks: [{ type: 'texto', value: 'Plazo: {plazo}' }, { type: 'medios', value: '' }, { type: 'nota', value: '' }, { type: 'boton', value: 'Entregar' }] };
const BREVE = { id: 't2', kind: 'aviso', name: 'Breve', default: false, active: false, subject: '{indicador}',
  blocks: [{ type: 'medios', value: '' }, { type: 'boton', value: 'Entregar' }] };
const RECH = { id: 't3', kind: 'rechazo', name: 'Rechazo estándar', default: true, active: true, subject: 'Rechazada: {indicador}',
  blocks: [{ type: 'medios', value: '' }, { type: 'nota', value: '' }, { type: 'boton', value: 'Corregir' }] };

const mockApi = (list = [STD, BREVE, RECH]) => axios.get.mockImplementation(() => Promise.resolve({ data: list }));
const renderPage = () => render(<MemoryRouter initialEntries={['/recordatorios/plantillas']}><Routes>
  <Route path="/recordatorios/plantillas" element={<TemplatesPage />} /></Routes></MemoryRouter>);

beforeEach(() => { vi.resetAllMocks(); });

describe('FE33: lógica pura', () => {
  it('FE33-A: valida como el servidor (nombre, asunto, variables, medios y botón obligatorios)', () => {
    expect(validateDraft(toDraft(STD)).ok).toBe(true);
    const d = toDraft(STD);
    expect(validateDraft({ ...d, name: '  ' }).errors.name).toBeTruthy();
    expect(validateDraft({ ...d, subject: 'a\nb' }).errors.subject).toBeTruthy();
    expect(validateDraft({ ...d, subject: '{destinatario}' }).errors.variable).toContain('destinatario');
    expect(validateDraft({ ...d, blocks: d.blocks.filter((b) => b.type !== 'medios') }).errors.medios).toBeTruthy();
    expect(validateDraft({ ...d, blocks: d.blocks.filter((b) => b.type !== 'boton') }).errors.boton).toBeTruthy();
    expect(validateDraft({ ...d, blocks: [{ type: 'texto', value: ' ' }, ...d.blocks] }).errors['block-0']).toBeTruthy();
    expect(unknownVariables('{plazo} {x} {dias_habiles}')).toEqual(['x']);
  });

  it('FE33-B: sin bloque de comentario solo advierte (R27) y no impide guardar', () => {
    const d = toDraft(BREVE);
    const r = validateDraft(d);
    expect(r.ok).toBe(true);
    expect(r.warnings).toEqual(['no_note_block']);
    expect(validateDraft(toDraft(STD)).warnings).toEqual([]);
  });

  it('FE33-C: bloques: agregar, mover, quitar y límite de 20', () => {
    let b = [{ type: 'medios', value: '' }];
    b = addBlock(b, 'boton');
    expect(b[1]).toEqual({ type: 'boton', value: 'Entregar' });
    expect(moveBlock(b, 1, -1).map((x) => x.type)).toEqual(['boton', 'medios']);
    expect(moveBlock(b, 0, -1)).toBe(b);
    expect(removeBlock(b, 0).map((x) => x.type)).toEqual(['boton']);
    expect(addBlock(Array.from({ length: 20 }, () => ({ type: 'medios', value: '' })), 'texto')).toHaveLength(20);
  });

  it('FE33-D: insertar variable va al texto activo, al primero o al asunto', () => {
    const d = toDraft(STD);
    expect(insertVariable(d, 'plazo', 0).blocks[0].value).toBe('Plazo: {plazo}{plazo}');
    expect(insertVariable(d, 'indicador', 2).blocks[0].value).toBe('Plazo: {plazo}{indicador}');
    expect(insertVariable(toDraft(BREVE), 'plazo', 0).subject).toBe('{indicador}{plazo}');
  });

  it('FE33-E: cambios sin guardar, duplicar, payload y predeterminada', () => {
    const d = toDraft(STD);
    expect(isDirty(d, STD)).toBe(false);
    expect(isDirty({ ...d, name: 'Otro' }, STD)).toBe(true);
    expect(isDirty(newDraft('aviso'), null)).toBe(true);
    const copy = duplicateOf(d);
    expect(copy).toMatchObject({ id: null, name: 'Estándar (copia)', default: false });
    expect(buildTemplatePayload({ ...d, name: ' X ' }).blocks[1]).toEqual({ type: 'medios', value: '' });
    expect(toggleDefault({ ...toDraft(BREVE) })).toMatchObject({ default: true, active: true });
  });
});

describe('FE33: pantalla', () => {
  it('FE33-F: lista por tipo, marca la predeterminada y muestra el editor y la vista previa', async () => {
    mockApi();
    renderPage();
    expect(await screen.findByRole('heading', { name: 'Plantillas de correo' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Estándar/ })).toHaveAttribute('aria-current', 'true');
    expect(screen.getByRole('img', { name: 'Predeterminada' })).toBeInTheDocument();
    expect(screen.getByRole('img', { name: 'Inactiva' })).toBeInTheDocument();
    expect(screen.queryByText('Rechazo estándar')).toBeNull();
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Estándar');
    expect(screen.getByRole('complementary', { name: 'Vista previa del correo' })).toHaveTextContent('CDC - Inducción de manera oportuna');
    await userEvent.click(screen.getByRole('tab', { name: 'Rechazos' }));
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Rechazo estándar');
    expect(screen.queryByRole('button', { name: /Breve/ })).toBeNull();
  });

  it('FE33-G: advierte cuando falta el comentario y la vista previa sigue el texto', async () => {
    mockApi();
    renderPage();
    await screen.findByLabelText('Nombre de la plantilla');
    expect(screen.queryByText(/no llegará en el correo/)).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: /Breve/ }));
    expect(screen.getByText(/no llegará en el correo/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Estándar/ }));
    await userEvent.clear(screen.getByLabelText('Texto del botón 4'));
    await userEvent.type(screen.getByLabelText('Texto del botón 4'), 'Subir archivo');
    expect(screen.getByRole('complementary', { name: 'Vista previa del correo' })).toHaveTextContent('Subir archivo');
  });

  it('FE33-H: guardar solo se habilita con cambios válidos y envía el PUT', async () => {
    mockApi();
    axios.put.mockResolvedValue({ data: { template: { ...STD, name: 'Formal' }, warnings: [] } });
    renderPage();
    const name = await screen.findByLabelText('Nombre de la plantilla');
    const save = screen.getByRole('button', { name: 'Guardar' });
    expect(save).toBeDisabled();
    await userEvent.clear(name);
    expect(save).toBeDisabled();
    await userEvent.type(name, 'Formal');
    expect(save).toBeEnabled();
    await userEvent.click(save);
    await waitFor(() => expect(axios.put).toHaveBeenCalled());
    const [url, body] = axios.put.mock.calls[0];
    expect(url).toBe('/api/v1/reminders/templates/t1');
    expect(body).toMatchObject({ kind: 'aviso', name: 'Formal', default: true, active: true });
    expect(body.blocks[1]).toEqual({ type: 'medios', value: '' });
    expect(toast.success).toHaveBeenCalledWith('Plantilla guardada');
  });

  it('FE33-I: nueva plantilla hace POST y el error del servidor se muestra sin perder el borrador', async () => {
    mockApi();
    axios.post.mockRejectedValueOnce({ response: { status: 409, data: { detail: { code: 'name_taken', message: 'Ya existe uno con ese nombre' } } } });
    renderPage();
    await screen.findByLabelText('Nombre de la plantilla');
    await userEvent.click(screen.getByRole('button', { name: 'Nueva plantilla' }));
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Nueva plantilla');
    await userEvent.click(screen.getByRole('button', { name: 'Guardar' }));
    expect(await screen.findByText('Ya existe uno con ese nombre')).toBeInTheDocument();
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Nueva plantilla');
    expect(axios.post.mock.calls[0][0]).toBe('/api/v1/reminders/templates');
  });

  it('FE33-J: la predeterminada no se desactiva ni se quita; cambiar con cambios pide confirmar', async () => {
    mockApi();
    renderPage();
    await screen.findByLabelText('Nombre de la plantilla');
    expect(screen.getByRole('switch', { name: 'Activa' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Predeterminada' })).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Nombre de la plantilla'), 'x');
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    await userEvent.click(screen.getByRole('button', { name: /Breve/ }));
    expect(confirm).toHaveBeenCalled();
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Estándarx');
    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole('button', { name: /Breve/ }));
    expect(screen.getByLabelText('Nombre de la plantilla')).toHaveValue('Breve');
    confirm.mockRestore();
  });

  it('FE33-K: solo el administrador de la plataforma entra', () => {
    const user = (role) => ({ access: [{ platform_id: 'recordatorios', role, capabilities: role === 'admin' ? ['read', 'write', 'manage'] : ['read', 'write'] }] });
    const tree = (u) => render(<MemoryRouter initialEntries={['/p']}><Routes>
      <Route element={<RequireAccess currentUser={u} platform="recordatorios" roles={['admin']} />}><Route path="/p" element={<p>Pantalla</p>} /></Route></Routes></MemoryRouter>);
    const a = tree(user('editor'));
    expect(screen.queryByText('Pantalla')).toBeNull();
    a.unmount();
    tree(user('admin'));
    expect(screen.getByText('Pantalla')).toBeInTheDocument();
    expect(within(document.body).queryByText(/no tiene acceso/i)).toBeNull();
  });
});
