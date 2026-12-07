/**
 * test_FE35_login_returns_to_link.test.jsx — quien llega desde el enlace de un correo (p. ej. /recordatorios/:id) sin
 * sesión inicia sesión y vuelve a ESE enlace, no al inicio. Con la App real y el servidor simulado.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import axios from 'axios';
import { safeRedirect } from '@/lib/redirect';

vi.mock('axios');
vi.mock('@/components/reminders/DeliveryPage', () => ({ default: () => <p>PANTALLA DE ENTREGA</p> }));
vi.mock('@/components/AppLayout', async () => {
  const { Outlet } = await import('react-router-dom');
  return { default: () => <Outlet /> };
});
import App from '@/App';

const USER = { username: 'ana', email: 'ana@slepllanquihue.cl', access: [] };
let session;

beforeEach(() => {
  vi.resetAllMocks();
  session = false;
  axios.interceptors = { response: { use: vi.fn(() => 1), eject: vi.fn() } };
  axios.get.mockImplementation((url) => {
    if (url === '/api/auth/me') return session ? Promise.resolve({ data: USER }) : Promise.reject({ response: { status: 401 } });
    if (url === '/api/auth/config') return Promise.resolve({ data: {} });
    return Promise.resolve({ data: [] });
  });
  axios.post.mockImplementation((url) => { if (url === '/api/auth/login') { session = true; return Promise.resolve({ data: {} }); } return Promise.resolve({ data: {} }); });
});

const renderAt = (path) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);

describe('FE35: volver al enlace después de iniciar sesión', () => {
  it('FE35-A: desde el enlace del recordatorio, tras ingresar con contraseña vuelve a la pantalla de entrega', async () => {
    renderAt('/recordatorios/6600000000000000000000a1');
    await userEvent.type(await screen.findByLabelText(/usuario/i), 'ana');
    await userEvent.type(screen.getByLabelText(/contraseña/i), 'una-contrasena-larga-de-prueba');
    await userEvent.click(screen.getByRole('button', { name: /ingresar|iniciar|entrar/i }));
    expect(await screen.findByText('PANTALLA DE ENTREGA')).toBeInTheDocument();
  });

  it('FE35-B: si ya hay sesión y se abre /login?from=…, también va al destino pedido', async () => {
    session = true;
    renderAt('/login?from=%2Frecordatorios%2F6600000000000000000000a1');
    expect(await screen.findByText('PANTALLA DE ENTREGA')).toBeInTheDocument();
  });

  it('FE35-C: sin destino pedido sigue yendo al inicio (/dashboard)', async () => {
    session = true;
    renderAt('/login');
    await waitFor(() => expect(screen.queryByLabelText(/usuario/i)).toBeNull());
    expect(screen.queryByText('PANTALLA DE ENTREGA')).toBeNull();
  });
});

describe('FE35: destino seguro', () => {
  it('FE35-D: solo se acepta una ruta interna', () => {
    expect(safeRedirect('/recordatorios/abc?x=1')).toBe('/recordatorios/abc?x=1');
    for (const bad of ['//evil.com', 'https://evil.com', '/\\evil.com', 'javascript:alert(1)', '', null, undefined, '/login', '/login?from=/x']) {
      expect(safeRedirect(bad)).toBe('/dashboard');
    }
  });
});
