/**
 * api.js — cliente API único de las pantallas de gestión de usuarios (ADR-008).
 *
 * Usa el `axios` global a propósito: así hereda su interceptor de 401. La sesión es una cookie
 * HttpOnly que el navegador envía sola (ADR-016): este módulo no crea otra instancia ni toca credenciales.
 * Todas las rutas son relativas (`/api/...`): el proxy de Vite o el de Nginx las resuelve.
 * Los componentes antiguos siguen llamando a `axios` directo (D19); no se migran aquí.
 */
import axios from 'axios';

const data = (response) => response.data;

export const usersApi = {
  list: (params, signal) => axios.get('/api/users', { params, signal }).then(data),
  get: (id) => axios.get(`/api/users/${id}`).then(data),
  create: (body) => axios.post('/api/users', body).then(data),
  update: (id, body) => axios.patch(`/api/users/${id}`, body).then(data),
  disable: (id) => axios.post(`/api/users/${id}/disable`).then(data),
  enable: (id) => axios.post(`/api/users/${id}/enable`).then(data),
  grantAccess: (id, platformId, role) => axios.put(`/api/users/${id}/access/${platformId}`, { role }).then(data),
  revokeAccess: (id, platformId) => axios.delete(`/api/users/${id}/access/${platformId}`).then(data),
};

/** Rutas públicas de autenticación (sin sesión): política de contraseñas y canje del enlace del correo. */
export const authApi = {
  passwordPolicy: () => axios.get('/api/auth/password-policy').then(data),
  /** 204 sin cuerpo. 400 `invalid_or_expired_link`, 422 con las infracciones, 429 por exceso de intentos. */
  setPassword: (token, password) => axios.post('/api/auth/set-password', { token, password }).then(() => undefined),
};

export const unitsApi = {
  list: (params) => axios.get('/api/units', { params }).then(data),
  tree: () => axios.get('/api/units/tree').then(data),
};

export const platformsApi = {
  list: () => axios.get('/api/platforms').then(data),
};

export const establishmentsApi = {
  /** Directorio completo (78 registros, sin campos sensibles) para resolver rbd → nombre. */
  all: () => axios.get('/api/establishments', { params: { page_size: 200 } }).then((r) => r.data.items),
};

export const analyticsApi = {
  /** Matrícula por establecimiento y año (ADR-018): el tablero calcula filtros y comparaciones. */
  enrollment: (signal) => axios.get('/api/analytics/enrollment', { signal }).then(data),
};

/**
 * Normaliza un error de axios al formato que usan los formularios.
 *   - 409 del backend:   detail = {code, message, field}
 *   - 422 del service:   detail = [{field, code, message}]
 *   - 422 de Pydantic:   detail = [{loc: ['body', 'email'], msg, type}]
 *   - 403 / 404 / red:   mensaje genérico
 * Devuelve {status, message, fields: {campo: mensaje}}.
 */
export function parseApiError(error) {
  const status = error?.response?.status ?? 0;
  const detail = error?.response?.data?.detail;
  const fields = {};
  let message = '';

  if (status === 0) {
    message = 'No se pudo conectar con el servidor. Revisa tu conexión e inténtalo de nuevo.';
  } else if (status === 403) {
    message = 'No tienes permiso para realizar esta acción.';
  } else if (status === 404) {
    message = typeof detail === 'string' ? detail : 'No se encontró el recurso solicitado.';
  } else if (Array.isArray(detail)) {
    for (const item of detail) {
      const field = item.field ?? (Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : null);
      const text = item.message ?? item.msg ?? 'Valor no válido';
      if (field && field !== '_' && typeof field === 'string') {
        if (!fields[field]) fields[field] = text;
      } else if (!message) {
        message = text;
      }
    }
    if (!message && Object.keys(fields).length === 0) message = 'Los datos enviados no son válidos.';
  } else if (detail && typeof detail === 'object') {
    message = detail.message ?? 'No se pudo completar la acción.';
    if (detail.field) fields[detail.field] = message;
  } else if (typeof detail === 'string') {
    message = detail;
  } else {
    message = 'Ocurrió un error inesperado.';
  }
  return { status, message, fields, code: detail && !Array.isArray(detail) && typeof detail === 'object' ? detail.code : undefined };
}

/** Bóveda de credenciales de un establecimiento (ADR-021). Solo `reveal` devuelve la contraseña. */
export const vaultApi = {
  list: (rbd) => axios.get(`/api/v1/establishments/${rbd}/vault`).then(data),
  create: (rbd, body) => axios.post(`/api/v1/establishments/${rbd}/vault`, body).then(data),
  update: (rbd, id, body) => axios.put(`/api/v1/establishments/${rbd}/vault/${id}`, body).then(data),
  remove: (rbd, id) => axios.delete(`/api/v1/establishments/${rbd}/vault/${id}`).then(() => undefined),
  reveal: (rbd, id) => axios.post(`/api/v1/establishments/${rbd}/vault/${id}/reveal`).then((r) => r.data.password),
};

/** Portal de recursos (ADR-021): temas de dos niveles y recursos con visibilidad `org` / `restricted`. */
export const portalApi = {
  topics: () => axios.get('/api/v1/portal/topics').then(data),
  createTopic: (body) => axios.post('/api/v1/portal/topics', body).then(data),
  resources: () => axios.get('/api/v1/portal/resources').then(data),
  createResource: (body) => axios.post('/api/v1/portal/resources', body).then(data),
  updateResource: (id, body) => axios.put(`/api/v1/portal/resources/${id}`, body).then(data),
  removeResource: (id) => axios.delete(`/api/v1/portal/resources/${id}`).then(() => undefined),
  /** Carátula: los bytes llegan como Blob (la sesión va en la cabecera, un <img> directo no la enviaría). */
  cover: (id) => axios.get(`/api/v1/portal/resources/${id}/cover`, { responseType: 'blob' }).then(data),
  setCover: (id, blob) => axios.put(`/api/v1/portal/resources/${id}/cover`, blob, { headers: { 'Content-Type': blob.type } }).then(data),
  removeCover: (id) => axios.delete(`/api/v1/portal/resources/${id}/cover`).then(data),
};

/** Concesiones por recurso (ADR-021): solo `iam/admin`. */
export const grantsApi = {
  list: (params) => axios.get(`/api/v1/access/grants`, { params }).then(data),
  create: (body) => axios.post(`/api/v1/access/grants`, body).then(data),
  revoke: (id) => axios.delete(`/api/v1/access/grants/${id}`).then(() => undefined),
};

/**
 * Recordatorios de medios de verificación (ADR-022). Las rutas del panel piden rol en `recordatorios`; `mine`, el
 * detalle y `mark` piden solo sesión (la regla es ser destinatario). Los errores de negocio traen `detail.code`.
 */
export const remindersApi = {
  context: () => axios.get('/api/v1/reminders/context').then(data),
  list: (params, signal) => axios.get('/api/v1/reminders', { params, signal }).then(data),
  mine: () => axios.get('/api/v1/reminders/mine').then(data),
  get: (id) => axios.get(`/api/v1/reminders/${id}`).then(data),
  mark: (id, deliveryIds, deliveredBy) => axios.post(`/api/v1/reminders/${id}/mark`,
    { delivery_ids: deliveryIds, ...(deliveredBy ? { delivered_by: deliveredBy } : {}) }).then(data),
  catalog: () => axios.get('/api/v1/reminders/catalog/summary').then(data),
  indicators: (teams) => axios.get('/api/v1/reminders/catalog/indicators', { params: { teams }, paramsSerializer: { indexes: null } }).then(data),
  directory: (q, signal) => axios.get('/api/v1/reminders/directory', { params: { q }, signal }).then(data),
  groups: () => axios.get('/api/v1/reminders/groups').then(data),
  createGroup: (name, emails) => axios.post('/api/v1/reminders/groups', { name, emails }).then(data),
  holidays: () => axios.get('/api/v1/reminders/holidays').then(data),
  create: (body) => axios.post('/api/v1/reminders', body).then(data),
  templates: (kind) => axios.get('/api/v1/reminders/templates', { params: { kind } }).then(data),
  createTemplate: (body) => axios.post('/api/v1/reminders/templates', body).then(data),
  updateTemplate: (id, body) => axios.put(`/api/v1/reminders/templates/${id}`, body).then(data),
  reject: (id, deliveryIds, observation, templateId) => axios.post(`/api/v1/reminders/${id}/reject`,
    { delivery_ids: deliveryIds, observation, template_id: templateId || null }).then(data),
  approve: (id, deliveryIds) => axios.post(`/api/v1/reminders/${id}/approve`, { delivery_ids: deliveryIds }).then(data),
  reopen: (id, deliveryIds) => axios.post(`/api/v1/reminders/${id}/reopen`, { delivery_ids: deliveryIds }).then(data),
  notices: (id) => axios.get(`/api/v1/reminders/${id}/notices`).then(data),
  sendNow: (id) => axios.post(`/api/v1/reminders/${id}/send-now`).then(data),
  cancel: (id) => axios.post(`/api/v1/reminders/${id}/cancel`).then(data),
};
