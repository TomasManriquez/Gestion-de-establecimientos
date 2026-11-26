# 06 · Decisiones de arquitectura (ADR)

> **Alcance.** Por qué el sistema está hecho así y no de otra forma. Formato ADR corto:
> Contexto · Decisión · Consecuencias · Alternativas descartadas.
>
> **Sobre la reconstrucción.** El repositorio no tenía ADRs. Estas decisiones se reconstruyen
> **retroactivamente** a partir de tres fuentes: el código actual, el historial de commits, y
> `historico/implementation_plan_iter1.md` — que es la única evidencia escrita de la intención
> original. Donde la motivación no pudo verificarse, se dice.
>
> **Estado de todos los ADR:** aceptado e implementado, salvo indicación contraria.

---

## ADR-001 · MongoDB documental en lugar de un motor relacional

**Contexto.** El dato origen son planillas Excel del servicio (`Documentacion/excel_details.txt`,
`2026 - Directorio SLEP Llanquihue.xlsx`) con estructura irregular: columnas que aparecen y
desaparecen entre versiones, bloques opcionales (un establecimiento puede tener Starlink, BAM,
ambos o ninguno), listas de longitud variable (impresoras, anexos telefónicos) y celdas con
texto libre donde se esperaría un número. El equipo venía de contexto relacional
(`implementation_plan_iter1.md` §1 lo dice explícitamente).

**Decisión.** MongoDB, modelando cada establecimiento como un documento que **embebe
subdocumentos tipados** en vez de normalizar en tablas.

**Consecuencias.**
- La ficha completa se arma con **una sola lectura** (`establishments.find_one({rbd})`), sin joins.
- Los bloques opcionales no requieren tablas con filas ausentes ni columnas nulas.
- Las listas variables (`bam[]`, `printers.owned[]`) son naturales.
- **No hay integridad referencial.** `counterparts.rbd` y `metrics.rbd` apuntan a
  `establishments.rbd` sin que nada lo garantice. `POST /api/counterparts` acepta un `rbd`
  inexistente (`02` §3.4).
- **No hay validación de esquema en la base.** Pydantic valida en la frontera de la aplicación;
  un `updateMany` directo en Mongo puede escribir cualquier forma.
- Las agregaciones son pipelines de `$lookup`, más verbosos y menos optimizables que un `JOIN`.
- Cambiar el esquema no requiere migración — y por eso tampoco hay historial de esquema.

**Alternativas descartadas.** PostgreSQL normalizado: habría dado integridad referencial y
validación de tipos, al costo de ~8 tablas, migraciones para cada columna nueva de planilla, y
un `JOIN` de varias tablas para armar cada ficha. PostgreSQL con columnas `JSONB`: habría
conservado la integridad del núcleo y la flexibilidad de los bloques; es la alternativa más
seria y no hay registro de que se evaluara.

> ⚠️ **NO VERIFICADO:** no existe registro escrito de que se hayan comparado alternativas. Esta
> reconstrucción infiere la motivación de la forma del dato y del comentario de
> `implementation_plan_iter1.md` §1.

> 🧭 **Reevaluación (F2, feature de usuarios e IAM): se mantiene MongoDB.** Se evaluó migrar
> a PostgreSQL por la gestión de usuarios y unidades. Se descartó: filtrar datos por unidad es
> lógica de aplicación en cualquier motor, y migrar invalidaría todos los tests BE/INT, que
> mockean `db_service.db`. La jerarquía de unidades se resuelve con ruta materializada
> (ADR-010), sin recursión. **Motivos que reabren esta decisión:** reportes habituales que
> crucen 3 o más colecciones; 2 o más escrituras multi-colección que la regla de negocio exija
> atómicas; permisos heredados que obliguen a consultas recursivas; o la llegada de un segundo
> SLEP. Hoy ninguno se cumple. Nota: `selloverde` usa PostgreSQL y eso no afecta a esta
> decisión, porque las plataformas no comparten base (ADR-009 y `04` §10).

---

## ADR-002 · `counterparts` como colección separada con discriminador `role`

**Contexto.** El modelo inicial (descrito y descartado en `implementation_plan_iter1.md` §1)
tenía las contrapartes como un objeto con **más de 20 campos fijos** dentro del establecimiento:
`territorial`, `territorial_email`, `territorial_phone`, `rrhh`, `rrhh_email`… Dos problemas
concretos: agregar un rol significaba tres campos nuevos en el esquema del establecimiento, y
la pregunta operativa real del servicio — *"¿quiénes son todos los encargados TI de la red?"* —
no se podía responder sin recorrer los 78 documentos.

**Decisión.** Colección `counterparts` independiente, donde **cada documento es una asignación**
(`rbd` + `role` + `origin` + datos de contacto) y el campo `role` actúa como discriminador
tipado (`CounterpartRole`, un `(str, Enum)` de 17 valores). `origin` distingue si la persona
pertenece al establecimiento o al SLEP.

**Consecuencias.**
- Agregar un rol es **agregar un valor a un enum**. Cero cambios de esquema.
- La consulta transversal es directa: `db.counterparts.find({role: "TI"})`.
- La ficha requiere una segunda consulta — el frontend lo resuelve con
  `Promise.all([...])` (`FichaEstablecimiento.jsx:39-41`).
- La validación del rol la hace Pydantic en la frontera: un valor fuera del enum devuelve `422`
  sin tocar la base.
- **Se modela la relación, no la persona.** Un profesional que atiende cinco establecimientos
  son cinco documentos con el mismo nombre y correo. No hay entidad "persona" ni deduplicación.
- **Duplicación del director**: se sigue guardando en `general_info.director` *además* de como
  contraparte (`02` §4.1). Es deuda conocida (D7), no parte de la decisión.
- El discriminador es hoy un enum sin índice propio (`02` §3.4): la consulta que justifica la
  decisión hace collection scan.

**Alternativas descartadas.** Mantener los campos fijos (el problema que se resolvía). Embeber
un array de contrapartes dentro del establecimiento: habría evitado la segunda consulta, pero
la búsqueda transversal habría requerido `$unwind` sobre todos los documentos — precisamente el
caso de uso que motivó el cambio. Una colección `personas` normalizada más una tabla de
asignaciones: correcto si alguna vez se necesita "todos los EE que atiende Fulano" por identidad
y no por nombre literal; se descartó por sobre-ingeniería para el uso actual.

---

## ADR-003 · `metrics` como colección versionada por `(rbd, year)`

**Contexto.** El modelo inicial tenía `metrics` como un bloque plano dentro del establecimiento,
con los años codificados **en el nombre del campo**: `matricula_2022`, `matricula_2023`,
`matricula_2026`… Cada año nuevo era un campo nuevo en el esquema, y comparar años requería
saber de antemano qué campos existían. La huella sigue visible en el seeding
(`seed_service.py:67,94`), que lee exactamente esas claves.

**Decisión.** Colección `metrics` con **clave compuesta de negocio `(rbd, year)`** e índice
único sobre ella. Un documento por establecimiento y año.

**Consecuencias.**
- **Un año nuevo es un documento nuevo, no un campo nuevo.** El esquema no cambia jamás por el
  paso del tiempo.
- El índice único `(rbd, year)` impide dos registros del mismo año a nivel de base de datos.
- Las series temporales son una consulta ordenada (`find({rbd}).sort("year", 1)`).
- Las agregaciones por año son un `$match: {year: N}` sobre un índice.
- El histórico se **carga incompleto**: los años 2022-2025 se siembran con 5 de los 26 campos
  (`seed_service.py:94-105`), y los defaults de Pydantic los rellenan con ceros
  indistinguibles de datos reales (`02` §5).
- La ficha requiere una tercera consulta.
- **El punto de extensión no funciona solo**, porque `analytics_service` hardcodea `2026` en sus
  pipelines. **Resuelto el 2026-11-02 (ADR-019, D6):** esos pipelines se retiraron.

**Alternativas descartadas.** Mantener los campos con sufijo de año (el problema). Un array
embebido de métricas por año dentro del establecimiento: habría evitado la tercera consulta,
pero crece sin techo dentro del límite de 16 MB por documento y obliga a traer toda la historia
para leer un año.

---

## ADR-004 · `OwnedPrinter` y `LeasedPrinter` como sub-modelos separados

**Contexto.** El servicio tiene impresoras de dos regímenes con atributos **disjuntos**. Las
propias importan por su licitación y fecha de vencimiento de garantía. Las arrendadas importan
por su número de serie, orden de compra del equipo y de la bandeja, contacto de soporte del
proveedor, dirección IP, contador inicial y ubicación física. El modelo previo tenía un solo
bloque incompleto (`implementation_plan_iter1.md` §1 lo señala como problema).

**Decisión.** Dos modelos Pydantic distintos bajo `Printers {owned: [], leased: []}`
(`establishments_entity.py:5-38`), cada uno con los campos que su régimen realmente tiene.

**Consecuencias.**
- Ningún campo nulo por no aplicar: un `LeasedPrinter` no tiene `licitation` porque no existe
  el concepto.
- La distinción es explícita en el árbol de datos y en la UI (pestaña de inventario de la ficha).
- Agregar un tercer régimen (comodato, donación) requiere un sub-modelo y una clave nuevos en
  `Printers` — no es un discriminador extensible como el de `counterparts`.
- `test_BE08_lifecycle_verification` cubre específicamente que `licitation` sea opcional en
  `OwnedPrinter`.

**Alternativas descartadas.** Un modelo único con todos los campos y un discriminador `regime`,
al estilo `counterparts`: habría sido extensible, al costo de que la mitad de los campos fueran
inaplicables en cada instancia. Se prefirió precisión de esquema sobre extensibilidad porque los
regímenes de contratación pública cambian con poca frecuencia.

---

## ADR-005 · Tipar como `str` los campos que vienen de planillas

**Contexto.** Los datos origen son celdas de Excel llenadas a mano durante años. Una celda de
"puntos de red" puede contener `30`, `"30 puntos"` o `"s/i"`. Una de fecha puede tener
`2024-03-01`, `"marzo 2024"` o vacío. Un tipado fuerte habría hecho fallar la validación en
masa durante el seeding.

**Decisión.** Tipar como `str` con default `""` todo campo cuya fuente sea una celda de planilla
de contenido irregular: fechas (`test_date`, `install_date`, `expiry_date`,
`BamEntry.start/term/end`), cantidades textuales (`InternalNetwork.points_count`,
`Connectivity.download_speed_2030`), y `attendance_avg` en métricas.

**Consecuencias.**
- El seeding es robusto: ningún registro se pierde por un valor mal formado.
- **No se puede ordenar ni filtrar por rango** sobre esos campos sin normalizar antes.
- `attendance_avg` no es agregable — el KPI de asistencia no se puede calcular en un pipeline
  (`02` §5). Es el costo más visible de la decisión.
- La normalización queda diferida y sin dueño: nadie sabe cuándo se hará ni quién la valida.

**Alternativas descartadas.** Tipado fuerte con validadores de Pydantic que normalicen al leer:
lo correcto a mediano plazo, descartado por costo inicial. Una etapa de limpieza previa al
seeding: es la opción sana, y no existe porque la conversión planilla → JSON tampoco está
automatizada (`01` §1).

**Criterio para código nuevo:** esta decisión aplica **solo a campos que vienen de planillas**.
Un campo nuevo que nace en el sistema se tipa correctamente desde el principio. Ver `05` §2.3.

---

## ADR-006 · JWT local propio en lugar de Google Workspace

**Contexto.** El objetivo declarado del proyecto incluye "un sistema de gestión de usuario
generalizado conectado al directorio general de Google Workspace de la organización, con gestión
de roles y perfiles configurables".

**Decisión (de hecho, para la iteración actual).** Autenticación local: usuario y contraseña en
la colección `users`, hash bcrypt, JWT HS256 emitido por el propio backend, rol como campo de
texto libre en el documento de usuario.

**Consecuencias.**
- El sistema funciona sin dependencias externas ni configuración de OAuth: se puede desarrollar
  y desplegar de forma autónoma.
- **El objetivo declarado del proyecto no está cumplido.** No hay OAuth, ni sincronización de
  directorio, ni perfiles configurables.
- Existe **un solo usuario**, sembrado, sin endpoint de gestión (`02` §6). Un segundo usuario
  requiere insertarlo a mano en MongoDB.
- El modelo de roles es binario de facto: `admin` o no (`04` §2).
- La migración futura a OIDC/Google es **contenible**: `auth_service.get_current_user` es el
  único punto que el resto del sistema consume, y los controllers solo leen
  `current_user["role"]`. Reemplazar la emisión del token y el origen del usuario no obliga a
  tocar los otros cuatro módulos. Que hoy el rol se relea siempre desde la base
  (`auth_service.py:57`, ver `04` §1) facilita el cambio: el rol nunca dependió del token.
- Hasta que la migración ocurra, los defaults de `JWT_SECRET` y `ADMIN_PASSWORD` (D2) son un
  riesgo activo.

**Alternativas descartadas.** OAuth 2.0 con Google como proveedor de identidad: es el destino
declarado, diferido por costo de configuración y por no bloquear el desarrollo del núcleo del
sistema. Sesiones con cookie `HttpOnly` en vez de JWT en `localStorage`: más resistente a XSS,
descartado sin registro escrito (ver la brecha de `04` §1).

> ⚠️ **NO VERIFICADO:** que el diferimiento haya sido una decisión deliberada y no simplemente
> trabajo pendiente. Esta reconstrucción lo registra como decisión porque el sistema es
> coherente y está desplegado con autenticación local, no porque exista evidencia escrita.

> 🧭 **Enmienda (F2): el objetivo declarado pasa a ser el plan, con tres cambios.**
> 1. **`auth` deja de ser dueño de `users`.** La identidad vive en el módulo `users`; `auth`
>    solo verifica credenciales y emite tokens (ADR-013).
> 2. **El rol deja de ser un campo de texto libre** en el usuario y pasa a `users.access[]`
>    por plataforma (ADR-009).
> 3. **Google se integra verificando el `id_token` en el backend**, con restricción de dominio
>    (`04` §9.6). ~~Alta solo por invitación~~: **enmendado por ADR-015** (alta automática como lector). No se usa authorization code flow ni
>    se sincroniza el directorio de Workspace.
>
> Se mantienen: bcrypt, JWT HS256 para la sesión propia de este sistema, relectura del usuario
> en cada request (sin ventana de propagación). ~~El token en `localStorage`~~: **enmendado por ADR-016**, la sesión
> pasa a una cookie `HttpOnly` (F6 S3). La sesión interna nunca sale de este sistema; los tokens para otras
> plataformas son otro mecanismo, diseñado en F7 (`04` §10).

---

## ADR-007 · Organización modular por dominio (estilo NestJS) en FastAPI

**Contexto.** FastAPI no impone estructura. La convención más común de la comunidad es agrupar
por capa técnica (`routers/`, `models/`, `schemas/`, `crud/`), lo que dispersa un dominio en
cuatro carpetas.

**Decisión.** Agrupar por dominio: una carpeta por módulo con exactamente tres archivos de
nombre predecible (`*_entity.py`, `*_service.py`, `*_controller.py`), registrados en `main.py`
con `include_router`. El propio `implementation_plan_iter1.md` §3 lo rotula "NestJS-like".

**Consecuencias.**
- Todo lo de un dominio está en una carpeta. Cambiar establecimientos no abre `counterparts`.
- La estructura es **mecánicamente predecible**, que es lo que permite que la receta de
  `05` §1 sea seguible sin leer código existente — el requisito explícito para que un agente
  de IA extienda el sistema.
- Las responsabilidades por capa son claras y los límites, verificables por inspección de los
  imports (`05` §3).
- El vocabulario es de NestJS, no de FastAPI: un desarrollador Python puede buscar `routers/` y
  no encontrarlo. "Controller" y "entity" no son términos del ecosistema FastAPI.
- No hay inyección de dependencias real: los services son singletons instanciados al final de su
  archivo e importados directamente. Sencillo, pero no permite sustituirlos en tests sin
  `patch`.
- `analytics` rompe el patrón: no tiene `_entity.py`, porque no persiste entidades propias — y
  esa es exactamente la razón por la que sus dos endpoints quedaron sin `response_model` (D11).

**Alternativas descartadas.** La estructura por capas del tutorial de FastAPI: descartada por
dispersión. Arquitectura hexagonal con puertos y adaptadores: sobre-ingeniería para cinco
módulos CRUD con un solo adaptador de persistencia.

---

## ADR-008 · El frontend consume rutas relativas, sin URL de API configurable

**Contexto.** La SPA y la API se despliegan siempre juntas, detrás del mismo origen.

**Decisión.** Los componentes llaman `axios.get('/api/...')` con rutas **relativas**. El
enrutamiento lo resuelve un proxy: `server.proxy` de Vite en desarrollo
(`vite.config.js` → `http://backend:8000`), `location /api/` de Nginx en producción
(`nginx.conf` → `proxy_pass http://backend:8000`). **No existe `VITE_API_URL`.**

**Consecuencias.**
- Cero configuración de entorno en el frontend. El build es idéntico en dev y prod.
- Mismo origen en el navegador: CORS es irrelevante para el frontend propio, y el `allow_origins=["*"]`
  del backend solo afecta a clientes externos (`04` §5).
- Apuntar la SPA a otro backend exige cambiar el proxy, no el código — lo que es cómodo para
  desplegar y **incómodo para desarrollar el frontend contra un backend remoto**.
- El backend **no puede desplegarse en un dominio distinto** sin cambiar la configuración del
  proxy o introducir la variable que hoy no existe.
- No hay capa de cliente API en el frontend: cada componente construye su llamada. Catorce
  llamadas repartidas en seis componentes, sin un lugar único donde cambiar el prefijo si algún
  día se introduce `/api/v1` (`03` §3.1). Es el costo directo de esta decisión.

**Alternativas descartadas.** `VITE_API_URL` con URL absoluta: más flexible, exige build por
entorno y configuración de CORS real. Un módulo `src/lib/api.js` con una instancia de axios
configurada: compatible con esta decisión y mejor que el estado actual — no se hizo, y es lo que
convendría introducir junto con el versionado de la API.

> ✅ **Nota (F5):** la feature de usuarios creó `frontend/src/lib/api.js` solo para las
> pantallas nuevas, sobre el `axios` global (reutiliza la cabecera `Authorization` y el
> interceptor 401 de `App.jsx`). Los componentes existentes no se migran. Ver D19 en `05` §5.

---

> **ADR-009 a ADR-014 (F2).** Decisiones de la feature de gestión de usuarios, unidades y
> acceso centralizado. **Estado: aceptadas, pendiente de implementar** (se aprobaron el
> 2026-10-02). Hasta que cada fase las implemente y las verifique con tests, el código no las
> cumple; las secciones de `02`, `03` y `04` que las desarrollan llevan la marca `🧭 DISEÑO`.

## ADR-009 · Acceso por plataforma y roles; `iam` como plataforma lógica; `ScopeFilter` diferido

**Contexto.** El control de acceso actual es un `if` en un solo punto
(`establishments_controller.py:40`, `current_user.get("role") == "admin"`) y el rol es texto
libre en el documento de usuario. Resultado: cualquier autenticado escribe todo (D3) y el `PUT`
devuelve credenciales sin redactar (D4) (`04` §2). Además, el SLEP opera más de una plataforma
(`datos` y `selloverde`) y ninguna debería tener su propia gestión de usuarios.

**Decisión.**
1. Cada usuario tiene `access[]`: entradas `{platform_id, role, granted_at, granted_by}`, una
   por plataforma. Los roles válidos de cada plataforma salen de la colección `platforms`
   (`02` §9). Roles de `datos` y `selloverde`: `admin` (ver, editar y eliminar), `editor`
   (ver y editar) y `viewer` (solo ver).
2. **`iam` es una plataforma lógica** con el único rol `admin`. El admin global es quien tiene
   `iam/admin`. No hay campo booleano ni concepto nuevo. **`iam/admin` y `datos/admin` son
   roles distintos** (separación de funciones): solo `iam/admin` crea usuarios, gestiona
   unidades y accesos y ejecuta operaciones masivas.
3. La autorización se resuelve con una **dependencia de FastAPI**
   `require_access(platform, roles) -> AccessContext`, definida en `auth`. El controller recibe
   `AccessContext {user_id, role}`. **El service nunca recibe el usuario** (L3): sigue
   recibiendo booleanos como `include_sensitive`.
4. Matriz de `datos` en `04` §9.3. El rol `editor` ve las credenciales en claro igual que
   `admin`; solo `viewer` las recibe redactadas (lectura de la respuesta N10; confirmada por el usuario el 2026-10-06: esas credenciales son de uso público).
5. **El filtro de alcance por unidad (`ScopeFilter`) queda diferido** hasta el primer módulo que
   filtre datos por unidad. En esta feature no hay restricción de visibilidad por
   establecimiento ni por unidad: los roles limitan acciones, no filas.

**Consecuencias.**
- Cierra D3 y D4. Un `viewer` recibe `403` en toda escritura, y el `PUT` queda cubierto por test.
- Un usuario que solo tiene acceso a `selloverde` se autentica pero recibe `403` en `datos`;
  `GET /api/auth/me` devuelve `role: "none"` para él (contrato aditivo, `03` §8.2).
- Toda ruta declara `require_access` o está en una allowlist explícita; un test recorre
  `app.routes` para exigirlo (`04` §9.7).
- El rol sigue sin viajar en el token como fuente de verdad: se relee el usuario en cada
  request (`04` §1), así que revocar un acceso surte efecto en la siguiente petición.
- El `role` de la raíz del documento se mantiene como compatibilidad durante la migración y se
  retira después.
- Los 12 endpoints de datos existentes (establecimientos, contrapartes, métricas y analytics) cambian de `Depends(get_current_user)` a
  `Depends(require_access("datos", …))`. Es un cambio de comportamiento deliberado, no un
  refactor.

**Alternativas descartadas.** Librería de RBAC (casbin u otras): tres roles por plataforma se
resuelven con un `set`. Un booleano `is_global_admin`: crea un concepto paralelo al de acceso.
Un único rol por usuario: no sirve con varias plataformas. Implementar `ScopeFilter` ya: ningún
requisito de esta feature lo necesita y agregaría una capa sin problema que resolver.

---

## ADR-010 · Unidades jerárquicas y subrogancias

**Contexto.** Los funcionarios del SLEP pertenecen a una estructura organizacional de cinco
niveles (23 unidades hoy, `02` §9.2). Los nombres se repiten entre niveles («Gestión
Territorial» es subdirección y unidad), así que el nombre no sirve como identificador. La
jefatura puede ser reemplazada temporalmente.

**Decisión.**
1. Colección `units` con `level` estricto de 1 a 5, `code` único y estable, `parent_id` y
   **`ancestors` materializado** (ruta desde la raíz). Un subárbol se consulta con
   `{ancestors: <id>}` y un índice multikey; no se usa `$graphLookup` ni recursión.
2. Reglas de nivel: exactamente una unidad de nivel 1 sin padre; las de nivel 2 y 3 cuelgan de
   la de nivel 1; las de nivel 4 de una de nivel 3; las de nivel 5 de una de nivel 4. Una unidad
   de nivel 2 no tiene hijas. El nombre es único **entre hermanas** `(parent_id, name)`, no
   global. El nivel es el invariante; el nombre es un dato.
3. El service recalcula `ancestors` al crear o mover, y mover reescribe el de todo el subárbol.
   No se desactiva una unidad con usuarios activos ni con hijas activas.
4. **Seed** en `units_service.ensure_bootstrap_units()` desde una **constante del módulo**, no
   un `.json` (los `.json` de `Documentacion/` se ignoran en git, y este dato es de código).
5. **`subrogations` es una colección aparte**, propiedad del módulo `units`: el historial crece
   sin límite. La subrogancia «vigente» se calcula por fecha en la consulta; no hay jobs.
   **Solo da visibilidad y no transfiere permisos.**

**Consecuencias.**
- Un módulo es dueño de dos colecciones (`units`, `subrogations`). Es una excepción acotada a la
  convención de ADR-007, y se registra aquí.
- `units` no puede importar `users` (ADR-013): lo que necesita de `users` llega como parámetro
  calculado por el controller.
- Mover una unidad es una escritura multi-documento no transaccional. A esta escala (23
  unidades) el riesgo de dejar `ancestors` a medias es bajo y se mitiga recalculando en una
  sola pasada; si la jerarquía creciera, sería uno de los motivos para reabrir ADR-001.
- Los códigos de las 23 unidades son una propuesta validada por el usuario.

**Alternativas descartadas.** Solo `parent_id` con consulta recursiva: obliga a `$graphLookup`
o a varias lecturas por subárbol. Árbol anidado embebido en un documento: no se puede indexar
por unidad ni actualizar un nodo sin reescribir el árbol. Subrogancia embebida en la unidad:
el array crece sin techo. Un job que active y cierre períodos: «vigente» por fecha no lo necesita.

---

## ADR-011 · Vínculo opcional entre contraparte y usuario (enmienda a ADR-002)

**Contexto.** Una contraparte es una asignación `(rbd, role, origin, persona)`; la persona puede
ser o no usuario de la plataforma. Saber cuáles lo son permite, por ejemplo, ofrecerles acceso.

**Decisión.** `counterparts` gana `user_id: Optional[str] = None`. El vínculo **nunca es
obligatorio**. Un usuario puede estar vinculado a muchas contrapartes (un profesional del SLEP
atiende varios establecimientos). El backfill de los datos existentes es un script con modo
dry-run por defecto que empareja por correo normalizado; los casos ambiguos y los registros sin
correo se reportan y no se vinculan. `counterparts_service` valida el `user_id` a través de
`users_service` (L5).

**Consecuencias.** **ADR-002 sigue vigente:** se modela la relación y no la persona; el vínculo
es una referencia opcional, no una entidad «persona». La respuesta de contrapartes expone solo
`user_id`, nunca datos del usuario. El campo es no-breaking (`03` §4). La duplicación de
datos de contacto entre `counterparts` y `users` no se resuelve aquí.

**Alternativas descartadas.** Colección `personas` y tabla de asignaciones (descartada en
ADR-002, sigue siendo sobre-ingeniería). Hacer obligatorio el vínculo: la mayoría de las
contrapartes de establecimiento no serán usuarios. Fusionar contrapartes y usuarios: mezcla
una asignación con una cuenta.

---

## ADR-012 · Primer acceso por correo y módulo de envío `mail_service`

**Contexto.** La contraseña no debe viajar por correo, y las altas serán masivas (CSV). El
sistema no envía correo hoy. El cliente OAuth de Google (`GOOGLE_CLIENT_ID`,
`GOOGLE_CLIENT_SECRET`) ya existe para el login.

**Decisión.**
1. **Primer acceso y restablecimiento con un enlace de un solo uso.** Colección `auth_tokens`
   (propiedad de `auth`) con `purpose` `invite` o `reset`. El token es
   `secrets.token_urlsafe(32)`, viaja solo en el correo y en la base se guarda su
   `sha256`. Un índice TTL sobre `expires_at` borra los vencidos. Emitir un token nuevo
   invalida el anterior del mismo usuario y propósito (✅ F4: **un único documento por
   `(user_id, purpose)`, reemplazado con un `upsert`**, de modo que invalidar y emitir son una sola operación
   atómica). El canje es una actualización condicional
   atómica (`used_at: null` y `expires_at > ahora`). Todo fallo de canje responde igual.
2. El enlace lleva el token en el **fragmento** (`/definir-contrasena#token=…`) para que no
   llegue a logs de servidor ni a la cabecera `Referer`.
3. **Si el envío falla, el alta no se revierte.** El usuario queda `invited`, la respuesta lo
   informa y el error se guarda en `users.invitation.last_error`, visible para el admin, que
   puede reenviar. En altas masivas las invitaciones salen después de responder
   (`BackgroundTasks`, que corre en el proceso y no es una cola): 200 envíos seguidos no caben en
   el `proxy_read_timeout 120s` de nginx.
4. > ✅ **Enmendado por ADR-017 (2026-10-23):** en producción los correos salen por **SMTP**; el modo
   > `gmail` descrito aquí sigue implementado como alternativa.

   **Los correos salen con Gmail API**, reutilizando el cliente OAuth existente. Una casilla
   remitente dedicada da su consentimiento **una sola vez** con el scope
   `https://www.googleapis.com/auth/gmail.send`, mediante un script de `backend/scripts/`; el
   refresh token se guarda como secreto (`GMAIL_REFRESH_TOKEN`) y nunca en un archivo del repo.
5. **`mail_service` es infraestructura, no dominio:** `backend/app/mail/mail_service.py`, al
   nivel de `database/`, con un único método `send(to, subject, html, text)`. No sigue la regla
   de los tres archivos. Ningún módulo de dominio sabe que existe Gmail; en los tests se
   mockea `mail_service`, como hoy se mockea `db_service`.
6. Dependencias: `httpx` (asíncrono) para la llamada REST a `users.messages.send` **y** para renovar el access
   token. El mensaje se arma con `email.message.EmailMessage`. **No se agrega `google-api-python-client`**: es una
   dependencia grande para una llamada.
   > ✅ **Enmienda (F4, 2026-10-09).** El borrador decía `google-auth` para el refresco. Se implementó con
   > `httpx` directamente contra `oauth2.googleapis.com/token`: `google.auth.transport.requests` exige además
   > `requests` y un hilo aparte (el refresco es síncrono), y aquí es una sola petición POST. El access token
   > se cachea hasta su vencimiento y un `401` de Gmail lo renueva una vez. `google-auth` entra en F6, donde
   > sí hace falta (verificar el `id_token`).

7. **Se desarrolla antes de tener credenciales (decisión del 2026-10-02).** El remitente será
   una cuenta aparte que se configura después. Por eso `mail_service` tiene dos modos,
   elegidos por `MAIL_MODE` (obligatoria, sin default): `gmail` (envío real; exige
   `GMAIL_SENDER_ADDRESS`, `GMAIL_REFRESH_TOKEN`, `GOOGLE_CLIENT_ID` y `GOOGLE_CLIENT_SECRET`) y
   `console` (escribe el mensaje, con su enlace, en el log; solo para desarrollo). El arranque
   **rechaza `console` si `PUBLIC_BASE_URL` no apunta a `localhost` o `127.0.0.1`**, de modo que
   no pueda quedar activo en producción sin querer. El código y los tests no dependen de
   credenciales (los tests mockean `mail_service`); pasar a `gmail` es solo configuración.
   Cada variable pasa a ser obligatoria en la fase que la usa, no antes.
8. **No hay un endpoint genérico de envío de correo.** Un endpoint que reciba destinatario y
   cuerpo sería un relay abierto sobre la casilla del SLEP. El envío está acoplado a dos
   operaciones del admin global: crear un usuario (`POST /api/users`, `bulk-create`) y
   `POST /api/users/{id}/invitation` (reenvío) o `…/password-reset`. Ambas toman el correo del
   usuario desde su documento, emiten el token y arman el mensaje con **plantillas HTML y de
   texto** que viven en `auth` (con los datos del usuario escapados). `mail_service.send` solo
   lo invoca el código de dominio.

**Consecuencias — riesgos operativos que quedan escritos.**
- **La pantalla de consentimiento del cliente OAuth debe ser de tipo *Internal*.** Si fuera
  *External* en estado *Testing*, Google caduca el refresh token a los 7 días.
- **Si cambia la contraseña de la casilla remitente, Google revoca los tokens con scopes de
  Gmail** y el envío falla hasta repetir el consentimiento. El diseño lo tolera (usuarios
  `invited` y reenvío), pero el fallo queda en el log y en `users.invitation.last_error`.
- **El refresh token da permiso para enviar correo en nombre de la casilla.** Se trata con el
  mismo cuidado que `JWT_SECRET`. Una casilla personal no sirve: al irse su dueño se corta el
  envío para todos.
- Las tareas de la consola de Google y de Workspace las hace una persona, no el código; el
  checklist está en `07` §9.
- Cuotas de Gmail: el envío masivo se limita a 200 por lote (constante) y se hace en serie.

**Alternativas descartadas.** Enviar la contraseña (o una temporal) por correo: contradice el
requisito. SMTP con contraseña de aplicación: otra credencial de larga vida, sin el alcance acotado
que da el scope `gmail.send` (**descartada aquí, adoptada después en ADR-017** al fallar el consentimiento
OAuth; esa decisión asume el riesgo y lo mitiga). Cuenta de servicio con delegación a nivel de dominio: no
tiene refresh token que caduque, pero exige un permiso de administrador de Workspace sobre
todo el dominio, más amplio que el de una casilla; es la alternativa a evaluar si la gestión
del refresh token resultara costosa. Un proveedor externo (SendGrid y similares): otro
contrato y otro secreto para un volumen bajo.

---

## ADR-013 · Dirección de dependencias entre los módulos de la feature

**Contexto.** L5 permite que un service importe a otro solo hacia abajo y sin ciclos. La feature
introduce dos pares que se necesitan mutuamente: `users ↔ units` (`users` valida `unit_id`;
`units` necesita contar usuarios activos al desactivar una unidad y validar jefatura y
subrogante) y `users ↔ auth` (la invitación escribe `auth_tokens`, de `auth`; `auth` lee
usuarios).

**Decisión.** Un grafo acíclico, de arriba hacia abajo:

```
auth → users → units → audit
            ├→ platforms → audit
            ├→ establishments
            └→ audit
counterparts → users
mail (infraestructura) ← auth
```

1. **`auth → users`.** `auth` importa `users_service`; `users` no importa `auth`. La invitación
   no la emite `users`: la orquesta `auth_service.invite_many`, que el controller de `users`
   llama después de `users_service.create_many`. Las altas del seed y del bootstrap usan
   `create_many` sin invitación.
2. **`users → units`.** `users_service` importa `units_service` (valida que la unidad exista y
   esté activa, y obtiene los ids de un subárbol para filtrar). `units_service` **no importa
   `users`**: lo que necesita de usuarios llega como **parámetro que calcula el controller**
   (por ejemplo `units_service.deactivate(unit_id, active_users=n)`), el mismo patrón que
   `include_sensitive`.
3. `users` importa `platforms` (validar roles), `establishments` (validar `rbd`) y `audit`.
   `audit` no importa a nadie. `counterparts → users` valida `user_id`.
4. Un test recorre los imports de `backend/app` y falla ante un ciclo o una arista no
   declarada aquí. ✅ **F4:** `test_BE45_module_dependency_graph.py` (no existía hasta F4). Se aplica a
   services y entities; los controllers sí pueden importar `auth` (para `require_access`) y los services de
   otros módulos. Excepción conocida desde F3: `auth_service.py` importa `fastapi`, porque `require_access`
   (una dependencia de FastAPI) vive ahí; el test la declara explícitamente.

**Consecuencias.** Dos controllers (`units`, `auth`/`users`) componen la llamada a dos services
en lecturas simples; es el costo de no tener ciclos. Cada nuevo módulo de dominio debe
agregarse a este grafo en su ADR.

**Alternativas descartadas.** Imports dentro de funciones para ocultar el ciclo (lo esconde, no
lo resuelve). Fusionar `units` y `users` (mezcla dos dominios con ciclo de vida distinto).
Duplicar el conteo de usuarios dentro de `units` (rompe la propiedad de la colección `users`,
C2). Que `users` emita las invitaciones (haría que `users` importe `auth`).

---

## ADR-014 · Auditoría y rate limiting sin infraestructura nueva

> **Estado:** aprobada por el usuario el 2026-10-06. ✅ **Implementada y verificada en F4** (2026-10-09),
> también contra una MongoDB real desechable.

**Contexto.** `04` §7 registra que no hay ninguna auditoría y que el login admite intentos
ilimitados. Para un sistema de identidad, saber quién dio acceso a quién es un mínimo.

**Decisión.**
1. Colección **`audit_log`**, módulo `audit` de tres archivos. Solo se agregan registros: el
   service no expone ninguna operación que edite o borre. `changes` jamás contiene hashes,
   contraseñas ni tokens. Toda operación masiva comparte un `bulk_id`. Si la escritura de
   auditoría falla, el cambio ya hecho **no se revierte** (no hay transacciones multi-colección
   en este diseño); se registra en nivel CRITICAL y la respuesta lo indica.
2. **Rate limiting** en login, restablecimiento, reenvío y canje de enlaces, con contadores en
   una colección **`rate_limits`** con índice TTL, compartida entre los 2 workers de Gunicorn.
   **Sin Redis.** El límite es por cuenta **e** IP (no bloquea globalmente la cuenta, para que
   un tercero no pueda dejarla inutilizable), responde `429` con `Retry-After` y trata igual a
   las cuentas inexistentes. La IP sale de `X-Forwarded-For`, que nginx ya envía
   (`frontend/nginx.conf:32`); el backend la confía solo desde la red interna
   (`--forwarded-allow-ips` en el comando de Gunicorn).

**Consecuencias.** Dos colecciones nuevas. Un cambio en `Dockerfile.prod` (regla 3). Los límites
efectivos son por cuenta+IP; una IP compartida (por ejemplo, la de una oficina) comparte contador.

> ✅ **Valores y decisiones de implementación (F4).** Ventana fija. Login: 5 fallos por (cuenta + IP) y 30 por
> IP en 15 min; canje: 10 fallos por IP en 15 min; reenvío y restablecimiento: 5 por destinatario y 60 por
> administrador en 1 h. El límite se evalúa antes de verificar la contraseña. **Fail-open:** si `rate_limits`
> no responde, el limitador no bloquea y deja un `ERROR` (la autenticación depende de esa misma base).
> `--forwarded-allow-ips "*"` en Gunicorn es seguro solo porque el backend **no publica puerto** en
> `docker-compose.prod.yml` (un test lo fija). La auditoría se escribe desde los *services* (`users`, `units`,
> `platforms`, `auth`), que ya conocen el antes y el después; su aviso de fallo viaja en la cabecera
> `X-Audit-Status` mediante un middleware ASGI puro, porque `BaseHTTPMiddleware` ejecuta el endpoint en otra
> tarea y no vería la marca.

**Alternativas descartadas.** Redis (prohibido para esta feature, una pieza más que operar).
Contadores en memoria de cada worker (el límite efectivo se multiplica por el número de
workers). Bloqueo de la cuenta tras N fallos (permite denegación de servicio dirigida).
Auditar lecturas (volumen sin requisito que lo pida; única excepción: `vault.reveal`, ADR-021).

---

## ADR-015 · Login con Google y alta automática como lector (enmienda ADR-006 y ADR-009)

**Contexto.** ADR-006 y ADR-009 fijaban «Google solo para quien ya existe en `users` (sin auto-provisión)».
La decisión C24 la cambia: el responsable quiere que cualquier persona de la organización entre sin que
un administrador la cree antes, y que la plataforma `datos` (contenido público dentro de la organización)
sea de lectura para todos. Se acepta de forma consciente que el dominio incluya estudiantes y cuentas de
servicio (N16, N18).

**Decisión.**
1. `POST /api/auth/google` verifica el `id_token` en el backend (`google-auth`; firma, `aud`, `exp`,
   `iss`, `email_verified`, `hd` y dominio del correo, `iat` ≤ 5 min). Nada de authorization code flow,
   nonce con estado ni sincronización del directorio.
2. **Alta automática (G1):** quien entra con una cuenta del dominio y no existe obtiene `status: active`,
   `access: [{datos, viewer}]` y pertenencia **sin asignar** (`is_slep_staff: null`, G2: no se asigna
   unidad, establecimiento ni cargo a nadie, ni siquiera a los directores). El rol sale del servidor,
   nunca del token de Google. Pasa por el pipeline de `users_service` (`create_many`), sin segunda ruta
   de creación, y se audita como `user.autoprovision`.
3. **`GOOGLE_AUTO_PROVISION`** (`true`/`false`) es obligatoria y **sin default**: activar el alta
   automática en un despliegue es una decisión explícita. En producción la activa el responsable, no el
   código ni el agente.
4. **`is_slep_staff` admite `null`** (sin asignar) con el invariante «`null` ⇒ sin `unit_id`, `rbd` ni
   `positions`». Un usuario ya asignado no vuelve a `null`. El alta manual y el CSV siguen exigiendo
   asignación (`UserCreate`); solo el alta automática usa `UserCreateUnassigned`.
5. La sesión sale de `_issue_token`, igual que el login con contraseña.

**Consecuencias.**
- **Pertenecer al dominio no significa ser funcionario (G4).** Todo recurso no público se protege con un
  acceso explícito por plataforma lógica, nunca con el dominio del correo ni con `is_slep_staff`.
- Un correo del dominio basta para tener cuenta: el límite por IP (30 rechazos en 15 min) es la única
  barrera contra el abuso de `/api/auth/google`.
- Las cuentas sin asignar se listan con `GET /api/users?assignment=unassigned`; la interfaz de ese filtro
  queda fuera de F6 (N17).
- **Condiciones para activar el alta automática en producción:** SEC-1 a SEC-6 aplicados y en verde, y el
  retiro de `licenses` (N15, **hecho**: `04` §9.6). La activación la hace el responsable.
- Dependencias nuevas: `google-auth` y `requests` (el transporte HTTP que exige su verificación).

**Alternativas descartadas.** Alta solo por invitación (lo reemplaza C24). Asignar unidad o cargo por el
dominio, por el correo o por el claim `hd` (el dominio no distingue funcionarios de estudiantes). Rol
tomado de una claim del token. Flujo de authorization code con servidor de sesiones. Nonce con estado.

---

## ADR-016 · Sesión en cookie `HttpOnly` en lugar de `localStorage` (enmienda ADR-006)

**Contexto.** El JWT vivía en `localStorage` y se enviaba como `Authorization: Bearer`. Cualquier XSS en la SPA
lo exfiltra (`04` §1, brecha registrada). SEC-6 (CSP) y SEC-3 (revocación) acotan el daño, pero solo la cookie
`HttpOnly` elimina el robo del token. Precondiciones cumplidas: SEC-5 aplicado (sin CORS) y SPA y API de
**mismo origen** (ADR-008).

**Decisión.**
1. `_issue_token` (único punto de emisión) entrega el JWT en `Set-Cookie: slep_session` con `HttpOnly`,
   `SameSite=Strict`, `Path=/api`, `Max-Age` = vigencia y `Secure` según el esquema de `PUBLIC_BASE_URL`. El
   cuerpo ya no lleva el token: `{expires_in}`.
2. `get_current_user` acepta la cabecera `Authorization: Bearer` (clientes no navegador, tiene prioridad) o la
   cookie. Con cookie, las peticiones que no son de solo lectura exigen `Origin == PUBLIC_BASE_URL`
   (`403 untrusted_origin`). No se agregan tokens CSRF ni un middleware propio.
3. `POST /api/auth/logout` revoca las sesiones (`sessions_revoked_at`) y borra la cookie; responde 204 aunque
   no haya sesión, salvo un `Origin` ajeno con cookie (403).
4. El frontend no guarda ni lee ningún token; `App` pregunta `GET /api/auth/me` al cargar y purga el `token`
   antiguo de `localStorage`.

**Consecuencias.**
- Un XSS ya no puede llevarse el token, aunque aún puede actuar como la persona mientras la página esté
  abierta (por eso la CSP sigue importando).
- **`PUBLIC_BASE_URL` debe ser exactamente el origen que ve el navegador** (esquema, host y puerto): si no,
  toda escritura da `403`. En desarrollo hay que entrar por `http://localhost:5173`, no por `127.0.0.1`.
- Las sesiones abiertas antes del cambio (token en `localStorage`) dejan de servir: **todos vuelven a iniciar sesión una vez**.
- Los consumidores que leían `access_token` del cuerpo de `/login` deben leer la cookie o migrar. No hay
  versionado de API (D10): es un cambio de contrato **breaking** para ellos; no se conocen otros consumidores
  que el frontend.
- `SameSite=Strict` implica que un enlace desde otro sitio (p. ej. el correo de invitación) llega sin cookie en la
  primera navegación: la SPA vuelve a preguntar `/me` y, si hace falta, muestra el login. No afecta al flujo de
  invitación (el token va en el fragmento y no hay sesión previa).

**Alternativas descartadas.** Seguir con `localStorage` + CSP (no cierra la clase). Tokens CSRF con estado o
doble envío de cookie (más piezas; `SameSite=Strict` + `Origin` cubren el caso a esta escala). Cookie de
dominio padre (F7 lo diseña aparte, `04` §10). Refresh tokens (fuera de alcance, §6 del prompt de F6).

---

## ADR-017 · Envío de correo por SMTP con contraseña de aplicación (enmienda ADR-012)

> **Estado: ✅ implementado (2026-10-23).** `MAIL_MODE` admite `smtp`, `gmail` y `console`. Código en
> `mail_service.py` (`_send_smtp`, `_smtp_deliver`) y `config.py` (`_validate_smtp`); tests en BE42, BE43 y BE59.
> Falta la parte manual de la casilla (`07` §9) y probar la salida por el puerto 587 desde el servidor.

**Contexto.** El ADR-012 eligió Gmail API (scope `gmail.send`) porque su credencial solo puede enviar. Al
configurar la casilla `correos.automaticos@slepllanquihue.cl` el consentimiento OAuth de escritorio falló con
`redirect_uri_mismatch`, y una prueba directa con `smtp.gmail.com:587` y una contraseña de aplicación envió
el correo sin más pasos. El volumen es bajo (altas de usuarios y restablecimientos) y la casilla es dedicada y
casi vacía.

**Decisión.**
1. **En producción los correos salen por SMTP** con una contraseña de aplicación de la casilla remitente.
   `MAIL_MODE` pasa a tener tres valores: `smtp`, `gmail` y `console`. **No se retira el modo `gmail` ni
   `backend/scripts/gmail_consent.py`**: quedan implementados y probados como salida si el administrador de
   Workspace desactiva las contraseñas de aplicación.
2. **Variables con `MAIL_MODE=smtp`**, todas obligatorias y sin default (D2): `SMTP_HOST`, `SMTP_PORT`,
   `SMTP_USERNAME`, `SMTP_PASSWORD` (**secreto**) y `SMTP_SENDER_ADDRESS`. Con `smtp` no se exigen las
   variables `GMAIL_*` ni `GOOGLE_CLIENT_SECRET`. Se declaran en los cuatro archivos (`config.py`,
   `docker-compose.yml`, `docker-compose.prod.yml`, `.env.production.template`; un test lo verifica) y se
   evalúan para `deploy.sh`.
3. **TLS siempre.** Puerto `587` con `STARTTLS` o `465` con TLS implícito; otro puerto impide el arranque. Se usa
   `ssl.create_default_context()`, que verifica el certificado.
4. **Sin dependencias nuevas.** `smtplib` de la biblioteca estándar dentro de `asyncio.to_thread` (la llamada
   es bloqueante) y con `timeout` explícito. No se agrega `aiosmtplib`.
5. **Mismo contrato que `gmail`.** Se conserva la validación de saltos de línea en `to` y `subject`, el armado con
   `EmailMessage` (texto y HTML) y los códigos de `MailError`: `SMTPAuthenticationError` → `mail_auth_failed`,
   tiempo agotado → `mail_timeout`, cualquier otro fallo → `mail_send_failed`. Ni el log ni
   `users.invitation.last_error` llevan la respuesta del servidor ni credenciales. Los dominios de
   `users`/`auth` no cambian: no saben qué transporte se usa.

**Consecuencias — riesgos operativos que quedan escritos.**
- **La contraseña de aplicación no distingue enviar de leer.** Da acceso SMTP **e IMAP**. La carpeta Enviados
  guarda las invitaciones, cada una con su enlace de un solo uso (72 h de vigencia): quien obtenga la contraseña
  podría canjear uno vigente. Con Gmail API esa carpeta quedaba fuera de alcance. **Mitigación obligatoria:**
  deshabilitar IMAP en la casilla y no usarla para nada más.
- Exige **verificación en dos pasos** en la cuenta. Si un administrador de Workspace desactiva las contraseñas
  de aplicación, o si cambia la clave de la cuenta, el envío falla con `mail_auth_failed`: se genera una
  contraseña nueva y se actualiza `SMTP_PASSWORD`, o se pasa a `MAIL_MODE=gmail`. Los usuarios quedan
  `invited` y el admin reenvía, igual que en ADR-012.
- El servidor de producción debe poder **salir por el puerto 587**. La prueba con `smtp.gmail.com:587` se hizo
  desde un equipo de desarrollo, no desde el servidor.
- `SMTP_PASSWORD` se trata como `JWT_SECRET`: solo en el `.env` del servidor, nunca en el repo, en un log ni en
  un chat. Los scripts de prueba que la contengan no se versionan.
- La cuota diaria de la cuenta de Workspace sigue acotando el envío; el tope de 200 por lote y el envío en serie
  se mantienen.
- Se evita el consentimiento OAuth, la pantalla de tipo *Internal* y la caducidad a 7 días del refresh token.

**Alternativas descartadas.** Mantener solo Gmail API: credencial acotada, pero el consentimiento bloqueó el
despliegue y el volumen no lo justifica por ahora. Retirar el modo `gmail`: se pierde la salida si las
contraseñas de aplicación dejan de estar permitidas. `aiosmtplib`: una dependencia más para una llamada que
`asyncio.to_thread` resuelve. Un proveedor externo (SendGrid y similares): otro contrato y otro secreto.

## ADR-018 · El tablero de matrícula recibe datos por establecimiento y año, no gráficos calculados

**Estado:** aceptada (2026-10-23). Cierra D6 (año fijo) y D11 (sin `response_model`) para el tablero nuevo.

**Contexto.** El tablero rediseñado necesita filtros cruzados (comuna, tipo, área, jardines), un selector de
año con comparación y animaciones al filtrar. `GET /api/analytics/charts` entrega series ya agregadas para
2026: cada filtro o año nuevo exigiría otro endpoint o parámetro, y el año está fijo en el código. Además,
cada indicador tiene datos para años distintos (matrícula 2022–2026, asistencia solo 2025, docentes solo
2026) y el conjunto de establecimientos cambia entre años (jardines desde 2025, cierres futuros).

**Decisión.** `GET /api/analytics/enrollment` (`response_model=EnrollmentDataset`) entrega los
establecimientos (con `status` y `closed_year`), **un punto por establecimiento y año** y, por indicador,
los años que tienen dato. El navegador calcula totales, filtros y comparaciones.
- Los años salen de `metrics`; nada está fijo.
- `None` es «sin dato» y se distingue del 0. En la carga inicial un 0 en docentes, asistentes o asistencia
  era «sin dato»; en matrícula el 0 es real.
- Un dato parcial lleva su corte (`enrollment_as_of`, `attendance_as_of`, AAAA-MM). El tablero muestra el
  corte y no mezcla años: si un indicador no tiene dato en el año elegido lo dice y ofrece el último disponible.
- Un establecimiento cerrado no se borra (`status: "closed"`, `closed_year`); deja de tener registros en años
  posteriores. «Establecimientos del año» = con registro de métricas ese año.

**Consecuencias.** A esta escala (78 establecimientos × 5 años) la respuesta pesa unos 15 KB; con diez veces
más sigue siendo razonable. Si la red creciera dos órdenes de magnitud, el cálculo vuelve al servidor con
los mismos filtros como parámetros. El endpoint expone nombres y métricas, nunca campos sensibles: lo puede
leer `viewer`. `/kpis` y `/charts` se retiraron el 2026-11-02 (ADR-019).

**Alternativas descartadas.** Parametrizar `/charts` con año y filtros: un endpoint por combinación y
latencia en cada clic. Un motor de BI embebido (Metabase, Superset): evaluado en la iteración de diseño;
queda para el futuro constructor de tableros, no para este.

## ADR-019 · Cada colección tiene un módulo dueño; la lógica compartida vive en él

**Estado:** aceptada (2026-11-02). Aplica L11 y refuerza ADR-013.

**Contexto.** `test_BE45` vigila los `import` entre módulos, pero tres lecturas cruzaban la frontera sin
importar nada: `analytics` leía las colecciones `establishments` y `metrics` con `db_service.db.…`, `metrics`
leía `establishments` para validar el `rbd`, y la lógica de migración de conectividad (dominio de
`establishments`) vivía en `database/`, que cualquiera puede importar. Era acoplamiento invisible: cambiar un
campo de `establishments` podía romper `analytics` sin que ninguna prueba lo dijera.

**Decisión.**
1. Cada colección tiene **un** módulo dueño (mapa en `test_BE63`); los demás la consumen por su servicio (L5).
2. `analytics` solo conserva `/enrollment` y lo arma con `establishments_service.list_for_enrollment()` y
   `metrics_service.find_all()`. Se retiran `/kpis`, `/charts` y `Dashboard.jsx` (cambio de contrato, D10;
   sin cliente conocido).
3. `metrics` valida el establecimiento con `establishments_service.existing_rbds`. Aristas nuevas en
   `test_BE45`: `metrics → establishments` y `analytics → establishments, metrics`.
4. La migración de conectividad pasa a `establishments/connectivity_service.py` (L11).
5. **Excepción declarada:** `database/` crea los índices de todas las colecciones y siembra la carga inicial;
   `database/seed_service.py` importa `establishments.connectivity_service` (función pura). Sacar la siembra a
   una capa de arranque propia se difiere: funciona, corre una vez y toca el punto único de falla
   `database_service.py`. Cuando se vuelva a tocar la siembra, `shortcut:` mover a `app/bootstrap/`.

**Consecuencias.** `test_BE63` falla si un módulo nuevo usa una colección ajena o si `database` importa un
módulo de dominio no declarado. El tablero de matrícula sigue igual para el usuario. Quien consumía `/kpis` o
`/charts` recibe `404`. Quedan fuera de esta decisión, por diseño, el versionado de la API y los permisos por
recurso: se resuelven con el primer módulo que los necesite (catálogo de proyectos).

**Alternativas descartadas.** Un `utils/` compartido para la migración de conectividad (prohibido por L11).
Mover la siembra ahora a `bootstrap/` con métodos `seed_*` por servicio: churn sin beneficio inmediato y sobre
el componente más sensible. Un contenedor de tareas programadas y un motor de permisos genérico: sin primer
consumidor, serían infraestructura sin uso.

---

## ADR-020 · La app móvil es la misma SPA instalada como PWA, con datos offline de solo lectura

**Estado:** aceptada (2026-11-03). **Fase 0 implementada** (shell instalable y diseño adaptativo). Las fases 1 a 3
llevan la marca `🧭 DISEÑO` hasta que se implementen y un test las verifique.

**Contexto.** Quien trabaja en terreno (territoriales, visitas a escuelas rurales) consulta fichas desde el
teléfono y a menudo sin buena señal. La interfaz era de escritorio (sidebar fijo de 72 o 288 px, directorio como
`<table>`) y no había manifest, service worker ni almacenamiento local de datos. El dataset completo (78
establecimientos con fichas, contrapartes, métricas, conectividad e impresoras) pesa ≈210 KB sin comprimir
(`backend/establishments.json`), así que no hace falta sincronización incremental ni paginación.

**Decisión.**
1. **Una sola SPA adaptativa**, no un shell `/m`. Mismas rutas; bajo `lg` (1024 px) `AppLayout` pinta una barra
   inferior en vez del sidebar y `Directory` pinta tarjetas en vez de tabla. El corte lo decide `useIsDesktop`
   (`lib/useMediaQuery.js`), que sin `matchMedia` devuelve «escritorio». Los componentes móviles son propios; lo
   que se comparte es la ruta y los datos. En el teléfono la prioridad es el dato: el tablero muestra las cuatro
   tarjetas en 2×2 y pliega los filtros; las pestañas de la ficha son solo ícono (el nombre queda como texto para
   lectores de pantalla y `title`); y «Cerrar sesión» sale de la barra inferior y pasa al menú de cuenta del header
   (la sesión vence a las 3 h, así que no hace falta tenerlo a un toque).
2. **PWA con `vite-plugin-pwa`** (`generateSW`, `registerType: 'prompt'`). El service worker precachea solo el
   shell (JS, CSS, HTML, íconos). **`/api` nunca pasa por el service worker** (`navigateFallbackDenylist`, sin
   rutas de runtime): ninguna respuesta autenticada queda en Cache Storage. La actualización espera a que la
   persona la acepte (aviso con botón «Actualizar»), porque recargar sola podría perder una edición en curso.
3. 🧭 **Offline de solo lectura (fase 1).** `GET /api/sync/snapshot` (aditivo, con `ETag` y `304`) entrega
   establecimientos, contrapartes y métricas de una vez; el cliente lo guarda en IndexedDB y el Directorio y la
   Ficha leen de ahí (primero lo guardado, revalidación en segundo plano, «Actualizado hace X»). El módulo `sync`
   compone los servicios dueños de cada colección (ADR-013, ADR-019). Editar exige conexión.
4. 🧭 **Datos sensibles.** El snapshot **omite `connectivity.ssid_password` para todo rol**: se ve solo con
   conexión (`04` §3 redacta por rol en el servidor; un teléfono perdido no debe filtrar credenciales). Cerrar
   sesión borra el snapshot.
5. 🧭 **Arranque sin red.** `App.jsx` hoy llama a `handleLogout()` ante *cualquier* error de `/api/auth/me`; sin
   red eso manda al login. Se distinguirá el error de red (sin `response`) del `401`: sin red se abre con la
   identidad guardada y un plazo máximo desde la última sincronización.

**Consecuencias.** `nginx.conf`: `sw.js`, `registerSW.js`, `index.html` y `manifest.webmanifest` salen con
`Cache-Control: no-cache` (por `expires -1`, que no rompe la herencia de las cabeceras de seguridad) y la CSP
pasa a `worker-src 'self' blob:`. Sin eso un `sw.js` cacheado un año nunca se actualizaría. Dependencias nuevas
(`vite-plugin-pwa`, `workbox-build`, `workbox-window`): rebuild de la imagen del frontend; sin variables de entorno
nuevas. El primer acceso descarga ≈2,1 MB (todo el JS va en un solo chunk de 1,9 MB; separar `maplibre-gl` y
`recharts` queda pendiente). Los tests simulan el ancho con `window.innerWidth` (`setup.js`, `test_FE25_*`).
Verificado en la fase 0: build, service worker activado en Chrome con el shell precacheado y apertura sin red de
`/establecimientos/7722` (que hoy termina en `/login`, punto 5).

> ⚠️ NO VERIFICADO: las cabeceras de `nginx.conf` contra un Nginx real (el demonio de Docker no estaba
> disponible al implementar). Comprobación en `07` §12.

**Alternativas descartadas.** Un shell `/m` aparte: duplica cada cambio de la ficha, los enlaces dejan de ser
universales (tablets, horizontal, ventanas angostas) y los tests actuales no cubren esas pantallas. Cola de
ediciones sin conexión: exige resolver conflictos y reautenticar al reenviar (la sesión dura 3 h y no tiene
refresh); queda como fase 3 opcional. Cachear `/api` con Workbox en tiempo de ejecución: dejaría respuestas
autenticadas (y credenciales de admin) en Cache Storage, sin la redacción por rol. `registerType: 'autoUpdate'`:
recarga sin avisar y puede perder una edición en curso.

---

## ADR-021 · Acceso por recurso con concesiones explícitas; temas del portal y bóveda de credenciales

**Estado:** aceptada (2026-11-09). ✅ **Fases 1 a 4 implementadas** (la 4: solo la concesión por unidad; el permiso `manage` y las vistas por unidad siguen diferidos) (módulos `access`, `vault` y `portal`, `/api/v1/access/grants` y
`/api/v1/establishments/{rbd}/vault`, `test_BE64_*` y `test_BE65_*`; la pestaña Bóveda de la ficha y `/configuracion/accesos` también (`test_FE26_*`); el portal en `/api/v1/portal` y `/portal` (`test_BE66_*`, `test_FE27_*`)). Enmienda ADR-009 (punto 5, `ScopeFilter` diferido),
enmienda ADR-014 (una excepción de lectura auditable) y cierra la deuda que ADR-019 dejó abierta («los permisos
por recurso se resuelven con el primer módulo que los necesite»).

**Contexto.** El SLEP quiere **un** portal de recursos (tableros, planillas, aplicaciones) ordenado por área
temática, con recursos que solo ven ciertas personas. La ficha del establecimiento necesita además una **bóveda**
para credenciales (la clave SIGE y otras) que solo ven personas elegidas, del SLEP o del propio establecimiento.
Después vendrán vistas de datos de finanzas, compras, personas, gestión territorial y mantenimiento, también
restringidas por unidad.

Hoy el acceso es **un rol por plataforma** (`access[]`, ADR-009): limita acciones, no filas ni recursos. Toda
persona del SLEP tiene cuenta en el dominio de Google y, al entrar por primera vez, queda como `datos/viewer` sin
unidad asignada (ADR-015, `google_service.py:105-120`). Por eso **tener rol en la plataforma no dice nada sobre
quién debe ver un recurso protegido** (G4).

**Decisión.**

1. **Dos capas.** El rol por plataforma (ADR-009) sigue siendo la puerta de entrada. Encima, cada recurso del
   portal tiene `visibility`:
   - **`org`:** lo ve toda cuenta con acceso a `datos`, sin consultar concesiones.
   - **`restricted`:** se abre solo con una **concesión explícita**. Sin concesión, lo ve solo `iam/admin`.

   La bóveda es siempre `restricted` (no tiene campo). Ni el rol de plataforma, ni el dominio del correo, ni
   `is_slep_staff` abren un recurso `restricted`. Los establecimientos y el tablero de matrícula **no** pasan por
   esta capa: siguen la regla de ADR-009 §5 (los roles limitan acciones, no filas).
2. **Módulo `access`**, dueño de la colección **`resource_grants`** (ADR-019). **En esta iteración la concesión es
   solo por persona.** Cada documento tiene esta forma:

   ```
   { resource_type,          # "portal_resource" | "vault"
     resource_id,            # id del recurso; "*" = todos los de ese tipo
     subject_type,           # solo "user" por ahora (el servicio rechaza otro valor)
     subject_id,             # id de la persona
     granted_by, granted_at }
   ```

   El índice único es `(resource_type, resource_id, subject_type, subject_id)`. La concesión da **ver**: no hay
   más permisos. `subject_type` se deja en el documento para que sumar `"unit"` no cambie el índice.
3. **Una única función de decisión:** `access_service.can(user_id, resource_type, resource_id, *, is_iam_admin=False) -> bool`.
   - Devuelve `true` si `is_iam_admin`, o si existe una concesión para `resource_id` o para `"*"` a nombre de la
     persona. **Que el recurso sea `org` lo decide quien llama (`portal`), no `access`:** así `access` no
     importa `portal` ni `auth`, y la flecha va en un solo sentido (`portal → access`).
   - Para las listas se usa `access_service.visible_ids(user_id, resource_type, *, is_iam_admin=False)`, en una sola
     consulta, sin N+1: devuelve el conjunto de ids, o `None` si la persona ve todos (admin o concesión `"*"`).
   - **El service no recibe el usuario** (L3): recibe ids y booleanos, igual que hoy. La dependencia
     `require_grant(...)` para los controllers se agrega en la fase 2, con su primer uso (la bóveda).
   - Si algún día hace falta un motor de permisos, este es el único punto que cambia.
4. **Quién concede.** Por ahora solo `iam/admin` crea y revoca concesiones, y cada cambio se audita
   (`resource_grant.create` y `resource_grant.revoke`; `access.grant` ya significa «acceso a plataforma»). La
   concesión necesita que la persona ya tenga cuenta, es decir, que haya entrado al menos una vez con Google.
5. **Temas del portal.** El módulo `portal` es dueño de `portal_topics` (tema → subtema, **máximo dos
   niveles**) y de `portal_resources` (enlace, plataforma detectada, unidad dueña, tema y el catastro con su
   nivel B.4).
   - **El tema sirve para ordenar, no para dar permisos.** Mover un recurso de tema no cambia quién lo ve.
   - **El nivel sale del cuestionario de datos del formulario** (`data_categories`; el servidor lo calcula, el cliente no lo envía): estudiantes, datos sensibles o apoderados/externos → 2; funcionarios o información interna → 1; nada → 0. Los proyectos se registran en **subtemas** (el tema principal agrupa y puede quedar vacío; la interfaz ofrece un árbol).
   - **`visibility` nace del catastro (política B.4):** `restricted` si el nivel es 2; `org` si es 0 o 1. El
     administrador puede cambiarla al validar el recurso.
   - **Regla de negocio: quien registra un recurso `restricted` recibe `ver` sobre él** en el mismo acto. Sin eso
     el registrador no podría ver lo que acaba de registrar. Las demás personas se agregan después.
   - **Aviso obligatorio en la interfaz.** Al guardar un registro nivel 2, el formulario dice que quedó
     restringido, que **solo las personas autorizadas pueden verlo** y que **debe solicitarse a un administrador**
     la autorización de quien deba verlo.
   - **Límite del control:** la restricción del portal gobierna quién ve el **enlace**. Para un recurso externo
     (planilla de Google, informe de Power BI) **no protege el recurso**: quien tenga la URL entra según los
     permisos de Google o de Power BI. El formulario y el aviso del punto anterior lo dicen. Solo están
     protegidos de verdad lo que sirve el propio sistema y la bóveda.
   - Un tema no es una unidad: cada recurso tiene un tema (para mostrarlo) y una unidad dueña (la responsable).
6. **Bóveda.** El módulo `vault` es dueño de `vault_credentials`. Cada credencial tiene esta forma:

   ```
   { rbd, name, username?, password_enc, url?, created_by, created_at, updated_by, updated_at }
   ```

   Cada establecimiento puede tener varias credenciales; SIGE es una más. Las reglas:
   - **Acceso.** Se concede con `resource_type="vault"`, sobre `resource_id=<rbd>` (la bóveda de un
     establecimiento) o sobre `"*"` (todas), siempre a personas. No hay concesiones por credencial.
   - **Cifrado.** La contraseña se guarda cifrada con Fernet (`cryptography`), usando la llave de la variable
     **`VAULT_KEY`**. Es obligatoria y **no tiene valor por defecto** (`config._required`, sin repetir D2). Una
     llave inválida detiene el arranque. La llave vive en el mismo servidor que la base (decisión del
     responsable, 2026-11-09): protege ante una filtración de la base o de un respaldo, **no** ante quien tenga
     acceso al servidor.
   - **Respuestas.** Ninguna respuesta incluye la contraseña, salvo `POST …/{id}/reveal`, que sale con
     `Cache-Control: no-store`. Las listas, el `POST` y el `PUT` devuelven `has_password: true`.
   - **Log de cambios.** Se registran las acciones `vault.create`, `vault.update` y `vault.delete`. El campo de
     contraseña se registra solo como «cambió», nunca con su valor, y no se guardan contraseñas antiguas.
   - **`vault.reveal`: única excepción de lectura auditable** (enmienda ADR-014, que descartó auditar
     lecturas). Se audita porque es la **entrega real del dato**: lo que importa no es que alguien abra la ficha,
     sino que reciba el secreto. El registro lleva quién, qué credencial (`rbd` y `name`) y cuándo, nunca el
     valor. **Falla cerrado:** el registro se escribe **antes** de devolver la contraseña; si la escritura falla,
     la respuesta es `503` y la contraseña no sale. Es la inversa de ADR-014 para escrituras («no se revierte»),
     y se justifica porque aquí lo que se protege es la confidencialidad, y la disponibilidad pierde: sin
     auditoría no hay entrega.
   - **Límite de revelaciones.** Se reutiliza el limitador de ADR-014 (`rate_guard`, `rate_hit`; `rate_limits`
     con TTL, sin Redis). La clave es `rate_key("vault_reveal", user_id)`: **por persona, no por IP** (ya está
     autenticada, y la IP de una oficina es compartida). **Ventana fija de 1 h, 100 revelaciones por persona.**
     Se cuenta cada revelación, también la repetida de una misma credencial. Orden en el endpoint: `can()` →
     `rate_guard` → registro de auditoría → `rate_hit` → entrega. Al exceder responde `429` con `Retry-After`.
     El límite **frena y deja huella**, no impide: una cuenta con acceso a `"*"` y comprometida tardaría horas,
     no minutos, en volcar todo, y cada paso queda en `audit_log`. Verificar 21 establecimientos con unas tres
     credenciales cada uno son unas 63 revelaciones, dentro del límite.
   - **Escritura.** Quien tiene la concesión también crea, edita y borra credenciales de esa bóveda (`ver` implica
     escribir mientras el permiso `manage` siga diferido); queda en el log de cambios.
   - **Sin conexión.** La bóveda no entra en el snapshot de la PWA (ADR-020).
7. **Rutas.** Los routers nuevos van bajo `/api/v1/` (primer paso para D10); los existentes no se tocan:
   - `/api/v1/access/grants`
   - `/api/v1/portal/...`
   - `/api/v1/establishments/{rbd}/vault`

**Diferido (registrado, no implementado).**
- **Permiso `manage`:** permitir que alguien, además del `iam/admin`, gestione un recurso (editarlo y decidir
  quién más lo ve). Se suma como un segundo tipo de concesión sin tocar `can()` para `ver`.
- **Vistas por unidad** (finanzas, compras, personas, gestión territorial, mantenimiento): cada vista es un
  `resource_type` nuevo que se suma a `ResourceType` y reutiliza `can()`. No hay ninguna construida todavía.

**Concesión por unidad y subunidad (✅ implementada, fase 4).** `subject_type: "unit"` con `include_subunits`.
`can()` y `visible_ids()` reciben `unit_id` (el de la persona, que el controller toma de su cuenta; el service
sigue sin recibir al usuario, L3) y la cubren si existe una concesión a su unidad, o a una ancestra con
`include_subunits` (`units.ancestors`, ADR-010). Una cuenta sin unidad (las de Google entran así, ADR-015) no
queda cubierta por ninguna concesión de unidad: hasta que cada persona tenga su unidad asignada, la
concesión por unidad solo alcanza a quien ya la tenga. Nuevo arista `access → units`.

**Consecuencias.**
- **Nuevas colecciones:** `resource_grants`, `portal_topics`, `portal_resources` y `vault_credentials`. Se agregan
  a `02`, al mapa de dueños de `test_BE63` y, con sus aristas (`portal → access`, `vault → access`,
  `vault → audit`, `vault → auth` por `rate_guard`, `vault → establishments` para validar el `rbd`), a `test_BE45`. `AuditTarget` suma `vault` y
  `resource_grant`; `AuditAction`, las cinco acciones nuevas.
- **Regla 3 de despliegue:**
  - Dependencia nueva `cryptography`, que obliga a reconstruir la imagen del backend.
  - Variable nueva `VAULT_KEY` en `.env.production.template` y en los dos `docker-compose*.yml` (con
    `:?`, como `GOOGLE_AUTO_PROVISION`).
- **La llave es un único punto de pérdida.** Sin `VAULT_KEY`, las credenciales no se pueden recuperar. El
  respaldo de la llave va aparte del respaldo de Mongo (`07`). La rotación con `MultiFernet` queda diferida:
  `shortcut: una sola llave, rotar cuando se sospeche filtración o cambie el custodio`.
- **Conceder exige que la cuenta exista:** la persona tiene que haber entrado al menos una vez con Google.
- **Frontend.** La pestaña Bóveda se muestra si `GET …/vault` responde `200` y se oculta si responde `403`.
  Ocultar es comodidad: el servidor es la única barrera. La interfaz muestra «Alcanzaste el límite de
  revelaciones; vuelve en X min» ante un `429`.
- **Tests mínimos:**
  - Matriz de `can()`: `org`, `restricted` sin concesión, con concesión a la persona, con `"*"`, `iam/admin`.
  - El registrador de un recurso `restricted` lo ve de inmediato; otra persona sin concesión no.
  - La contraseña nunca aparece en las listas, en el `PUT` ni en `audit_log`.
  - `reveal` sin concesión responde `403`; con concesión queda auditado; si la auditoría falla, responde `503`
    y no devuelve la contraseña; la revelación 101 de la hora responde `429`.
  - Arrancar sin `VAULT_KEY` falla.
- **Fases:**
  1. `access` y la gestión de concesiones por persona.
  2. `vault`, que es el caso más chico y el más sensible, y prueba el núcleo de acceso.
  3. `portal`.
  4. Concesión por unidad y subunidad ✅; vistas por unidad (a medida que existan) y `manage` diferidos.

**Alternativas descartadas.**
- **OpenFGA, Zanzibar, OPA o casbin:** para unas 15 unidades y decenas de recursos, una colección y una función
  bastan; el punto 3 deja abierta la salida.
- **Permisos dentro del tema:** acopla orden con acceso, y mover un recurso de tema cambiaría quién lo ve.
- **Ocultar por rol, como `ssid_password`:** la bóveda necesita una lista de personas, no un nivel de rol.
- **Concesiones por credencial:** nadie las ha pedido; se pueden agregar como alcance.
- **Guardar las contraseñas antiguas:** un segundo depósito de secretos sin requisito que lo pida.
- **Auditar toda lectura de la bóveda (abrir la ficha, listar):** volumen sin valor; la entrega del secreto es
  el único evento que importa.
- **Cifrado en el cliente o un gestor externo** (Vault de HashiCorp, Bitwarden): más infraestructura que operar
  para unas pocas centenas de credenciales. Si TI no acepta la llave en el servidor, esta decisión se reabre.
- **Mover `ssid_password` y las credenciales de impresoras a la bóveda:** se confirmaron de uso público
  (ADR-009, punto 4).

---

## ADR-022 · Módulo `reminders`: recordatorios de medios de verificación con entrega por documento

**Estado:** **aceptada** (2026-11-09; ampliada el 2026-11-19 con accesos, plantillas de correo y catálogo). Del
módulo existen ✅ el soporte de varios destinatarios y CC en `mail_service` (`test_BE43_*`), las reglas puras y las
plantillas (S1: `test_BE69_*`, `test_BE70_*`, `app/reminders/REGLAS.md`) la persistencia atómica y la carga
inicial (S2: `test_BE71_*`, `test_BE72_*`) la API con sus accesos (S3: `test_BE73_*`, `03` §8.8, `04` §9.3.1) y el
correo, el rechazo con aviso y el job diario (S4: `test_BE74_*`, `07` §4.2.2); la interfaz va por
segmentos: el **seguimiento** (`/recordatorios`, `test_FE28_*`) ✅, la **entrega** (`/recordatorios/:id`, `test_FE29_*`) ✅, el **rechazo** (`/recordatorios/:id/rechazar`, `test_FE30_*`) ✅, la **creación** (`/recordatorios/nuevo`, `test_FE31_*`, `test_FE32_*`) ✅ y, en `🧭 DISEÑO`, las
plantillas, hasta que se implementen y un test lo verifique. Parte del brief `09`, que este ADR reemplaza donde
difieren. El diseño de pantallas acordado está en el canvas «Recordatorios — vista de gestión» (seguimiento,
creación, entrega, rechazo y plantillas).

**Contexto.** Hoy las unidades entregan los medios de verificación (MdV) de sus indicadores con un sistema en
Sheets, Apps Script y AppSheet. Falló porque un mismo enlace del correo cambiaba el estado de toda la tarea sin
saber quién hacía clic. El código y las pruebas de la primera traducción están en `pre-reminders/` (sin versionar) y
el catálogo viejo, ya normalizado, en `pre-reminders/seed/`. La plataforma no tiene catálogo de instrumentos,
indicadores ni MdV, ni una unidad de equipos con los nombres que usa este proceso (`Equipo_TR` es texto libre con
combinaciones como `PyCG - UATP`).

**Decisión.**

1. **Módulo `reminders` autocontenido** (`05` §1), dueño de todas sus colecciones (ADR-019), con prefijo para no
   chocar con nombres genéricos: `reminders`, `reminder_deliveries`, `reminder_notice_log`, `reminder_holidays`,
   `reminder_instruments`, `reminder_teams`, `reminder_indicators` (con sus MdV embebidos y un `id` propio por
   MdV), `reminder_directory`, `reminder_groups` y `reminder_templates`. **No lee `users` ni `units`** (ADR-013):
   de la plataforma solo consume la sesión y el acceso. Los equipos son propios del módulo, no unidades.
2. **Un indicador por recordatorio.** El recordatorio guarda: instrumento, equipos (1 o más), indicador, los MdV
   pedidos (uno o más; **nunca cero**), destinatarios (`to` y `cc`, como copia), fecha del primer aviso, fecha del
   segundo aviso, fecha límite, carpeta de Drive (obligatoria, `https://drive.google.com/…`), plantilla de aviso,
   comentario adicional opcional (≤ 300 caracteres) y `last_notice_on`. Si hace falta otro indicador, es otro
   recordatorio. El formulario parte por el **equipo**: solo ofrece los indicadores de los equipos elegidos.
   **Fechas:** el primer aviso es **posterior a hoy** (`America/Santiago`), también con «crear y enviar ahora», que
   ya ocupa el día de hoy; el segundo aviso es posterior al primero y la fecha límite no es anterior al segundo.
   **Un MdV está en un solo recordatorio activo a la vez:** el formulario muestra los ya cubiertos y no deja
   elegirlos; el service lo vuelve a comprobar.
3. **Entregas.** Una por `(recordatorio, MdV)`, con índice único. Campos: `status`, `observations`, `history`,
   `directed_to` (correo o `null` = equipo completo; **solo informativo**), `submitted_by` y `updated_at`.
4. **Quién marca.** Cualquier persona con sesión (ADR-016) cuyo correo esté entre los destinatarios guardados del
   recordatorio. El rol de la plataforma no interviene: esas rutas declaran `require_access(None)` y la regla la
   aplica el service con el correo recibido como valor (el service no recibe al usuario). Quien no es destinatario
   ve que no tiene acceso. Persona sin cuenta: entra con Google y se crea sola, **si** `GOOGLE_AUTO_PROVISION` está
   en `true` (ADR-015), decisión de despliegue que no toma este módulo. Un alias de grupo no inicia sesión, así que
   el autocompletado **no lo sugiere**: filtra por `tipo=persona`, un dato del directorio, sin lista de excepciones en
   el código. Para marcar hace falta que el correo personal de quien lo atiende sea también destinatario.
   **Ser destinatario no requiere concesión de la plataforma** (decisión del 2026-11-19): el destinatario llega por
   el enlace del correo y solo ve los recordatorios donde está su correo (`to` o `cc`), con su avance, los
   comentarios de rechazo y la carpeta. No ve el panel, otros recordatorios ni el directorio.
5. **Quién gestiona: plataforma restringida.** Plataforma nueva **`recordatorios`** con roles
   `admin/editor/viewer`, que **solo se concede desde Usuarios** (el diálogo de accesos y la asignación masiva ya
   listan las plataformas de la colección). No tiene concesión por defecto: el alta automática de ADR-015 da
   `datos/viewer` y nada aquí, así que ni el dominio ni `is_slep_staff` abren el módulo. El menú «Recordatorios»
   aparece solo a quien tiene un rol en ella. `viewer` ve **todo** el panel en solo lectura (decisión del
   2026-11-19); `editor` además crea, edita y cancela recordatorios, aprueba y rechaza entregas, usa «enviar
   ahora», guarda grupos y **elige** plantillas; `admin` además **crea y edita plantillas** (decisión del
   2026-11-19), mantiene el catálogo (nombres y activación, punto 13), los feriados y el directorio. El
   recordatorio tiene un estado **derivado**, nunca guardado.
6. **Directorio y grupos de acceso rápido.** `reminder_directory` (`correo`, `nombre`, `tipo` persona o grupo) se
   carga con un script idempotente desde un CSV `correo;nombre;tipo`; **no es `users`** y nada lo convierte en
   permisos. Al crear un recordatorio se eligen equipos y correos (con autocompletado) y se puede guardar la selección
   como **grupo** con nombre propio, compartido entre editores y con `created_by`. Elegir un grupo **copia** sus
   correos al recordatorio: quitar uno del recordatorio no lo quita del grupo, y cambiar el grupo no altera
   recordatorios ya creados. Quitar un correo de un grupo es una acción aparte.
   También se puede **escribir un correo que no esté en el directorio** (dirección válida): queda en el recordatorio y,
   si es de un dominio permitido (`ALLOWED_EMAIL_DOMAINS`), se agrega al directorio como persona para sugerirlo después
   (decisión del 2026-11-09). Uno de otro dominio recibe el correo pero no puede marcar, porque el login con Google exige
   el dominio (ADR-015); la interfaz lo advierte, igual que si el texto escrito coincide con un `tipo=grupo`.
7. **El correo.** Cada recordatorio envía como máximo un correo por día, y solo en los días que marca su calendario
   (primer aviso, segundo aviso y ventana final); «enviar ahora» es la excepción. Para: los correos seleccionados; CC: los agregados. Asunto
   y cuerpo salen de la **plantilla** del recordatorio (punto 12; la predeterminada usa `Instrumento - Indicador`).
   El cuerpo lleva la lista de MdV activos (`pending`, `rejected`; los rechazados con su observación), el
   comentario adicional si lo hay, y los botones de carpeta de Drive y **Entregar** (`/recordatorios/{id}`, sin
   secreto: la identidad la da el login y la acción es por documento). Los MdV en revisión no se listan; si no
   queda ninguno activo, no se envía. `mail_service.send` acepta una lista en `to` y un `cc`
   opcional, **compatible hacia atrás** (hoy lo usan invitaciones y restablecimientos). Sigue sin haber endpoint
   genérico de envío (ADR-012): los destinatarios salen siempre del recordatorio guardado, nunca de la petición.
8. **Reglas que se conservan del código entregado:** máquina de estados, observaciones obligatorias al rechazar,
   transiciones atómicas e idempotentes (el filtro lleva el estado de origen), calendario en días hábiles con
   feriados, un aviso por día, envío manual y «hoy» en `America/Santiago`. **Cambia la deduplicación:** pasa de la
   entrega al recordatorio, con una reserva condicional sobre `last_notice_on` antes de enviar, que se devuelve si
   el envío falla. El rechazo avisa a **todos los destinatarios**, porque el estado es compartido (decisión del 2026-11-09).
   Dejan de regir las reglas por persona (unicidad, un correo por persona, enlace por entrega).
   **Decisiones del 2026-11-19:** pasada la fecha límite con MdV abiertos se sigue enviando un correo por día hábil,
   marcado como vencido, hasta que se cumpla o se cancele; «enviar ahora» **cuenta como el correo del día** (ese día
   ya no sale el programado) y **no reemplaza al segundo aviso** (si se envía entre el primero y el segundo, el
   segundo sale igual en su fecha); un segundo aviso que cae en la ventana final sale como **aviso urgente**; el `editor` puede **reabrir** un MdV aprobado en cualquier caso (vuelve a revisión);
   un `editor` que además es destinatario puede aprobar lo que él mismo marcó, sin registro especial; después de
   crear se pueden cambiar destinatarios, fechas, plantilla, comentario y carpeta, **agregar** un MdV libre y
   **quitar** uno solo si está pendiente; el indicador no cambia.
9. **Job diario.** Un solo disparador, el cron del host, que invoca un comando del módulo; no hay endpoint ni
   scheduler dentro del proceso (con dos workers correría dos veces; la reserva lo haría seguro, pero no hace falta).
10. **Rutas** bajo `/api/v1/reminders/…` (D10, ADR-021). **Archivos extra** del módulo, `reminders_rules.py` (reglas
    puras, probables sin mocks) y `reminders_templates.py` (presentación del correo), como excepción a las tres
    capas, igual que `mail/` en ADR-012.
11. **Migración.** Solo el catálogo (7 instrumentos, 10 equipos, 107 indicadores, 190 MdV), el directorio (314
    correos, 9 de ellos alias) y los 9 feriados de 2026. **No** se migran recordatorios, entregas ni la bitácora
    de la planilla. Los indicadores 84 a 89 no tienen MdV: se migran igual y el formulario no los ofrece hasta
    que se les cargue uno. Los equipos (`PMG`: comités y coordinaciones incluidos) se tratan como equipos normales.
12. **Plantillas de correo sin tocar código** (decisión del 2026-11-19). `reminder_templates` guarda plantillas
    de dos tipos, **aviso** y **rechazo**, cada una con nombre, asunto, bloques, `active` y `default` (una
    predeterminada por tipo). El cuerpo es una **lista ordenada de bloques**, no HTML libre: `texto` (con variables),
    `medios` (lista de MdV), `nota` (comentario adicional del aviso u observación del rechazo), `boton` (texto
    editable) y `carpeta`. Las variables son una lista cerrada (`{instrumento}`, `{indicador}`,
    `{vencimiento}`, `{dias_habiles}`, `{plazo}`: «quedan N días hábiles», «vence hoy» o «venció hace N días
    hábiles»); una desconocida se rechaza al guardar. No hay variable con el nombre de una persona ni de un equipo:
    el correo es uno solo para todos los destinatarios y el saludo es «Estimados(as):». El backend renderiza y escapa todo dato (como
    `reminders_templates.py`). **`{dias_habiles}` y `{plazo}` se calculan en cada envío**, nunca al crear. Guardar
    una plantilla sin bloque `nota` se permite **con advertencia**: el comentario no llegaría al correo. Solo
    `admin` crea, edita, activa y marca la predeterminada; `editor` elige entre las activas al crear un
    recordatorio y al rechazar. Las plantillas no se borran: una inactiva no se ofrece, pero los recordatorios que
    ya la usan siguen enviándose con ella. El recordatorio guarda la referencia, así que corregir una plantilla
    corrige los avisos siguientes. Se siembran las predeterminadas (aviso y rechazo) equivalentes al formato actual.
13. **Catálogo.** `admin` renombra y activa o desactiva indicadores y MdV con `PATCH /api/v1/reminders/indicators/{id}`
    y `PATCH /api/v1/reminders/indicators/{id}/mdvs/{mdv_id}`; no cambian `id` ni claves naturales ni se borran.
    Al crear un recordatorio se **copia** el texto del indicador y de sus MdV (confirmado el 2026-11-19): un
    renombrado posterior no altera recordatorios ni correos ya creados.

**Consecuencias.**
- **Nuevas colecciones:** las diez de arriba. Van a `02`, al mapa de dueños de `test_BE63` y, con sus aristas, a
  `test_BE45`. Nuevo contrato en `03` y la plataforma `recordatorios` en `04`.
- **Plataforma `recordatorios`:** `PLATFORMS_SEED` se siembra solo con la colección vacía (ADR-009), así que no
  llega sola a la base actual: hace falta un script que la inserte. Las concesiones las da un `iam/admin` desde
  Usuarios; el frontend necesita las etiquetas de rol de esta plataforma.
- **Regla 3 de despliegue:** dependencia nueva `tzdata` (rebuild de la imagen del backend; `python:slim` puede no
  traer zonas horarias); sin variables de entorno nuevas; cron en el host, documentado en `07`. `ensure_indexes()`
  al arrancar (`lifespan`).
- **Sin conexión:** el módulo **no** entra en el snapshot de la PWA (ADR-020, fase 1 inexistente).
- **Brechas:** los cambios al recordatorio no pasan por `audit_log` (D36); el rastro es `history` de cada entrega.
- **Tests mínimos:** transiciones y calendario puros; dos marcas simultáneas sobre un mismo MdV (gana una, contra
  Mongo real); dos ejecuciones del job el mismo día envían un solo correo por recordatorio; quien no es destinatario no puede marcar;
  quitar un correo de un recordatorio no lo quita del grupo; toda ruta declara `require_access`; una cuenta sin
  rol en `recordatorios` no ve el panel pero sí, si es destinataria, su recordatorio; `viewer` no escribe; `editor`
  no edita plantillas; un MdV no entra en dos recordatorios activos; el primer aviso no puede ser hoy;
  `{dias_habiles}` cambia entre dos envíos del mismo recordatorio; una variable desconocida no se guarda.

> ⚠️ NO VERIFICADO: cuántos destinatarios admite una sola entrega por SMTP o Gmail y cómo se comporta con los alias
> del dominio. El soporte de lista y `cc` en `mail_service` ya existe (`test_BE43_*`), pero solo contra servidores
> simulados: se comprueba con un envío real al implementar.

**Alternativas descartadas.** Un enlace con token HMAC por entrega: no dice quién actúa. Un correo y un estado por
persona: el sistema viejo lo hacía y la unidad no veía el avance compartido. Vincular los correos a `units` o
escribir `users.unit_id`: daría permisos de IAM por accidente. Catálogos fuera de la base o en un módulo
compartido: no hay otro consumidor que los justifique. Un endpoint de «enviar a…»: sería un relay abierto
(ADR-012).
