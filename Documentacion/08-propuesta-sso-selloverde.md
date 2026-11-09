# 08 · 🧭 PROPUESTA · Login y validación de acceso de Sello Verde a través de Gestión de Establecimientos

> **Estado: propuesta para decisión del responsable. Nada de esto está implementado.** Concreta el marco de
> `04` §10 (F7) para el caso `selloverde`. Fecha: 2026-10-28.
> **Fuentes leídas:** `Gestion de Establecimientos/Documentacion/04` (§1, §9, §10), `02` §9.5, ADR-009, ADR-015,
> ADR-016; `Sello Verde/backend/src/auth/**`, `database/seed/seed.service.ts`, `frontend/src/lib/api.ts`,
> `frontend/src/hooks/useAuth.ts`, `nginx/sello-verde.conf`, `docker-compose.prod.yml`.
> ⚠️ No se ejecutó ninguno de los dos sistemas; todo se deriva de leer código y documentación.

---

## 1. Punto de partida

| | Gestión de Establecimientos (`datos`) | Sello Verde (`selloverde`) |
|---|---|---|
| Stack | FastAPI + MongoDB + React | NestJS + PostgreSQL + Next.js |
| Dominio web | `datos.slepllanquihue.gob.cl` | `selloverde.slepllanquihue.gob.cl` |
| Login | Google (`id_token` verificado en backend) y contraseña local | Solo correo + contraseña (`AuthService.login`) |
| Quién valida el dominio | Google (consentimiento *Internal*) **y** el backend (`hd`, `ALLOWED_EMAIL_DOMAINS`, `email_verified`) | Nadie |
| Quién da los permisos | `users.access[]` por plataforma, leído del documento en cada request (`require_access`) | Nadie: `rol` viaja en el token y **ningún código lo consulta** (BR-02) |
| Gestión de usuarios | Completa (alta, CSV, invitación, roles, auditoría) | **No existe.** Un único admin sembrado por `SeedService` |
| Sesión | JWT HS256 en cookie `HttpOnly` `slep_session` (ADR-016) | JWT en `localStorage` (`sv_token`), 24 h, sin revocación (BR-06) |
| Secreto | `JWT_SECRET` sin default | `JWT_SECRET` con default embebido (BR-03) |

`selloverde` ya es una plataforma registrada en `platforms` (roles `admin`/`editor`/`viewer`) y el objetivo
declarado en ADR-009 es que ninguna plataforma tenga su propia gestión de usuarios. Falta el puente.

## 2. Propuesta en una línea

**Gestión pasa a ser el proveedor de identidad (IdP) de Sello Verde mediante *authorization code* con PKCE.**
Sello Verde deja de tener contraseñas, usuarios y login propio: redirige a Gestión, recibe un token firmado
con **solo el rol de `selloverde`**, lo verifica con la clave pública y abre su propia sesión corta.

Esto es exactamente el diagrama de `04` §10, con las decisiones que ese marco dejaba abiertas ya cerradas.

### 2.1 Qué no cambia (respuesta a la duda del login con Google)

- **Google sigue entrando solo por Gestión.** El cliente OAuth, la pantalla de consentimiento *Internal*, las
  *authorized JavaScript origins* (`datos.…`) y la validación `hd`/dominio/`email_verified` (`04` §9.6) no se
  tocan. **Sello Verde nunca ve un token de Google** ni necesita su propio cliente OAuth.
- **El dominio no concede acceso a Sello Verde.** Hoy el alta con Google crea `access: [datos/viewer]`. Para
  entrar a Sello Verde hace falta una entrada `selloverde/<rol>` en `access[]`, que solo otorga un `iam/admin`
  (Z5, Z6, G4). Un estudiante o cuenta de servicio del dominio se autentica en Gestión y **no obtiene código**
  para Sello Verde.
- **Revocar sigue siendo en un solo lugar.** Desactivar a alguien o quitarle `selloverde` en Gestión es la única
  operación necesaria.

## 3. Flujo

```mermaid
sequenceDiagram
    participant U as Usuario
    participant S as Sello Verde (Nest, cliente confidencial)
    participant D as Gestión (IdP)
    participant G as Google

    U->>S: GET /  (sin sesión de Sello)
    S->>S: genera state, nonce, code_verifier; los guarda en cookie firmada de corta vida
    S-->>U: 302 D/api/v1/iam/authorize?client_id=selloverde&redirect_uri=…&state&code_challenge&nonce
    U->>D: GET /authorize
    alt sin sesión slep_session
        D-->>U: 302 /login?authz=<id de solicitud firmada, 10 min>
        U->>G: Google Identity Services (o contraseña local)
        G-->>U: id_token
        U->>D: POST /api/auth/google  (validación actual: firma, aud, hd, dominio, estado)
        D-->>U: Set-Cookie slep_session · continúa /authorize
    end
    D->>D: require_access("selloverde", {admin,editor,viewer}) sobre el documento del usuario
    alt sin acceso a selloverde
        D-->>U: pantalla «No tienes acceso a Sello Verde» (sin redirección, sin código)
    else con acceso
        D-->>U: 302 redirect_uri?code=<un solo uso, 60 s>&state
    end
    U->>S: GET /auth/callback?code&state
    S->>D: POST /api/v1/iam/token {code, code_verifier, client_id, client_secret}  (servidor a servidor)
    D-->>S: id_token ES256: iss, sub, aud=selloverde, exp ≤ 10 min, iat, jti, nonce, email, name, role
    S->>S: verifica con JWKS (kid), aud, iss, nonce; upsert de proyección local por sub
    S-->>U: Set-Cookie sv_session (HttpOnly, Secure, SameSite=Lax) · 302 a la página pedida
```

Notas de diseño:

1. **PKCE además del secreto de cliente.** Sello Verde es confidencial (Nest en servidor), pero PKCE cierra la
   interceptación del código sin costo.
2. **La URL de retorno es una lista exacta** guardada en `platforms` (sin comodines, `04` §10). El `state` se
   verifica en el callback; el `nonce` va dentro del token.
3. **El código vive 60 s, es de un solo uso y se guarda hasheado.** El canje es un `find_one_and_update` con
   `used_at: null`, el mismo patrón que `auth_tokens` (ADR-012). Todo fallo de canje responde igual.
4. **La solicitud de autorización sobrevive al login.** Gestión guarda los parámetros validados en un
   identificador firmado de 10 min (`authz`) que `Login.jsx` propaga hasta completar Google o contraseña.
   Cualquier parámetro que no esté en la lista registrada se rechaza *antes* de mostrar el login.
5. **Cookie `slep_session` es `SameSite=Strict`** (ADR-016). Ambos dominios son del mismo sitio (`gob.cl` es sufijo
   público, el sitio registrable es `slepllanquihue.gob.cl`), así que el navegador la envía en la redirección.
   ⚠️ NO VERIFICADO: probar en un navegador real; si fallara, el efecto sería mostrar el login una vez más, no una
   brecha.
6. **El rol no vive en la sesión de Gestión de forma distinta a hoy**: `/authorize` y `/token` releen el usuario
   del documento y calculan el rol *en ese instante*. El token lleva `role` solo de `selloverde` (corrección #2
   de `04` §10) y nunca `iam`.

## 4. Lado Gestión (emisor)

### 4.1 Piezas nuevas

| Pieza | Detalle |
|---|---|
| Módulo | `iam_sso` (nuevo, depende de `auth`, `users`, `platforms`; respeta el grafo de ADR-013 y agrega su test `BE45`). No toca `auth_service` salvo para reutilizar `get_current_user` |
| `GET /api/v1/iam/authorize` | Valida `client_id`, `redirect_uri` (exacta), `response_type=code`, `code_challenge_method=S256`, `state`, `nonce`. Con sesión + acceso ⇒ emite código. Versionado desde el día uno (D10) |
| `POST /api/v1/iam/token` | Autenticación de cliente (`client_secret` comparado con hash), PKCE, canje atómico. Devuelve `id_token` y `expires_in`. Rate limit propio (`rate_limits`, ADR-014) |
| `GET /.well-known/jwks.json` | Claves públicas con `kid`. Rotación: publicar la nueva antes de firmar con ella |
| `GET /.well-known/openid-configuration` | Documento mínimo (issuer, endpoints, `jwks_uri`, algoritmos). **Su único fin es que Sello Verde use una librería OIDC estándar** en vez de código propio |
| `GET /api/v1/iam/logout` | Ver §6 |
| Colección `authz_codes` (propiedad de `iam_sso`) | `code_hash`, `user_id`, `platform_id`, `redirect_uri`, `code_challenge`, `nonce`, `expires_at` (TTL), `used_at`. Índice único `code_hash` |
| `platforms[selloverde].client` | `{client_id, secret_hash, redirect_uris[], post_logout_redirect_uris[]}`. Se administra por `iam/admin`; el secreto se muestra una sola vez. `PUT /api/platforms/*` ya exige `iam/admin` |
| Auditoría | `sso.authorize`, `sso.token`, `sso.denied` (con motivo interno, sin token ni código), actor = usuario |
| Claves de firma | `IAM_SIGNING_KEY` (PEM, ES256) + `IAM_SIGNING_KID`; sin default, falla el arranque si faltan (norma D2). Se trata como `JWT_SECRET`. La sesión propia sigue en HS256 (corrección #3) |
| Frontend | `Login.jsx` acepta `?authz=` y, tras el login, vuelve a `/authorize`. Pantalla «sin acceso a Sello Verde» con contacto del admin |

### 4.2 Dependencias

`pyjwt` ya está; firmar ES256 exige `cryptography` (`pyjwt[crypto]`). ⚠️ NO VERIFICADO: confirmar si ya llega
como dependencia transitiva de `google-auth`; si no, agregarla y anotarlo en ADR-013. **Recomiendo no adoptar un
servidor OIDC completo** (Keycloak/Zitadel/Authentik): el alcance es un cliente, un flujo y un token, y la
decisión de F7 era comparar solo si hiciera falta consentimiento, refresh rotativos o logout federado. Si en
una segunda plataforma esos requisitos aparecen, se reevalúa con datos.

### 4.3 Qué hay que decidir del token

Claims: `iss`, `sub` (= `str(_id)`), `aud` = `selloverde`, `exp` (≤ 10 min), `iat`, `jti`, `nonce`, `email`,
`name`, `role`. Nada más: ni unidad, ni cargos, ni mapa de plataformas (un JWT firmado no está cifrado,
corrección #6).

## 5. Lado Sello Verde (consumidor)

### 5.1 Cambios en el backend (NestJS)

| Hoy | Propuesta |
|---|---|
| `AuthService.login` con `bcrypt` | Se retira. Se reemplaza por `GET /api/auth/sso/login` (inicia el flujo) y `GET /api/auth/sso/callback` (canjea y verifica) |
| `JwtStrategy` con `JWT_SECRET` y `Authorization: Bearer` | Estrategia sobre la **cookie `sv_session`** (JWT HS256 propio de Sello, `JWT_SECRET` sin default). Dentro: `sub`, `role`, `exp` |
| Verificación del token de Gestión | `jose` (`createRemoteJWKSet` + `jwtVerify` con `issuer`, `audience`, algoritmo fijo `ES256`) o `openid-client` usando el discovery. Sin clave compartida |
| `rol` sin consumir (BR-02) | Se agrega `RolesGuard` + `@Roles('admin'|'editor'|'viewer')` por endpoint; la matriz de Sello Verde se define en la decisión D-3 |
| Tabla `usuarios` con `password_hash`, `rol`, `activo` | Pasa a **proyección mínima**: `id`, `sub` (único), `email`, `nombre`, `last_seen_at`. Upsert en cada canje (corrección #7). Sin contraseña ni rol |
| Seed del admin (`ADMIN_EMAIL`/`ADMIN_PASSWORD`) | Se elimina junto con `ADMIN_PASSWORD` de ambos compose. El admin de Sello Verde pasa a ser un usuario de Gestión con `selloverde/admin` |
| `CORS_ORIGIN`, puerto 3001 publicado (BR-20) | Con cookie `HttpOnly` y mismo origen (el Next ya reexpone `/api`), se cierra el CORS con credenciales y se deja de publicar el 3001 |

La cookie va con `Secure` y `SameSite=Lax` (Lax, no Strict, porque el retorno desde Gestión es una navegación de
nivel superior entre orígenes distintos del mismo sitio y se quiere que `/auth/callback` ya la establezca sin
depender del navegador). Las escrituras (`POST/PUT/PATCH/DELETE`) validan `Origin` contra la URL pública, como
hace Gestión en ADR-016, para no depender de tokens CSRF.

### 5.2 Cambios en el frontend (Next.js)

- `/login` pasa a ser un botón «Ingresar con cuenta SLEP» que navega a `/api/auth/sso/login`. Se eliminan el
  formulario, `api.login`, `setToken/getToken/clearToken` y `localStorage["sv_token"]`.
- `useAuth` deja de decodificar el JWT con `atob`: pregunta `GET /api/auth/me` (cookie) y recibe `{nombre, email, rol}`.
  Con ello cae también BR-05 (el `console.info` del token).
- El manejador de `401` de `lib/api.ts` redirige a `/api/auth/sso/login?return_to=<ruta>`, no a un formulario.
- Se ocultan acciones según `rol` (solo experiencia de usuario; la autoridad es el backend).

### 5.3 Sesión de Sello Verde y revocación

Gestión relee al usuario en cada request propia, por lo que revocar allí es inmediato. Con el token como único
contrato, **Sello Verde solo se entera cuando renueva**. La ventana de revocación es el TTL de `sv_session`.

| Opción | Ventana | Costo | Recomendación |
|---|---|---|---|
| **A. TTL corto + re-autenticación silenciosa** (`sv_session` 15 min; al expirar, redirigir a `/authorize`, que con sesión viva de Gestión (180 min) vuelve sin pedir nada) | ≤ 15 min | Redirecciones visibles; riesgo de perder un formulario o una subida de 50 MB en curso al expirar | **Recomendada para empezar.** Mitigación: `GET /api/auth/session` devuelve `expires_in` y el frontend renueva por navegación solo desde pantallas sin edición pendiente |
| B. Consulta de respaldo a Gestión (`GET /api/v1/iam/users/{sub}/access?aud=selloverde`, credencial de cliente, caché 60 s) en el guard | ≤ 60 s | Un endpoint nuevo y un acoplamiento de disponibilidad por request; sigue sin leer la base ajena | Solo si la ventana de A resulta inaceptable |
| C. Refresh token rotativo | ≤ TTL del access | Es OIDC completo; mueve el diseño hacia el caso de «adoptar» de `04` §10 | No ahora |

Se acepta y se escribe que **si Gestión cae, nadie inicia sesión en Sello Verde y las sesiones abiertas duran
hasta su expiración** (corrección #8). Ver D-2 sobre acceso de emergencia.

## 6. Cierre de sesión

`POST /api/auth/logout` de Sello Verde borra su cookie y **no** toca Gestión. Cerrar la de Gestión corta todas
las sesiones de la persona en todos sus dispositivos (§9.4), efecto demasiado amplio para un «salir» de otra
aplicación. Se ofrece aparte «Cerrar sesión en todas las plataformas», que lleva a `iam/logout` con una URL de
retorno registrada. Un logout federado (avisar a cada plataforma) queda fuera de alcance.

## 7. Migración y puesta en marcha

| Fase | Contenido | Condición para avanzar |
|---|---|---|
| **S0 · Prerrequisitos** | Corregir D35 (IP real detrás del proxy: el rate limiting de `/token` depende de eso). Confirmar TLS de ambos dominios. En Sello Verde: `JWT_SECRET` sin default (BR-03), quitar `console.info` del token (BR-05) | Checks de `07` §9 en verde |
| **S1 · Emisor en Gestión** | `iam_sso`, JWKS, discovery, `authz_codes`, cliente `selloverde` en `platforms`, auditoría, pantalla sin acceso. Tests: PKCE correcto e incorrecto, código reutilizado/vencido, `redirect_uri` distinto, usuario `disabled`/`invited`/sin `selloverde`, `aud` fija, nunca `aud=iam`, firma con `kid` rotado | Tests nuevos + `BE12` (toda ruta declara acceso o está en la allowlist: `authorize` y `token` entran a la allowlist con justificación) |
| **S2 · Consumidor en Sello Verde, tras bandera** | `SSO_ENABLED`. El login local sigue funcionando en paralelo | Un usuario de prueba completa el flujo en el entorno real |
| **S3 · Usuarios** | Un `iam/admin` crea en Gestión a las personas que hoy usan Sello Verde (CSV de `bulk-create` ya existe) con `selloverde/<rol>`. Se emparejan con `usuarios` por correo normalizado y se vinculan por `sub` en el primer ingreso | Todos los usuarios activos de `usuarios` tienen su cuenta |
| **S4 · Retiro del login local** | Se apagan `AuthService.login`, el seed del admin, `password_hash`, `rol`, `activo` (migración TypeORM) y `ADMIN_*` de los compose | Una semana sin uso del login local |
| **S5 · Opcional** | Opción B de §5.3; cerrar BR-02 completo (matriz por endpoint); `/docs` | Si la ventana de revocación lo exige |

Orden de despliegue sin interrupción: S1 → S2 (bandera apagada) → S3 → prender la bandera → S4.

## 8. Riesgos y qué se hace con ellos

| Riesgo | Mitigación |
|---|---|
| Gestión es punto único de falla | Aceptado y documentado (§10 #8). Acceso de emergencia: ver D-2 |
| Redirección abierta o robo del código | `redirect_uri` exacta, `state`, PKCE, código de 60 s de un solo uso, canje solo servidor a servidor |
| Clave de firma comprometida | Solo en Gestión; `kid` permite rotar; Sello Verde solo tiene la pública |
| Un `viewer` de `datos` ve Sello Verde | No: el acceso es por plataforma; sin `selloverde` en `access[]` no hay código |
| Cuenta autoaprovisionada hereda Sello Verde | No: el alta automática solo concede `datos/viewer` (Z5, Z6, `test_BE56_*`) |
| Correo reasignado entre personas | El vínculo es `sub` (= `_id`), no el correo; Sello Verde empareja por `sub` tras el primer ingreso |
| Usuario sin cuenta en Gestión tras S4 | Es el cambio buscado; S3 lo evita para los existentes |
| Pérdida de trabajo al expirar la sesión | Opción A con aviso previo; TTL ajustable (D-1) |
| Roles de Sello Verde sin enforcement hoy | El `RolesGuard` se agrega en S1/S2 para que el rol del token **se use** desde el día uno |

## 9. Decisiones que quedan para el responsable

| # | Decisión | Mi recomendación |
|---|---|---|
| D-1 | TTL de `sv_session` y estrategia de revocación (§5.3) | A, 15 min (revisar a 30 si las subidas de documentos se interrumpen) |
| D-2 | ¿Se conserva un acceso de emergencia local para Sello Verde si Gestión cae? | No como login general. Si se quiere, un único admin local detrás de variable de entorno y apagado por defecto, retirado en S4+30 días |
| D-3 | Matriz de roles de Sello Verde: ¿qué puede hacer `viewer`, `editor` y `admin` (hoy cualquiera borra establecimientos y expedientes)? | `viewer` lee; `editor` crea y modifica; `admin` borra, y la lista exacta se cierra por endpoint al implementar `RolesGuard` |
| D-4 | ¿Quién puede recibir `selloverde/admin`? | Solo `iam/admin` (ya es así), no autogestionable |
| D-5 | ¿Ambos servicios comparten servidor/proxy? Si sí, S0 es un solo cambio; si no, hay dos proxies que revisar (D35 y `nginx/sello-verde.conf`) | Confirmar con TI |
| D-6 | ¿Se adopta Keycloak/Zitadel/Authentik en lugar de construir `iam_sso`? | No ahora; reevaluar si aparece una tercera plataforma o se exigen refresh y logout federado |

## 10. Esfuerzo estimado

Orden de magnitud, sin haber medido el código: **Gestión S1** es la parte con más diseño (≈ 3 endpoints, 1
colección, firma asimétrica, tests); **Sello Verde S2** es un reemplazo acotado de `auth/` y del login/`api.ts`
del frontend más el `RolesGuard`; **S3** es operativo. Lo que más tiempo puede costar no es código sino
D-3 (definir la matriz de roles) y S0 (proxy e IP real).

## 11. Documentos que cambian al aprobarse

`04` §10 (pasa de marco a diseño aprobado), `02` §9.5 (campo `client` en `platforms`) y §9 (`authz_codes`),
`03` (endpoints `/api/v1/iam/*` y JWKS), `06` (nuevo ADR: «Gestión como IdP de plataformas, authorization code
+ PKCE, ES256, un token por audiencia»), `07` (variables `IAM_SIGNING_KEY`, `IAM_SIGNING_KID`; en Sello Verde
`SSO_ISSUER`, `SSO_CLIENT_ID`, `SSO_CLIENT_SECRET`, `PUBLIC_BASE_URL`) y la documentación de Sello Verde
(`04` completo: BR-02, BR-03, BR-05, BR-06 y la ausencia de alta de usuarios).
