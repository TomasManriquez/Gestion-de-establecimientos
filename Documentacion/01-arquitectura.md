# 01 · Arquitectura

> **Alcance.** Estructura física y lógica del sistema: contenedores, capas, responsabilidades
> y el camino completo de una request. No cubre el contrato HTTP en detalle (`03`) ni el
> esquema de datos (`02`).
>
> **Verificado contra:** `backend/app/main.py`, `backend/app/config.py`, `backend/requirements.txt`,
> `frontend/package.json`, `frontend/vite.config.js`, `frontend/nginx.conf`,
> `docker-compose.yml`, `docker-compose.prod.yml`, `backend/Dockerfile*`, `frontend/Dockerfile.prod`.

---

## 1. Contexto (C4 nivel 1)

```mermaid
graph LR
    U1["Funcionario SLEP<br/>(rol viewer)"]
    U2["Administrador TI<br/>(rol admin)"]
    SYS["Sistema de Gestión<br/>de Establecimientos"]
    XLS["Planillas del servicio<br/>(.xlsx del Directorio)"]
    KMZ["Google Earth<br/>(KMZ de ubicaciones)"]

    U1 -->|consulta fichas, métricas y dashboard| SYS
    U2 -->|además edita y ve credenciales| SYS
    XLS -.->|conversión manual a establishments.json| SYS
    KMZ -.->|scripts/import_kmz_locations.py| SYS
```

Dos tipos de usuario y dos fuentes de datos externas, ambas **offline**: el sistema no
consume ninguna API de terceros en tiempo de ejecución. Las planillas se convierten a
`backend/establishments.json` fuera del repositorio y ese archivo alimenta el seeding; las
coordenadas entran por un script que se ejecuta a mano.

> 🔸 **BRECHA:** la conversión de planilla a `establishments.json` no está automatizada ni
> documentada en el repositorio. `Documentacion/excel_details.txt` describe la estructura de
> la planilla origen, pero no existe un script de conversión versionado. Recargar datos
> desde una planilla nueva es hoy un procedimiento manual no reproducible.
>
> 🔸 **BRECHA:** la integración con el directorio de Google Workspace que el proyecto declara
> como objetivo no existe en el código. La autenticación es local (usuario/contraseña en
> MongoDB). Ver `06-decisiones-adr.md` ADR-006.

---

## 2. Contenedores (C4 nivel 2)

```mermaid
graph TD
    subgraph Browser["Navegador"]
        SPA["SPA React 18 + Vite<br/>react-router-dom 7 · axios · recharts · maplibre-gl"]
    end

    subgraph Prod["Despliegue de producción · red slep_internal"]
        NGX["Nginx 1.27<br/>sirve /usr/share/nginx/html<br/>y hace proxy de /api/"]
        API["FastAPI + Gunicorn<br/>2 workers UvicornWorker<br/>:8000 (expose, no publicado)"]
        DB[("MongoDB 7.0<br/>:27017 (expose, no publicado)<br/>auth root habilitada")]
        BKP["Servicio backup<br/>mongodump diario 02:00"]
    end

    SPA -->|"HTTP · 127.0.0.1:8080"| NGX
    NGX -->|"proxy_pass /api/ → backend:8000"| API
    API -->|"motor (async) sobre pymongo"| DB
    BKP -->|"mongodump"| DB
```

**Lo esencial del diagrama:** el frontend nunca habla con el backend por una URL absoluta.
Emite peticiones a rutas relativas `/api/...` (`frontend/src/App.jsx:48`,
`frontend/src/components/Login.jsx:36`, y el resto de componentes) y alguien delante las
redirige — Vite en desarrollo (`vite.config.js`, `server.proxy['/api'] → http://backend:8000`),
Nginx en producción (`nginx.conf`, `location /api/ → proxy_pass http://backend:8000`).

Esa decisión tiene dos consecuencias que hay que conocer antes de tocar nada:

1. **No existe variable de entorno con la URL del backend en el frontend.** No hay
   `VITE_API_URL`. Cambiar el destino de la API significa cambiar el proxy, no el código React.
2. **Mismo origen en el navegador.** Por eso CORS es irrelevante en la práctica para el
   frontend propio, y por eso el `allow_origins=["*"]` de `main.py` importa solo para
   clientes externos (ver `04-seguridad-y-acceso.md` §5).

En producción solo Nginx está publicado, y únicamente en `127.0.0.1:8080`
(`docker-compose.prod.yml`, servicio `frontend`): el backend y la base de datos no son
alcanzables desde fuera del host. Se asume un reverse proxy o túnel delante.

> ⚠️ **NO VERIFICADO:** qué hay delante de `127.0.0.1:8080` en el servidor real (Nginx del
> host, Cloudflare Tunnel, etc.) y si termina TLS. No hay configuración de ese nivel en el
> repositorio. Confirmar con quien opera el servidor.

---

## 3. Stack y versiones reales

Backend — `backend/requirements.txt`, base `python:3.11-slim` (`backend/Dockerfile`):

| Paquete | Restricción | Rol |
|---|---|---|
| `fastapi` | `>=0.110.0` | Framework HTTP, validación e inyección de dependencias |
| `uvicorn[standard]` | `>=0.28.0` | Servidor ASGI (desarrollo) |
| `motor` | `>=3.3.2` | Driver MongoDB asíncrono |
| `pymongo` | `>=4.6.2` | Driver base; aporta `bson.ObjectId` |
| `pydantic` | `>=2.6.3` | Modelos de entidad y serialización (**API v2**: `model_dump`, `populate_by_name`) |
| `passlib[bcrypt]` | `>=1.7.4` | Declarado |
| `pyjwt` | `>=2.8.0` | Emisión y verificación de JWT |
| `python-multipart` | `>=0.0.9` | Requerido por `OAuth2PasswordRequestForm` |
| `pandas`, `openpyxl` | `>=2.2.1`, `>=3.1.2` | Declarados |
| `gunicorn` | sin pin | Instalado solo en `Dockerfile.prod` |

> 🔸 **BRECHA:** `passlib[bcrypt]` está declarado pero no se importa en ninguna parte:
> `auth_service.py:4` y `seed_service.py:4` usan `bcrypt` directamente. `pandas` y
> `openpyxl` tampoco se importan bajo `backend/app/`. Tres dependencias transitivas pesadas
> sin uso verificable en el árbol de la aplicación.
>
> 🔸 **BRECHA:** ninguna dependencia está fijada a una versión exacta (`>=` en todas). Dos
> builds de la misma imagen en fechas distintas pueden traer versiones distintas de FastAPI
> o Pydantic. No hay lockfile en el backend (el frontend sí tiene `package-lock.json`).

Frontend — `frontend/package.json`:

React `^18.2.0` · Vite `^5.2.0` · `react-router-dom` `^7.18.3` · `axios` `^1.6.8` ·
`recharts` `^2.12.3` (gráficos) · `maplibre-gl` `^4.7.1` (mapa de ficha) ·
`tailwindcss` `^3.4.1` + `tailwindcss-animate` · `@radix-ui/*` + `class-variance-authority`
+ `clsx` + `tailwind-merge` (base de shadcn/ui) · `cmdk` (búsqueda en listas) · `sonner` (avisos) ·
`next-themes` (dependencia de `sonner`; no se usa modo oscuro) · `lucide-react` (íconos) ·
`vitest` `^4.1.11` + Testing Library (tests).

Nota: existe un `package.json` en la **raíz** del repositorio con un subconjunto duplicado
de dependencias (`react-router`, `shadcn`, `vitest`, Testing Library). No corresponde a
ninguna aplicación desplegable; es andamiaje del MCP de shadcn declarado en `opencode.json`.
No confundirlo con `frontend/package.json`, que es el real.

---

## 4. Estructura modular del backend

```
backend/
├── run.py                       # uvicorn app.main:app --reload (dev local sin Docker)
├── requirements.txt
├── pytest.ini                   # asyncio_mode=auto, testpaths=tests
├── establishments.json          # semilla (git-ignored — contiene datos reales)
├── data/SLEP_EE.kmz             # fuente de coordenadas
├── scripts/import_kmz_locations.py
├── tests/                       # conftest.py + test_BE0x / test_INT0x
└── app/
    ├── main.py                  # FastAPI(), CORS, lifespan, include_router × 5
    ├── config.py                # Settings (lectura de os.getenv, sin Pydantic Settings)
    ├── database/
    │   ├── database_service.py  # connect/close, ensure_indexes; delega el seed en seed_service
    │   └── seed_service.py      # seed_if_empty: admin user + establishments/counterparts/metrics
    ├── auth/                    # auth_entity · auth_service · auth_controller
    ├── establishments/          # establishments_entity · _service · _controller
    ├── counterparts/            # counterparts_entity · _service · _controller
    ├── metrics/                 # metrics_entity · _service · _controller
    └── analytics/               # analytics_service · analytics_controller (sin entity)
```

Cada módulo de dominio es una carpeta con **tres archivos de nombre predecible**. La
convención es rígida a propósito: permite ubicar cualquier cosa sin buscar, y es lo que hace
que la receta de `05-guia-de-extension.md` §1 sea mecánica.

### 4.1 Responsabilidad de cada capa

| Capa | Archivo | Responsabilidad | Prohibido |
|---|---|---|---|
| **Entity** | `*_entity.py` | Modelos Pydantic: forma de los datos, tipos, valores por defecto, enumeraciones del dominio. Es el contrato, en ambas direcciones. | Importar `db_service`. Contener lógica de negocio o consultas. |
| **Service** | `*_service.py` | Toda la interacción con MongoDB y toda la lógica de negocio: construcción de queries, proyecciones, agregaciones, redacción de campos sensibles. Recibe y devuelve `dict` o modelos, nunca objetos HTTP. | Importar `fastapi`. Lanzar `HTTPException`. Conocer el usuario autenticado — recibe `include_sensitive: bool`, no `current_user`. |
| **Controller** | `*_controller.py` | Declara el `APIRouter`, las rutas, los `Query`/`Path`/body, el `response_model`, la dependencia de autenticación, y traduce ausencia de resultado a código HTTP. | Consultar MongoDB directamente. Contener lógica de negocio o transformaciones de datos. |

La regla que más importa, porque es la que sostiene el resto:
**el service no sabe quién pregunta, el controller no sabe cómo se guarda.**
Se ve limpia en el par `establishments_controller.py:40-41` / `establishments_service.py:84`:
el controller decide `is_admin = current_user.get("role") == "admin"` y pasa un booleano;
el service redacta según ese booleano sin saber qué es un rol. Cualquiera de las dos mitades
se puede probar sin la otra, y de hecho `test_BE05` prueba las dos por separado.

Cada service se instancia una sola vez al final de su archivo (`establishments_service = EstablishmentsService()`)
y se importa ese singleton. No hay contenedor de inyección de dependencias: la única
dependencia que FastAPI resuelve por `Depends()` es `auth_service.get_current_user`.

### 4.2 Registro de módulos

`app/main.py` importa cada `router` y lo monta con `app.include_router(...)`. El prefijo de
ruta vive en el `APIRouter(prefix=...)` de cada controller, no en `main.py`. Un módulo nuevo
requiere exactamente dos líneas en `main.py`: el import y el `include_router`.

### 4.3 Módulos de la feature de usuarios (✅ `users`, `units`, `platforms`, `audit` y `mail`)

```
backend/app/
├── auth/            # ✅ credenciales, tokens, require_access; dueño de auth_tokens y rate_limits (F4)
├── users/           # ✅ dueño de la colección users (+ CSV y operaciones masivas, F4)
├── units/           # ✅ units y subrogations (F4)
├── platforms/       # ✅ registro de plataformas y sus roles
├── audit/           # ✅ F4: audit_log, solo de agregado (entity/service/controller)
├── mail/            # ✅ F4, infraestructura: mail_service.py (un solo archivo, modos smtp, gmail y console; ADR-017)
└── …                # establishments, counterparts, metrics, analytics sin cambios de estructura
```

Dirección de imports (ADR-013): `auth → users → {units, platforms, establishments, audit}` y
`counterparts → users` y `reminders → users` (R45: correos de quienes revisan, vía `users_service.emails_with_role`), sin ciclos (un test lo verifica desde F4: `test_BE45_*`). Dos controllers componen servicios de dos módulos para
evitar los ciclos `users ↔ units` y `users ↔ auth`. `mail` es infraestructura, al nivel de
`database/`: los módulos de dominio no saben qué transporte de correo se usa.

El `lifespan` llama a `db_service.connect()` (seed de establecimientos e índices) y después a
`run_bootstrap()` (`main.py`): `units_service.ensure_bootstrap_units()`,
`platforms_service.ensure_bootstrap_platforms()` y `users_service.ensure_bootstrap_admin()`, en ese
orden. Esto reemplazó a `_seed_admin_user`. `database` sigue sin importar módulos de dominio:
por eso `run_bootstrap` vive en `main.py` (un test lo verifica).

### 4.4 ✅ Frontend de la feature de usuarios (F5)

```
frontend/src/
├── lib/api.js, access.js, format.js, units.js   # cliente API único, permisos, fechas UTC, árbol de unidades
├── components/RequireAccess.jsx                 # guard de rol (compone con ProtectedRoute, que no se toca)
├── lib/redirect.js                              # `safeRedirect`: destino de vuelta tras el login (`?from=`), solo rutas internas
├── components/AppLayout.jsx                     # sidebar colapsable (localStorage `sidebar-collapsed`), barra con el logo del SLEP y franja de colores
├── components/users/                            # UsersPage, UsersFilters, UsersTable, PermissionsCell,
│                                                #   UserRowActions, UserForm, AccessDialog, BulkBar, …
└── components/ui/                               # primitivas shadcn agregadas con el CLI
```

Ruta `/configuracion/usuarios` (y `/configuracion` que redirige a ella), bajo
`<RequireAccess platform="iam" roles={['admin']}>`. Es solo experiencia de usuario: el backend
vuelve a exigir `iam/admin` (`require_access`). El menú «Configuración › Usuarios» solo se pinta
para ese rol.

La vista guarda filtros y página en la URL (`q`, `unit`, `sub`, `kind`, `platform`, `role`,
`status`, `page`), mismo patrón que el Directorio; la paginación es del servidor (25 por página).
Las fechas del backend son UTC **sin zona** y se interpretan como UTC (`lib/format.js`). Las
acciones masivas se ejecutan **en el cliente**, una llamada individual por usuario, hasta que
exista `POST /api/users/bulk` (✅ ya existe en el backend desde F4; 🧭 la vista aún no lo usa): el resultado se informa por persona.

Tema: `--primary`/`--ring` pasan a `200 98% 36%` y se agregan los tokens semánticos `--success` y
`--warning` (con su variante oscura) en `index.css` y `tailwind.config.js`. Los colores crudos del
resto de la app no se tocan (D21).

✅ **Volver al enlace tras iniciar sesión** (2026-12): `ProtectedRoute` guarda la ruta pedida con `useLocation` en
`/login?from=…`; `/login` (`LoginRoute` en `App.jsx`) lleva a ese destino en cuanto hay sesión, tanto con contraseña como
con Google, y solo sin destino va a `/dashboard`. `lib/redirect.js` (`safeRedirect`) descarta cualquier destino que no
sea una ruta interna (`//host`, `https:`, `\`, el propio login). Es lo que hace que el botón «Entregar» del correo de
recordatorios abra la entrega aunque la persona tenga que ingresar antes (`test_FE35_*`).

✅ **`/definir-contrasena`** (F4b, 2026-10-23): pantalla pública `components/SetPassword.jsx`, registrada en `App.jsx`
**fuera de `ProtectedRoute`**. Lee el token del fragmento de la URL y lo quita de la barra de direcciones y del
historial; muestra la política con `GET /api/auth/password-policy`; canjea con `POST /api/auth/set-password` y
lleva al login (el canje no abre sesión). Cada respuesta (`400`, `422`, `429`, red) tiene su mensaje.

🧭 Aún no construido en el frontend: página de unidades, «Mi perfil», importación CSV y los botones
«Reenviar invitación» y «Restablecer contraseña» (deshabilitados en el menú de fila). **Su backend ya existe
desde F4** (`03` §8.1): falta solo la interfaz.

---

## 5. Ciclo de vida de la aplicación

`app/main.py:16-24` define un `lifespan` asíncrono:

- **Arranque:** `db_service.connect()` → abre `AsyncIOMotorClient`, luego
  `seed_if_empty()` (establecimientos) y `ensure_indexes()` en ese orden; después `run_bootstrap()`
  (unidades, plataformas y admin, ver `07` §1.3).
- **Apagado:** `db_service.close()`.

Dos propiedades que condicionan el desarrollo:

1. **El seeding es automático y condicional.** `seed_if_empty()` inserta solo si
   `establishments` está vacía. El admin, las unidades y las plataformas los siembran sus
   módulos dueños, cada uno con su propia condición (ver `07` §1.3). Arrancar contra una base ya poblada no
   hace nada. Para re-sembrar hay que vaciar la colección primero.
2. **Los índices se aseguran en cada arranque.** `ensure_indexes()` es idempotente por
   contrato (`test_BE01_ensure_indexes_is_idempotent`) porque `create_index` no falla si el
   índice ya existe con la misma definición. Un índice nuevo se agrega ahí y se materializa
   solo con reiniciar.

> 🔸 **BRECHA:** `ensure_indexes()` falla si se cambia la definición de un índice existente
> (Mongo rechaza recrear el mismo nombre con otras opciones). No hay estrategia de migración
> de índices, solo creación. Ver `05-guia-de-extension.md` §5.
>
> 🔸 **BRECHA:** con Gunicorn a 2 workers (`Dockerfile.prod`) el `lifespan` corre una vez por
> worker, así que `seed_if_empty` y `ensure_indexes` se ejecutan en paralelo en el primer
> arranque. El seeding está protegido por el `count_documents == 0`, pero no de forma atómica:
> existe una ventana de carrera teórica en la que ambos workers vean la colección vacía e
> inserten dos veces. El índice único sobre `establishments.rbd` haría fallar el segundo
> `insert_many`, dejando el arranque en error en vez de en duplicación — falla ruidosa, no
> silenciosa, pero falla.

---

## 6. Recorrido completo de una request

Ejemplo: el usuario abre la ficha del RBD 7722.

```mermaid
sequenceDiagram
    participant B as Navegador (SPA)
    participant N as Nginx / Vite proxy
    participant F as FastAPI
    participant A as auth_service
    participant S as establishments_service
    participant M as MongoDB

    Note over B: la cookie HttpOnly `slep_session` viaja sola (ADR-016)
    B->>N: GET /api/establishments/7722
    N->>F: proxy_pass → backend:8000
    F->>A: Depends(get_current_user)
    A->>A: jwt.decode(token, JWT_SECRET, HS256)
    A->>M: users.find_one({username: payload.sub})
    M-->>A: documento de usuario
    A-->>F: dict del usuario
    F->>F: is_admin = user.role == "admin"
    F->>S: find_by_rbd("7722", include_sensitive=is_admin)
    S->>M: establishments.find_one({rbd: "7722"})
    M-->>S: documento completo
    S->>S: si no es admin → password y ssid_password = "[REDACTED]"
    S-->>F: dict
    F->>F: response_model=Establishment (Pydantic filtra y valida)
    F-->>B: 200 + JSON
```

Los cuatro puntos donde puede cambiar lo que el cliente recibe, en orden, son los que hay
que revisar ante cualquier bug de "falta un campo" o "se filtró un dato":

1. **La consulta / proyección** en el service (`LISTING_PROJECTION` en el listado; consulta
   completa en el detalle).
2. **La redacción** en `find_by_rbd`, controlada por `include_sensitive`.
3. **El `response_model`** del controller: Pydantic **descarta silenciosamente** todo campo
   que el modelo no declare. Por eso `_id` nunca llega al cliente en el detalle aunque el
   service lo incluya, y por eso agregar un campo al documento sin agregarlo al modelo hace
   que "no aparezca" sin ningún error.
4. **El proxy**, que puede cortar por timeout (`proxy_read_timeout 120s` en `nginx.conf`).

Interceptor del lado cliente: `App.jsx:35-41` registra un interceptor de axios que en
cualquier `401` ejecuta `handleLogout()` — marca la sesión como cerrada (la cookie `HttpOnly` la gestiona
el servidor; `AppLayout` llama a `POST /api/auth/logout` para borrarla y revocar las sesiones). Es el único manejo transversal de errores del frontend.

---

## 7. Topología: desarrollo vs producción

| Aspecto | Desarrollo (`docker-compose.yml`) | Producción (`docker-compose.prod.yml`) |
|---|---|---|
| Imagen Mongo | `mongo:latest` | `mongo:7.0` |
| Puerto Mongo | `27017:27017` publicado al host | `expose` interno, sin publicar |
| Auth de Mongo | ninguna | usuario root vía `MONGO_INITDB_ROOT_*` |
| Backend | `uvicorn --reload`, código montado como volumen | `gunicorn` + 2 `UvicornWorker`, código copiado en la imagen |
| Puerto backend | `8000:8000` publicado | `expose` interno |
| Frontend | `vite dev` en `:5173`, proxy a `backend:8000` | build estático servido por Nginx, publicado en `127.0.0.1:8080` |
| Secretos | **hardcodeados en el compose** | vía `.env` (plantilla en `.env.production.template`) |
| Healthchecks | ninguno | los tres servicios, con `depends_on: condition: service_healthy` |
| Backups | ninguno | servicio `backup` con `mongodump` diario a las 02:00 |

Detalle no obvio: en producción el `depends_on` encadenado es estricto —
`frontend` espera a `backend` sano, que espera a `mongodb` sano. Como el healthcheck del
backend golpea `GET /` y esa ruta solo responde tras completar el `lifespan`, el arranque en
frío incluye el tiempo de seeding completo antes de que Nginx levante.

> 🔸 **BRECHA:** `docker-compose.yml` (desarrollo) fija
> `JWT_SECRET=super-secret-slep-key-2026-llanquihue-digital-management`, el **mismo** valor
> que el default de `config.py:9`. Ese secreto está en el repositorio. Cualquier despliegue
> que no defina `JWT_SECRET` por entorno emite tokens falsificables por cualquiera que lea
> el código. Ver `04-seguridad-y-acceso.md` §6.

### Rutas de tableros (2026-10-23)

`/tableros/matricula` es el acceso directo de «Tableros» en la barra lateral; `/tableros` y `/dashboard` (la ruta
anterior) redirigen ahí. `/tableros/:tablero` queda reservada para el portal de tableros. Esa ruta monta
`TableroMatricula.jsx` (ADR-018): carga `GET /api/analytics/enrollment` y calcula todo en el navegador con
`lib/enrollment.js` (lógica pura, probada en `test_FE23_*`); los gráficos viven en `components/tablero/`.
`Dashboard.jsx` y los endpoints `/kpis` y `/charts` se retiraron el 2026-11-02 (ADR-019). Identidad: logo en
`frontend/public/slep-llanquihue.png`, tokens `slep-*` y tipografía Carlito (equivalente métrico de Calibri).

---

## 8. PWA y modo móvil (ADR-020)

**✅ Fase 0 (2026-11-03).** La misma SPA se instala en el teléfono y se adapta al ancho; no hay un frontend móvil aparte.

```
frontend/
├── vite.config.js                 # VitePWA: manifest, precache del shell, denylist de /api, registerType 'prompt'
├── public/icons/                  # icon-192/512 (el 512 también como maskable) y apple-touch-icon, del mosaico de la «L»
├── src/main.jsx                   # registerSW: aviso «Hay una versión nueva» con botón Actualizar
├── src/lib/useMediaQuery.js       # useMediaQuery / useIsDesktop (corte en 1024 px, igual que `lg`)
├── src/components/AppLayout.jsx   # sidebar en escritorio; BottomNav (Tableros, Directorio, Usuarios) bajo `lg`; «Cerrar sesión» va en el menú de cuenta del header
└── src/components/Directory.jsx   # tabla en escritorio; DirectoryCards + filtros plegables bajo `lg`
```

Qué hace y qué no hace el service worker: precachea el shell (≈2,1 MB en el primer acceso) y sirve `index.html`
para cualquier ruta de navegación salvo `/api/*`. **No toca `/api`**, así que sin red los datos no existen
todavía: es la fase 1 (🧭 `GET /api/sync/snapshot` + IndexedDB, solo lectura, sin `ssid_password`; ADR-020).
Hoy, sin red, la app abre desde la caché y termina en `/login` porque `App.jsx` cierra la sesión ante cualquier
fallo de `/api/auth/me` (🧭 se corrige en la fase 1).

Otros detalles de móvil: `index.html` usa `viewport-fit=cover` y la barra inferior respeta
`env(safe-area-inset-bottom)`; `index.css` fija `16px` en `input/select/textarea` bajo `lg` (iOS Safari hace zoom
al enfocar un campo con letra menor); en la ficha el mapa va al final en móvil. `nginx.conf` sirve `sw.js`,
`registerSW.js`, `index.html` y `manifest.webmanifest` con `no-cache` y declara `worker-src 'self' blob:` en la CSP.

> 🔸 **BRECHA:** la tipografía Carlito y las teselas del mapa siguen viniendo de Google Fonts y OpenStreetMap;
> sin red no cargan (la fuente cae a Calibri/Segoe UI/Arial). Se resuelve en la fase 1 (fuente propia en el build).
>
> 🔸 **BRECHA:** `npm run lint` no corre: `eslint` no está en `devDependencies` y no hay configuración de ESLint.
> Y `test_FE16-A` falla en Windows (compara rutas con `/` contra las de `path.join`).
