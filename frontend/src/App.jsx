import React, { useState, useEffect } from 'react';
import { Routes, Route, Navigate, useSearchParams } from 'react-router-dom';
import { safeRedirect } from '@/lib/redirect';
import axios from 'axios';

import Login from './components/Login';
import TableroMatricula from './components/TableroMatricula';
import Directory from './components/Directory';
import FichaEstablecimiento from './components/FichaEstablecimiento';
import EditFicha from './components/EditFicha';
import AppLayout from './components/AppLayout';
import ProtectedRoute from './components/ProtectedRoute';
import NotFound from './components/NotFound';
import RequireAccess from './components/RequireAccess';
import SetPassword from './components/SetPassword';
import UsersPage from './components/users/UsersPage';
import AccessGrantsPage from './components/access/AccessGrantsPage';
import PortalPage from './components/portal/PortalPage';
import NewReminderPage from '@/components/reminders/NewReminderPage';
import RejectPage from '@/components/reminders/RejectPage';
import TemplatesPage from '@/components/reminders/TemplatesPage';
import DeliveryPage from '@/components/reminders/DeliveryPage';
import RemindersPage from './components/reminders/RemindersPage';
import { Toaster } from '@/components/ui/sonner';

/**
 * App — FE-05
 * Solo gestiona estado de autenticación (isAuthenticated, currentUser, checkingAuth).
 * La navegación entre vistas la maneja React Router — ya no hay estado de navegación
 * en memoria ni hacks de recarga basados en temporizadores.
 */
/**
 * /login: sin sesión muestra el ingreso; con sesión vuelve al destino pedido (`?from=`, el enlace que se abrió
 * antes de ingresar) y solo si no hay uno va al inicio. Así, al iniciar sesión el estado se actualiza en App y esta
 * ruta lleva al enlace original aunque la navegación del login se haya adelantado a la verificación de la sesión.
 */
function LoginRoute({ isAuthenticated, onLoginSuccess }) {
  const [params] = useSearchParams();
  return isAuthenticated
    ? <Navigate to={safeRedirect(params.get('from'))} replace />
    : <Login onLoginSuccess={onLoginSuccess} />;
}

export default function App() {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [checkingAuth, setCheckingAuth]       = useState(true);
  const [currentUser, setCurrentUser]         = useState(null);

  // La sesión vive en una cookie HttpOnly (ADR-016): el navegador la envía solo y ningún script la lee.
  // Al cargar se pregunta quién es el usuario; un 401 significa «sin sesión». Se registra el interceptor 401.
  useEffect(() => {
    // Purga el token que versiones anteriores dejaron en localStorage (ya no se usa, y no debe quedar ahí).
    try { localStorage.removeItem('token'); } catch { /* sin almacenamiento: nada que purgar */ }
    fetchCurrentUser();

    const interceptor = axios.interceptors.response.use(
      response => response,
      error => {
        if (error.response?.status === 401) handleLogout();
        return Promise.reject(error);
      }
    );

    return () => axios.interceptors.response.eject(interceptor);
  }, []);

  const fetchCurrentUser = async () => {
    try {
      const { data } = await axios.get('/api/auth/me');
      setCurrentUser(data);
      setIsAuthenticated(true);
    } catch {
      handleLogout();
    } finally {
      setCheckingAuth(false);
    }
  };

  const handleLoginSuccess = () => fetchCurrentUser();

  // El cierre en el servidor (revocar y borrar la cookie) lo hace AppLayout con POST /api/auth/logout.
  const handleLogout = () => {
    setIsAuthenticated(false);
    setCurrentUser(null);
  };

  return (
    <>
    <Toaster richColors closeButton position="top-right" />
    <Routes>
      {/* Ruta pública */}
      <Route
        path="/login"
        element={<LoginRoute isAuthenticated={isAuthenticated} onLoginSuccess={handleLoginSuccess} />}
      />

      {/* Pública: a ella llega el enlace del correo de invitación o de restablecimiento (el token va en el fragmento) */}
      <Route path="/definir-contrasena" element={<SetPassword />} />

      {/* Rutas protegidas — ProtectedRoute actúa como layout guard */}
      <Route
        element={
          <ProtectedRoute
            isAuthenticated={isAuthenticated}
            checkingAuth={checkingAuth}
          />
        }
      >
        {/* AppLayout contiene Sidebar + <Outlet /> */}
        <Route
          element={
            <AppLayout
              currentUser={currentUser}
              onLogout={handleLogout}
            />
          }
        >
          <Route index element={<Navigate to="/tableros/matricula" replace />} />

          {/* Tableros: el acceso directo es Matrícula; /tableros/:tablero queda para el portal. */}
          <Route path="/tableros"                           element={<Navigate to="/tableros/matricula" replace />} />
          <Route path="/tableros/matricula"                 element={<TableroMatricula />} />
          {/* Ruta anterior del panel: se conserva para los enlaces y marcadores existentes. */}
          <Route path="/dashboard"                          element={<Navigate to="/tableros/matricula" replace />} />
          <Route path="/establecimientos"                   element={<Directory />} />
          <Route path="/establecimientos/:rbd"              element={<FichaEstablecimiento currentUser={currentUser} />} />

          {/* Portal: cualquier cuenta con lectura en `datos`; qué recursos ve cada una lo decide el backend (ADR-021). */}
          <Route element={<RequireAccess currentUser={currentUser} platform="datos" capability="read" />}>
            <Route path="/portal" element={<PortalPage currentUser={currentUser} />} />
          </Route>

          {/* Recordatorios (ADR-022): plataforma restringida, solo con un rol concedido desde Usuarios. Ser destinatario
              no la requiere: el enlace del correo lleva a la pantalla de entrega, que decide por el correo. */}
          <Route element={<RequireAccess currentUser={currentUser} platform="recordatorios" roles={['admin', 'editor', 'viewer']}
            message="Tu cuenta no tiene acceso al seguimiento de recordatorios. Si lo necesitas, solicítalo a un administrador." />}>
            <Route path="/recordatorios" element={<RemindersPage currentUser={currentUser} />} />
          </Route>
          {/* Nuevo recordatorio: del editor (capacidad `write`); el servidor la vuelve a exigir. */}
          <Route element={<RequireAccess currentUser={currentUser} platform="recordatorios" capability="write"
            message="Tu cuenta no puede crear recordatorios. Si lo necesitas, solicítalo a un administrador." />}>
            <Route path="/recordatorios/nuevo" element={<NewReminderPage />} />
          </Route>
          {/* Rechazar es del editor: exige la capacidad `write` en la plataforma (el servidor la vuelve a exigir). */}
          <Route element={<RequireAccess currentUser={currentUser} platform="recordatorios" capability="write"
            message="Tu cuenta no puede rechazar entregas. Si lo necesitas, solicítalo a un administrador." />}>
            <Route path="/recordatorios/:id/rechazar" element={<RejectPage />} />
          </Route>

          {/* Plantillas de correo: solo el administrador de la plataforma (el servidor exige `manage_templates`). */}
          <Route element={<RequireAccess currentUser={currentUser} platform="recordatorios" roles={['admin']}
            message="Solo un administrador de recordatorios puede gestionar las plantillas." />}>
            <Route path="/recordatorios/plantillas" element={<TemplatesPage />} />
          </Route>

          {/* Pantalla del enlace del correo: sin rol en la plataforma; el servidor decide por el correo (R03/R04). */}
          <Route path="/recordatorios/:id" element={<DeliveryPage />} />

          {/* Editar exige la capacidad `write` en `datos`; el backend la vuelve a exigir en cada PUT. */}
          <Route element={<RequireAccess currentUser={currentUser} platform="datos" capability="write"
            message="Tu cuenta puede ver la ficha, pero no editarla. Si lo necesitas, solicítalo a un administrador." />}>
            <Route path="/establecimientos/:rbd/editar"     element={<EditFicha />} />
          </Route>

          {/* Configuración: solo el admin global (iam/admin). El backend vuelve a verificarlo. */}
          <Route element={<RequireAccess currentUser={currentUser} platform="iam" roles={['admin']} />}>
            <Route path="/configuracion" element={<Navigate to="/configuracion/usuarios" replace />} />
            <Route path="/configuracion/usuarios" element={<UsersPage currentUser={currentUser} />} />
            <Route path="/configuracion/accesos" element={<AccessGrantsPage />} />
          </Route>
        </Route>
      </Route>

      {/* 404 para cualquier ruta no definida */}
      <Route path="*" element={<NotFound />} />
    </Routes>
    </>
  );
}
