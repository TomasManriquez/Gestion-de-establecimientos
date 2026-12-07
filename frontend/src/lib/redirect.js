/**
 * Destino al que vuelve quien inicia sesión (`?from=`, lo deja `ProtectedRoute`). Solo se acepta una ruta interna
 * de la app: nada de otro sitio (`//host`, `https:`, `\`) ni el propio login. Si no sirve, se va al inicio.
 */
export const DEFAULT_LANDING = '/dashboard';

export function safeRedirect(from) {
  if (typeof from !== 'string' || !from.startsWith('/') || from.startsWith('//') || from.includes('\\')) return DEFAULT_LANDING;
  if (from === '/login' || from.startsWith('/login?') || from.startsWith('/login/')) return DEFAULT_LANDING;
  return from;
}
