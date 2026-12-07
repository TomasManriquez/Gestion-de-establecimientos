# 02 · Modelo de datos

> **Alcance.** Las cuatro colecciones de MongoDB, su esquema real derivado de los modelos
> Pydantic, sus índices, sus relaciones y el razonamiento documental detrás. Incluye el mapa
> de campos sensibles. No cubre cómo se exponen por HTTP (`03`) ni quién puede verlos (`04`).
>
> **Verificado contra:** `backend/app/*/*_entity.py`, `backend/app/database/database_service.py`,
> `backend/app/database/seed_service.py`, `backend/app/establishments/establishments_service.py`,
> `backend/establishments.json`.

---

## 1. Panorama

Base de datos `slep_llanquihue` (`config.py:6`, override por `DATABASE_NAME`). Cuatro
colecciones:

```mermaid
erDiagram
    establishments {
        ObjectId _id PK
        string rbd UK "clave de negocio"
        string rbd_dv
        string rbd_full
        string name
        string comuna
        string area_type "URBANO | RURAL"
        string address
        object location "lat, lng - opcional"
        object general_info "embebido"
        object connectivity "embebido"
        object printers "embebido"
    }
    counterparts {
        ObjectId _id PK
        string rbd FK
        string role "enum CounterpartRole"
        string origin "enum CounterpartOrigin"
        string name
        string email
        string phone
    }
    metrics {
        ObjectId _id PK
        string rbd FK
        int year
        int enrollment
        string attendance_avg
        float ive_basica
        float ive_media
        int num_teachers
        int num_assistants
    }
    users {
        ObjectId _id PK
        string username UK
        string hashed_password "SENSIBLE"
        string full_name
        string role "admin | otro"
    }

    establishments ||--o{ counterparts : "rbd"
    establishments ||--o{ metrics : "rbd (1 por año)"
```

**Lo que el diagrama dice y conviene no perder de vista:** la clave que une todo no es el
`ObjectId` de Mongo sino el **`rbd`**, un identificador de negocio externo asignado por el
MINEDUC. `counterparts.rbd` y `metrics.rbd` referencian `establishments.rbd`, no `_id`. No
existe integridad referencial declarada — MongoDB no la ofrece y el código no la simula:
borrar un establecimiento dejaría sus contrapartes y métricas huérfanas (hoy no existe
endpoint de borrado de establecimientos, así que el escenario no es alcanzable por la API).

`users` no tiene relación con las otras tres. Es una colección de autenticación aislada.

> **Tras F3** esa colección es el modelo de identidad del módulo `users` (§6 y §9.3), y existen
> además `units` y `platforms` (§9.4 y §9.5). Las secciones 2 a 5 y 8 no cambian.

---

## 2. Principio de modelado: qué se embebe y qué se referencia

La regla aplicada, y la razón por la que este modelo se ve como se ve:

**Se embebe lo que solo tiene sentido dentro de un establecimiento y se lee siempre junto a él.**
`general_info`, `connectivity` y `printers` no se consultan nunca por sí solos —
no hay una pregunta legítima como "todas las impresoras arrendadas del servicio" que no pase
por el establecimiento. Además su cardinalidad es acotada y no crece con el tiempo. Embebidos
significan una sola lectura para armar la ficha completa.

**Se referencia lo que tiene vida propia o crece indefinidamente.** `counterparts` y `metrics`
son colecciones separadas por dos razones distintas, no por una:

- `counterparts` porque se consulta **transversalmente**: "todos los encargados TI de la red"
  es una pregunta real y frecuente, y embebida sería un `$unwind` sobre 78 documentos. Ver
  `06-decisiones-adr.md` ADR-002.
- `metrics` porque **crece un documento por año y por establecimiento, para siempre**. Embebido
  sería un array que crece sin techo dentro de un documento con límite de 16 MB, y obligaría a
  traer toda la historia para leer el año actual. Ver ADR-003.

El criterio para una entidad nueva es ese, en ese orden: *¿se consulta sin su establecimiento?*
→ colección. *¿crece sin límite?* → colección. Si ninguna de las dos, se embebe.

---

## 3. `establishments`

Origen del esquema: `backend/app/establishments/establishments_entity.py`.

### 3.1 Nivel raíz — `Establishment`

| Campo | Tipo | Default | Notas |
|---|---|---|---|
| `rbd` | `str` | requerido | Clave de negocio. Índice único. **Es string, no int**, aunque el dato sea numérico. |
| `rbd_dv` | `str` | `""` | Dígito verificador. |
| `rbd_full` | `str` | requerido | Formato `7722-3`. En el seeding cae a `f"{rbd}"` si falta (`seed_service.py:197`). |
| `name` | `str` | requerido | Índice simple. |
| `comuna` | `str` | requerido | Índice compuesto con `area_type`. |
| `area_type` | `str` | requerido | `URBANO` / `RURAL`. **Sin `Enum`** — es texto libre validado solo por convención. |
| `address` | `str` | requerido | |
| `location` | `Location \| None` | `None` | `{lat: float, lng: float}`. Poblado por el script KMZ. |
| `general_info` | `GeneralInfo` | instancia vacía | Embebido 1:1. |
| `connectivity` | `Connectivity` | instancia vacía | Embebido 1:1. |
| `printers` | `Printers` | instancia vacía | Embebido: `{owned: [], leased: []}`. |

### 3.2 Sub-esquemas embebidos

```mermaid
classDiagram
    class Establishment {
        +rbd: str
        +rbd_full: str
        +name: str
        +comuna: str
        +area_type: str
        +address: str
        +location: Location?
    }
    class Location {
        +lat: float
        +lng: float
    }
    class GeneralInfo {
        +director: str
        +director_email: str
        +director_phone: str
        +category: str
        +covertura: str
        +adp: str
        +pame: str
        +uni_bi_tridocente: str
        +microcentro: str
        +coordinador_microcentro: str
        +detalle_niveles_combinados: str
        +nivel_transicion_nt: str
        +priorizado_asistencia: str
        +distancia_cafra: str
    }
    class Connectivity {
        +program_2030: Program2030
        +ssid: str
        +ssid_password: str
        +bam: BamEntry[]
        +other: OtherConnection
        +phone_extensions: str[]
    }
    class Program2030 {
        +enabled: bool
        +status: Status2030?
        +download_speed: str
        +test_date: str
    }
    class OtherConnection {
        +provider: str
        +type: OtherType?
        +download_speed: str
        +oc: str
        +expiry_date: str
        +support_whatsapp: str
    }
    class BamEntry {
        +number: str
        +oc: str
        +imei: str
        +device: str
        +holder: str
        +carrier: str
        +qty: int?
        +start: str
        +term: str
        +end: str
    }
    class InternalNetwork {
        +installed_year: str
        +points_count: str
        +status: str
        +obs: str
    }
    class Printers {
        +owned: OwnedPrinter[]
        +leased: LeasedPrinter[]
    }
    class OwnedPrinter {
        +model: str
        +qty: int
        +type: str
        +provider: str
        +licitation: str
        +expiry_date: str
        +obs: str
    }
    class LeasedPrinter {
        +type: str
        +brand: str
        +model: str
        +serie: str
        +location: str
        +support_contact: str
        +ip_address: str
        +install_date: str
        +initial_counter: int
    }

    Establishment o-- Location
    Establishment *-- GeneralInfo
    Establishment *-- Connectivity
    Establishment *-- Printers
    Connectivity *-- "0..*" BamEntry
    Connectivity *-- Starlink
    Connectivity *-- InternalNetwork
    Printers *-- "0..*" OwnedPrinter
    Printers *-- "0..*" LeasedPrinter
```

Dos detalles del diagrama que no se ven a simple vista pero determinan el comportamiento:

**Casi todo es `str`, incluso lo que parece numérico o de fecha.** `InternalNetwork.points_count`
es un string, `Connectivity.download_speed_2030` es un string, todas las fechas
(`test_date`, `install_date`, `expiry_date`, `BamEntry.start/term/end`) son strings. Esto es
deliberado: el dato viene de planillas donde una celda puede contener `"30"`, `"30 puntos"` o
`"s/i"`, y tipar fuerte habría hecho fallar el seeding masivamente. El costo es que no se puede
ordenar ni filtrar por rango sobre esos campos sin normalizar primero. Ver ADR-005.

**Estado del establecimiento (2026-10-23).** `status` ∈ `active`, `closed` (por defecto `active`) y
`closed_year`. Uno cerrado no se borra: conserva ficha e historia. `EstablishmentUpdate` exige el año al
cerrar y lo borra al reabrir; el listado y el tablero los incluyen.

**Conectividad en tres bloques (2026-10-22).** `connectivity` tiene tres bloques independientes;
un establecimiento puede tener los tres y la ficha muestra solo los que tienen datos:

- `program_2030`: Conectividad 2030 (Telsur). `status` ∈ `fibra_optica`, `microondas`, `starlink`,
  `satelital`, `pendiente_instalacion`, `sin_internet`. Un Starlink financiado por el 2030 es este estado.
  `ssid` y `ssid_password` (secreta) son la red wifi del 2030 y siguen en el nivel de `connectivity`.
- `bam`: lista de BAM. Cada entrada es un equipo (`number`, `imei`, …) o un contrato de la planilla
  (`carrier`, `qty`, `oc`, `end`).
- `other`: «otro tipo de conexión» fuera del 2030 (incluido Starlink independiente): `provider`, `type` ∈
  `fibra_optica`, `starlink`, `microondas`, `satelital`, `movil`, `otro`, `download_speed`, `oc`,
  `expiry_date` (AAAA-MM-DD) y `support_whatsapp`. Vacío = no tiene.

**«Sin internet» no se guarda**: se calcula (`establishments/connectivity_service.without_internet`) cuando
está en 2030 con estado `sin_internet` o cuando no tiene ningún bloque. Se retiraron `internet_provider`
(mezclaba Telsur con el proveedor de «otro tipo»), `internet_status`, `download_speed_2030` y `starlink`
(una marca que no distinguía 2030 de independiente). La conversión vive en
`establishments/connectivity_service.py` (L11) y la usan el seeding y `scripts/migrate_connectivity.py`
(`07`, paso «Conectividad en tres bloques»); mientras un documento no esté migrado, `find_by_rbd` lo convierte al vuelo.

**Los defaults mutables son instancias compartidas.** `Connectivity.other: OtherConnection = OtherConnection()`
(`establishments_entity.py`) evalúa el default una sola vez al importar el módulo. Pydantic v2
hace copia profunda de los defaults al instanciar, así que en la práctica no hay fuga entre
instancias — pero es un patrón que en Pydantic v1 o en dataclasses puras sería un bug clásico.
Quien copie este estilo a otro módulo debe saber por qué funciona.

### 3.3 Variantes del modelo

`establishments_entity.py` declara cuatro modelos sobre la misma entidad, y la distinción es
central para todo lo demás:

| Modelo | Uso | Campos |
|---|---|---|
| `Establishment` | Respuesta del detalle y del PUT | Todo el documento (`licenses` se retiró en F6) |
| `EstablishmentUpdate` | Body del PUT | Los mismos que `Establishment` menos `rbd`/`rbd_dv`/`rbd_full`, **todos `Optional` con default `None`** |
| `EstablishmentSummary` | Ítem del listado | `rbd`, `rbd_full`, `name`, `comuna`, `area_type`, `address`, `category`, `adp`, `covertura` |
| `EstablishmentListResponse` | Envoltorio del listado | `items`, `total`, `page`, `page_size`, `total_pages` |

`EstablishmentSummary` **aplana** tres campos: `category`, `adp` y `covertura` viven dentro de
`general_info` en el documento, pero salen al mismo nivel en el listado. Ese aplanamiento lo
hace el service a mano (`establishments_service.py:70-73`), no Pydantic. Es el punto exacto
donde un campo nuevo de `general_info` que deba aparecer en el directorio necesita tres
cambios coordinados: la proyección, el aplanamiento y el modelo.

> 🔸 **BRECHA:** `EstablishmentSummary` no incluye `location`, y `LISTING_PROJECTION`
> (`establishments_service.py:6-17`) tampoco lo proyecta. Un mapa con todos los establecimientos
> del directorio requeriría hoy 78 llamadas al endpoint de detalle. El mapa existente
> (`EstablishmentMap.jsx`) es por eso de un solo establecimiento, alimentado desde la ficha.

### 3.4 Índices

`database_service.py:37-56`, función `ensure_indexes()`:

| Colección | Índice | Opciones | Motivo |
|---|---|---|---|
| `establishments` | `rbd` | **unique** | Clave de negocio; garantiza unicidad y acelera el detalle |
| `establishments` | `(comuna, area_type)` | compuesto | Filtros combinados del directorio |
| `establishments` | `name` | simple | Orden por defecto del listado (`sort("name", 1)`) |
| `establishments` | `general_info.category` | simple | Filtro por categoría |
| `counterparts` | `rbd` | simple | Contrapartes de una ficha |
| `counterparts` | `(rbd, role)` | compuesto | Búsqueda de un rol en un EE |
| `metrics` | `(rbd, year)` | **unique**, `year` descendente | Clave compuesta de negocio; impide dos registros del mismo año |
| `metrics` | `year` | simple | Consultas por año de `metrics_service` |

Todos con `background=True`.

> 🔸 **BRECHA:** no hay índice sobre `counterparts.role` por sí solo. La consulta transversal
> que justifica la existencia de la colección ("todos los TI de la red", ver ADR-002) hace
> hoy un collection scan. A 78 establecimientos es irrelevante; es el primer índice a agregar
> si esa consulta se expone como endpoint.
>
> 🔸 **BRECHA:** no existe índice único sobre `(rbd, role, origin)` en `counterparts`. El
> `POST /api/counterparts` no valida duplicados, así que la API permite crear dos directores
> para el mismo establecimiento. El seeding sí se protege con un `seen_roles` en memoria
> (`seed_service.py:137`), pero esa protección no existe en tiempo de ejecución.

---

## 4. `counterparts`

Origen: `backend/app/counterparts/counterparts_entity.py`.

```mermaid
classDiagram
    class Counterpart {
        +_id: ObjectId
        +rbd: str
        +role: CounterpartRole
        +origin: CounterpartOrigin
        +name: str
        +email: str
        +phone: str
    }
    class CounterpartRole {
        <<enumeration>>
        DIRECTOR
        UTP_JEFE
        PIE_ENCARGADO
        CONVIVENCIA_ESCOLAR
        INSPECTOR_GENERAL
        SIGE_ENCARGADO
        TERRITORIAL
        RRHH
        INFRAESTRUCTURA
        COMPRAS
        TI
        PAME
        PROFESIONAL_INCLUSION
        PROFESIONAL_AME_NT
        PERSONAL_PROCESOS_ADM
        GESTOR_INFRAESTRUCTURA
        COMPRADOR
    }
    class CounterpartOrigin {
        <<enumeration>>
        ESTABLECIMIENTO
        SLEP
    }
    Counterpart --> CounterpartRole
    Counterpart --> CounterpartOrigin
```

Cada documento es **una asignación**, no una persona: un profesional del SLEP que atiende
cinco establecimientos aparece como cinco documentos con el mismo `name` y `email`. No hay
entidad "persona" ni deduplicación. Es la consecuencia directa de modelar la relación y no
las entidades — aceptable mientras nadie necesite "todos los EE que atiende Fulano"
consultando por identidad en vez de por nombre literal.

`role` es el **discriminador**: agregar un tipo de contraparte es agregar un valor al `Enum`,
no una columna ni un campo nuevo. `origin` responde a quién emplea a esa persona, y es lo que
permite separar la ficha en "contrapartes del establecimiento" y "contrapartes del SLEP".

`Counterpart` (`counterparts_entity.py:46-50`) expone `_id` como `id` vía
`Field(..., alias="_id")` + `populate_by_name = True`. **El JSON de salida usa `_id`**, no `id`,
porque FastAPI serializa por alias. El frontend lo consume así (`EditFicha.jsx:179,194`).

### 4.1 El mapeo de seeding, y por qué es frágil

`seed_service.py:109-190` traduce el bloque `counterparts` plano de `establishments.json`
a documentos tipados. Tiene tres partes que conviene conocer antes de tocarlo:

1. **`role_mappings`** (`:113-128`): diccionario de `campo_en_json → (ROLE, ORIGIN)`. Catorce
   roles fijos. Para cada uno busca además `{campo}_email` y `{campo}_phone`.
2. **`year_variant_roles`** (`:133-135`): solo `territorial`. El dato origen trae claves con
   sufijo de año (`territorial_2026`) porque el profesional rota. El código ordena las claves
   candidatas en reversa para preferir la más reciente, en vez de hardcodear el año. Es el
   único lugar del backend que resuelve una clave dinámicamente.
3. **El director** (`:181-190`) no viene del bloque `counterparts` sino de
   `general_info.director`. Se inserta como contraparte `DIRECTOR`/`ESTABLECIMIENTO` **y**
   permanece duplicado dentro de `general_info` del establecimiento.

> 🔸 **BRECHA (duplicación conocida):** el director existe en dos lugares —
> `establishments.general_info.director` y un documento en `counterparts`. Editar uno no
> actualiza el otro. El frontend lee el de `general_info` en la cabecera de la ficha y el de
> `counterparts` en la pestaña de contrapartes, así que pueden divergir visiblemente.
>
> 🔸 **BRECHA:** `role_mappings` descarta el valor literal `"-"` como "sin dato"
> (`seed_service.py:142`). Ese centinela no está documentado en ninguna parte del modelo
> y no se aplica en ningún otro campo.

---

## 5. `metrics`

Origen: `backend/app/metrics/metrics_entity.py`.

Clave compuesta de negocio **`(rbd, year)`**, con índice único. Un documento por
establecimiento y año. 26 campos, agrupables en:

| Grupo | Campos | Tipo |
|---|---|---|
| Clave | `rbd`, `year` | `str`, `int` |
| Matrícula y dotación | `enrollment`, `num_teachers`, `num_assistants` | `int` |
| Asistencia | `attendance_avg` | **`str`** |
| Vulnerabilidad | `ive_basica`, `ive_media` | `float` |
| Resultados de curso | `grade_avg`, `promoted`, `failed`, `transferred`, `dropouts` | `float`/`int` |
| Categoría de desempeño | `desempeno_basica`, `desempeno_media` | `str` |
| Prueba de admisión | `ptje_nem`, `ptje_ranking`, `score_lectura`, `score_matematica1`, `score_matematica2`, `score_historia`, `score_ciencia`, `total_rendidores` | `float`/`int` |
| Tasas derivadas | `tasa_promocion`, `tasa_reprobacion`, `tasa_desercion`, `tasa_retencion` | `float` |
| Corte de datos parciales | `enrollment_as_of`, `attendance_as_of` | `str` AAAA-MM; `""` = año completo |

**Origen del histórico.** La carga inicial sale de la hoja `FICHA_ESTABLECIMIENTO` del Directorio 2026, que
trae una columna por año (`MATRICULA_2022` … `MATRICULA_2025`, `MATRÍCULA MARZO 2026`): el seeding convierte
cada columna en un documento `(rbd, year)`. 62 establecimientos tienen 2022–2024; los jardines solo desde
2025. La 2026 es un corte de marzo (`enrollment_as_of: "2026-03"`). La asistencia de la planilla es la de
2025: hasta 2026-10-23 el seeding la copiaba también en 2026; `scripts/fix_metrics_cutoffs.py` lo corrige
en una base ya cargada (`07` §10).

Salvo `rbd`, `year` y `enrollment`, todos son `Optional` con default numérico `0` o `0.0`.
Eso significa que **un cero no distingue "valor real cero" de "sin dato"**: un establecimiento
sin educación media tiene `ive_media = 0.0` igual que uno cuyo IVE no se ha cargado. Toda
agregación sobre estos campos hereda esa ambigüedad.

Las tasas (`tasa_*`) son **derivadas y almacenadas**, no calculadas al vuelo. Vienen ya
computadas desde la planilla origen. Nada en el backend verifica que `tasa_promocion` sea
coherente con `promoted / enrollment`.

`MetricUpdate` (`:36-61`) repite los 24 campos no-clave como `Optional[...] = None`. Es
duplicación literal de `MetricBase`, mantenida a mano.

> 🔸 **BRECHA:** `attendance_avg` es `str` y contiene valores como `"92%"`. No se puede sumar
> ni promediar en un pipeline de agregación sin parseo previo. Es el único campo de la familia
> "porcentaje" que no es `float`, y proviene de que la planilla lo traía formateado.
>
> 🔸 **BRECHA:** el seeding histórico (`seed_service.py:94-105`) inserta los años 2022-2025
> con **solo 5 campos** (`enrollment`, `attendance_avg`, `ive_*`, `num_*`), dejando los 20
> restantes ausentes del documento. Al leerlos por `GET /api/metrics/establishment/{rbd}`,
> `response_model=Metric` los rellena con sus defaults, así que el cliente recibe ceros
> indistinguibles de datos reales. Solo el año 2026 tiene el documento completo.
>
> 🔸 **BRECHA:** `MetricUpdate` duplica la lista de campos de `MetricBase`. Agregar una métrica
> exige editar ambos modelos; olvidar uno hace que el campo sea legible pero no editable, sin
> error visible. Ver `05-guia-de-extension.md` §2.3.

---

## 6. `users`

Módulo dueño: `users` (`users_entity.py`, `users_service.py`); `auth` ya no lee la colección
directamente (C2, ADR-013). El documento y sus invariantes están en §9.3; aquí lo que importa
para leer el código:

- `users_entity.py` modela la **entrada** (`UserCreate`, `UserAdminUpdate`, `UserSelfUpdate`, los
  tres con `extra="forbid"`) y la **salida** (`User`, `UserSummary`, `UserMe`), que no declaran
  `hashed_password` ni `token_hash`. La regla «funcionario SLEP XOR usuario de establecimiento»
  es una sola función, `check_mode`, usada por el alta y por la edición.
- El documento almacenado guarda `unit_id`, `created_by`, `updated_by` y `access[].granted_by` como
  `ObjectId`; los services los devuelven como `str`.
- **Migración del admin sembrado (hecha en F3, §9.10).** El documento original
  `{username, hashed_password, full_name, role}` se completa en el mismo `_id` y **conserva** esos
  cuatro campos legados, de modo que volver al código anterior sigue funcionando. Los tokens con
  `sub = "admin"` se aceptan mientras dure la compatibilidad.
- **Índices** (`database_service.ensure_indexes`): `email` único **parcial** (el admin legado no
  tiene correo y un índice único normal haría chocar los documentos sin el campo),
  `auth_providers.subject` único parcial, `username` parcial, `unit_id`, `rbd`, `positions`
  (multikey), `access.platform_id`, `status`, `last_activity_at`.

> ✅ **RESUELTO:** existen `users_entity.py`, `users_service.py` y los endpoints de gestión de
> usuarios (`03` §8). El índice sobre `username` ya existe (parcial, no único: es solo para la
> compatibilidad del login legado).
>
> 🔸 **BRECHA:** el índice `username` no es único y no hay manera de impedir un segundo documento
> con `username: "admin"`. Solo importa mientras exista la compatibilidad con el login legado;
> se retira con ella.

---

## 7. Mapa de campos sensibles

Este es el inventario que cualquier cambio debe respetar. Su enforcement está en
`04-seguridad-y-acceso.md` §3; aquí solo se listan **dónde viven**.

| Campo | Ubicación | Naturaleza | Tratamiento |
|---|---|---|---|
| `connectivity.ssid_password` | `establishments` | Clave de la red WiFi del establecimiento | `[REDACTED]` para `viewer` (`establishments_service.find_by_rbd`) |
| `connectivity` (bloque) | `establishments` | Contiene el SSID y su clave | Excluido de `LISTING_PROJECTION` |
| `general_info.director_email`, `director_phone` | `establishments` | Datos personales | Sin redactar. Excluidos del listado solo por no estar proyectados. |
| `counterparts[].email`, `.phone` | `counterparts` | Datos personales de funcionarios | **Sin redactar ni restringir.** Cualquier autenticado lee todas las contrapartes. |
| `LeasedPrinter.ip_address`, `.support_*`, `.director_*` | `establishments` | Dirección IP interna y contactos | Sin redactar. Excluidos del listado por proyección. |
| `users.auth_providers[].hashed_password` y el legado `users.hashed_password` | `users` | Hash bcrypt | Nunca sale: ningún modelo de respuesta lo declara y `test_INT07_*` recorre el JSON de cada ruta buscándolo |
| `users.personal_phone` | `users` | Dato personal (Ley 19.628; Ley 21.719 desde dic-2026) | Fuera de `USERS_LISTING_PROJECTION`; solo lo reciben el admin global (detalle) y el propio usuario (`/me`) |

> 🔸 **BRECHA:** la redacción es una **lista blanca de dos campos**, codificada como dos `if`
> literales en `find_by_rbd`. Un campo sensible nuevo no queda protegido por omisión: hay que
> acordarse de agregarlo ahí. El dato personal de las contrapartes (correo y teléfono de
> funcionarios identificados) no tiene ninguna protección por rol.

---

## 8. Datos semilla y su ciclo de vida

`backend/establishments.json` (78 registros, **git-ignored** por `.gitignore:4`) es la fuente.
Claves de nivel raíz por registro: `rbd`, `rbd_dv`, `name`, `comuna`, `area_type`, `address`,
`general_info`, `metrics`, `counterparts`, `connectivity`, `printers`, `location`.

`seed_if_empty` (`database_service.py:32`, delega en `seed_service.seed_if_empty`,
`database/seed_service.py:9`) descompone cada registro en tres destinos: `metrics` y
`counterparts` salen a sus colecciones, y el resto arma el documento de `establishments`
(`seed_service.py:194-207`).

**Hallazgos verificados sobre esa descomposición:**

> ✅ **RESUELTO:** el documento que arma el seeding (`est_doc`, `seed_service.py:202`) incluye
> `"location": item.get("location")`. Sembrar una base desde cero ya carga las coordenadas de
> los 74/78 registros que las traen en `establishments.json` — antes se perdían porque
> `scripts/import_kmz_locations.py` solo escribía directamente en MongoDB (además del JSON), y
> esa escritura no sobrevivía a una recreación de la base. El script KMZ sigue siendo la única
> vía para *incorporar* coordenadas nuevas (lee el KMZ, actualiza `establishments.json` y, de
> paso, la base ya corriendo); el seeding ahora solo es responsable de *propagarlas* al crear
> la base desde cero.
>
> ✅ **`licenses` retirado (F6, N15).** El campo guardaba usuario y contraseña de plataformas externas en
> claro y nunca tuvo datos reales (el JSON origen no lo trae). Se eliminaron el modelo `LicenseCredential`,
> la redacción, la protección del marcador `[REDACTED]` para ese campo y el seeding. Un documento antiguo
> que aún lo tenga en Mongo **no lo devuelve** el detalle (`find_by_rbd` lo descarta) y `PUT` lo ignora.
> Para borrarlo de la base: `python scripts/retire_licenses.py` (simulación) y `--apply`; si había
> credenciales reales, **rotarlas** en cada plataforma (borrarlas no las invalida y siguen en los respaldos).

> 🔸 **BRECHA:** `rbd_full` no existe en el JSON origen, así que el seeding cae al fallback
> `f"{rbd}"` (`:210`) y el `rbd_full` de todos los establecimientos queda igual al `rbd`, sin
> el dígito verificador — aunque `rbd_dv` sí esté presente y se guarde aparte.

**El seeding es todo-o-nada y no es una migración.** Solo corre si la colección está vacía.
No existe mecanismo de actualización incremental: cargar datos nuevos sobre una base ya
poblada requiere hoy vaciar las colecciones y reiniciar, o escribir en Mongo a mano. Ver
`07-operacion.md` §4.

---

## 9. 🧭 DISEÑO F2: colecciones de la feature de usuarios e IAM

> **Estado por subsección (2026-10-09).** ✅ Implementado y verificado: 9.1 a 9.12 (F3: 9.2 a 9.5,
> 9.10, 9.12; F4: 9.6 `subrogations`, 9.7 `auth_tokens`, 9.8 `counterparts.user_id`, 9.9 `audit_log` y
> `rate_limits`, y las transiciones por correo de 9.12). Las colecciones de F4 se verificaron además contra una
> MongoDB real desechable (índices únicos y TTL, `$inc` y upserts). La marca `🧭` se retira cuando la fase
> correspondiente lo implementa y un test lo verifica. Decisiones: ADR-009 a ADR-014 (`06`). Nombres de colecciones
> y campos en inglés, igual que los cinco módulos existentes (ver D23 en `05` §5).

### 9.1 Panorama

```mermaid
erDiagram
    users {
        ObjectId _id PK
        string email UK "unico parcial, normalizado"
        string first_name
        string last_name
        string personal_phone "SENSIBLE Ley 19.628 y 21.719"
        string work_extension
        bool is_slep_staff "nulo = sin asignar (alta automática con Google)"
        ObjectId unit_id FK "idx, solo si SLEP"
        string rbd FK "idx, solo si establecimiento"
        array positions "idx multikey, EstablishmentPosition"
        string status "idx, invited active disabled"
        datetime last_login_at
        datetime last_activity_at "idx"
        datetime created_at
        ObjectId created_by FK
        datetime updated_at
        ObjectId updated_by FK
        datetime disabled_at
        datetime sessions_revoked_at "opcional; corta sesiones con iat <= este instante"
    }
    users_auth_providers {
        string provider "local o google"
        string hashed_password "SENSIBLE solo local"
        datetime password_changed_at
        bool must_change_password
        string subject "unico parcial, solo google"
        datetime linked_at
    }
    users_access {
        string platform_id FK "idx"
        string role "validado contra platforms.roles"
        datetime granted_at
        ObjectId granted_by FK
    }
    users_invitation {
        datetime sent_at
        datetime expires_at
        string last_error "visible para el admin"
    }
    units {
        ObjectId _id PK
        string code UK "estable, en mayusculas"
        string name "unico entre hermanas"
        int level "idx, 1 a 5"
        ObjectId parent_id FK "idx con name, unico"
        array ancestors "idx multikey, ruta desde la raiz"
        ObjectId head_user_id FK
        int order
        string status "active o inactive"
    }
    subrogations {
        ObjectId _id PK
        ObjectId unit_id FK
        ObjectId subrogate_user_id FK
        datetime starts_at
        datetime ends_at "obligatorio salvo VACANCIA"
        string reason
        string document_ref
        datetime cancelled_at
    }
    platforms {
        string _id PK "slug: iam, datos, selloverde"
        string name
        string base_url
        array roles
        string status
    }
    auth_tokens {
        ObjectId _id PK
        ObjectId user_id FK
        string purpose "invite o reset"
        string token_hash "SENSIBLE sha256"
        datetime expires_at "indice TTL"
        datetime used_at
    }
    establishments {
        string rbd PK
        string name
    }
    counterparts {
        ObjectId _id PK
        string rbd FK
        ObjectId user_id FK "NUEVO, opcional"
    }
    audit_log {
        ObjectId _id PK "PROPUESTA pendiente de aprobacion"
        datetime at
        ObjectId actor_id FK
        string action
        string target_type
        string target_id
        object changes "sin hashes ni tokens"
        string bulk_id
    }
    rate_limits {
        string key PK "PROPUESTA cuenta+IP+endpoint"
        int count
        datetime expires_at "indice TTL"
    }
    users ||--o{ users_auth_providers : "embebe"
    users ||--o{ users_access : "embebe"
    users ||--o| users_invitation : "embebe"
    platforms ||..o{ users_access : "platform_id"
    units |o..o{ users : "unit_id"
    establishments |o..o{ users : "rbd"
    units |o..o{ units : "parent_id"
    users |o..o{ units : "head_user_id"
    units ||..o{ subrogations : "unit_id"
    users ||..o{ subrogations : "subrogate_user_id"
    users ||..o{ auth_tokens : "user_id"
    establishments ||..o{ counterparts : "rbd"
    users |o..o{ counterparts : "user_id"
    users ||..o{ audit_log : "actor_id"
```

Nueve colecciones y tres subdocumentos embebidos. Las colecciones existentes son `establishments` (solo se muestran `rbd` y `name`) y
`counterparts`, que gana `user_id` opcional. Las nuevas son `users`, `units`, `subrogations`,
`platforms` y `auth_tokens`; `audit_log` y `rate_limits` son de la épica de endurecimiento
(ADR-014). **Línea continua: subdocumento embebido** (`auth_providers`, `access`, `invitation`
no existen sin su usuario). **Línea punteada: referencia lógica** entre colecciones; igual que
hoy con `rbd`, MongoDB no impone integridad referencial y la validan los services.

Un usuario tiene `unit_id` (si es funcionario SLEP) o `rbd` (si es de un establecimiento),
**nunca ambos ni ninguno**. `units` se referencia a sí misma por `parent_id` y guarda `ancestors`,
la ruta desde la raíz, para consultar un subárbol con un índice. `users.invitation` guarda el
estado de la invitación (cuándo se envió, cuándo vence, último error) para que el admin vea los
fallos del correo sin que `users` tenga que leer `auth_tokens`, que es de `auth` (ADR-013).
`hashed_password` y `token_hash` son sensibles.

### 9.2 ✅ Organigrama del SLEP

```mermaid
flowchart TD
    DE["DE · Dirección Ejecutiva<br/>nivel 1"]:::head
    GAB["GAB · Gabinete<br/>nivel 2"]
    JUR["JUR · Jurídica<br/>nivel 2"]
    COM["COM · Comunicaciones<br/>nivel 2"]
    AUD["AUD · Auditoría<br/>nivel 2"]
    SDGP["SD-GP · Subdirección de Gestión de Personas<br/>nivel 3"]
    SDAF["SD-AF · Subdirección de Administración y Finanzas<br/>nivel 3"]:::head
    SDGT["SD-GT · Subdirección de Gestión Territorial<br/>nivel 3"]
    UATP["UATP · Unidad de Apoyo Técnico Pedagógico<br/>nivel 3"]
    SDPC["SD-PC · Subdirección de Planificación y Control<br/>nivel 3"]
    GPREM["GP-REM · Remuneraciones"]
    GPPA["GP-PA · Procesos Administrativos"]
    GPFD["GP-FD · Formación y Desarrollo"]
    AFCL["AF-CL · Compras y Logística"]
    AFTI["AF-TI · Tecnologías de la Información"]:::head
    AFFIN["AF-FIN · Finanzas"]:::head
    GTGT["GT-GT · Gestión Territorial"]
    GTCAC["GT-CAC · Coordinación de Atención Ciudadana"]
    ATMC["AT-MC · Mejora Continua"]
    ATMS["AT-MS · Monitoreo y Seguimiento"]
    PCINF["PC-INF · Infraestructura"]
    PCMAN["PC-MAN · Mantenimiento"]
    PCCG["PC-CG · Control de Gestión"]
    DE --> GAB & JUR & COM & AUD
    DE --> SDGP & SDAF & SDGT & UATP & SDPC
    SDGP --> GPREM & GPPA & GPFD
    SDAF --> AFCL & AFTI & AFFIN
    SDGT --> GTGT & GTCAC
    UATP --> ATMC & ATMS
    SDPC --> PCINF & PCMAN & PCCG
    AFFIN -. "subroga a SD-AF · VACACIONES · hasta 16-oct-2026 (ejemplo)" .-> SDAF
    classDef head stroke-width:3px,stroke:#d97706
```

Son 23 unidades: 1 de nivel 1, 4 de nivel 2 (asesoras, hijas de Dirección Ejecutiva y sin hijas
propias), 5 de nivel 3 y 13 de nivel 4. No hay unidades de nivel 5, pero el modelo las admite.
Borde grueso: unidades con jefatura en el ejemplo; la línea punteada es una subrogancia vigente
de ejemplo. «Gestión Territorial» aparece dos veces (`SD-GT` nivel 3 y `GT-GT` nivel 4), por eso
el `code` es el identificador y el nombre es un dato.

| Nivel | `code` | Nombre | Padre |
|---|---|---|---|
| 1 | `DE` | Dirección Ejecutiva | — |
| 2 | `GAB` · `JUR` · `COM` · `AUD` | Gabinete · Jurídica · Comunicaciones · Auditoría | `DE` |
| 3 | `SD-GP` | Subdirección de Gestión de Personas | `DE` |
| 3 | `SD-AF` | Subdirección de Administración y Finanzas | `DE` |
| 3 | `SD-GT` | Subdirección de Gestión Territorial | `DE` |
| 3 | `UATP` | Unidad de Apoyo Técnico Pedagógico | `DE` |
| 3 | `SD-PC` | Subdirección de Planificación y Control | `DE` |
| 4 | `GP-REM` · `GP-PA` · `GP-FD` | Remuneraciones · Procesos Administrativos · Formación y Desarrollo | `SD-GP` |
| 4 | `AF-CL` · `AF-TI` · `AF-FIN` | Compras y Logística · Tecnologías de la Información · Finanzas | `SD-AF` |
| 4 | `GT-GT` · `GT-CAC` | Gestión Territorial · Coordinación de Atención Ciudadana | `SD-GT` |
| 4 | `AT-MC` · `AT-MS` | Mejora Continua · Monitoreo y Seguimiento | `UATP` |
| 4 | `PC-INF` · `PC-MAN` · `PC-CG` | Infraestructura · Mantenimiento · Control de Gestión | `SD-PC` |

Los códigos son una propuesta pendiente de validación del usuario; los cuatro dados como
referencia (`GP-REM`, `AF-TI`, `GT-GT`, `PC-INF`) se respetaron. Un nodo de nivel 4 se guarda así:

```json
{"code":"AF-TI","name":"Tecnologías de la Información","level":4,
  "parent_id":"<_id de SD-AF>","ancestors":["<_id de DE>","<_id de SD-AF>"],
  "head_user_id":"<_id>","status":"active"}
```

### 9.3 ✅ `users`

Módulo dueño: `users` (ADR-013). `auth` ya no lee esta colección directamente.

```json
{
  "_id": "ObjectId",
  "email": "nombre.apellido@slepllanquihue.cl",
  "first_name": "…", "last_name": "…",
  "personal_phone": "+56912345678", "work_extension": "4521",
  "is_slep_staff": false, "unit_id": null, "rbd": "7722",
  "positions": ["DOCENTE", "PIE_ENCARGADO"],
  "status": "invited | active | disabled",
  "auth_providers": [
    {"provider": "local", "hashed_password": "…", "password_changed_at": "ISODate", "must_change_password": false},
    {"provider": "google", "subject": "…", "linked_at": "ISODate"}
  ],
  "access": [{"platform_id": "datos", "role": "editor", "granted_at": "ISODate", "granted_by": "ObjectId"}],
  "invitation": {"sent_at": "ISODate", "expires_at": "ISODate", "last_error": null},
  "last_login_at": "ISODate", "last_activity_at": "ISODate",
  "created_at": "ISODate", "created_by": "ObjectId", "updated_at": "ISODate", "updated_by": "ObjectId",
  "disabled_at": null,
  "sessions_revoked_at": null
}
```

- `email` se normaliza (`strip` + `lower`) **antes de guardar y antes de buscar**, y su dominio debe
  estar en `ALLOWED_EMAIL_DOMAINS` (`@slepllanquihue.cl`, también para el personal de
  establecimientos). `work_extension` es un string de dígitos. `personal_phone` es E.164 chileno.
- **`positions`** es una lista de `EstablishmentPosition(str, Enum)`, con **al menos un valor**
  para usuarios de establecimiento y vacía para funcionarios SLEP. Valores cerrados:
  `DIRECTOR`, `UTP_JEFE`, `PIE_ENCARGADO`, `CONVIVENCIA_ESCOLAR`, `INSPECTOR_GENERAL`,
  `SIGE_ENCARGADO`, `SECRETARIO`, `ADMINISTRADOR`, `DOCENTE`, `ASISTENTE_EDUCACION`. Los seis
  primeros coinciden con `CounterpartRole` (`counterparts_entity.py:10-15`), de modo que un
  filtro futuro pueda cruzar ambas colecciones. **No existe `ENCARGADO_CONVIVENCIA`:** duplicaría
  `CONVIVENCIA_ESCOLAR`, el valor al que `seed_service.py:125` mapea `convivencia_encargado`.
- El `role` de la raíz del documento actual pasa a `access[]`, con compatibilidad hacia atrás
  mientras dure la migración (§9.10).

**Invariantes (cada uno con su test):**

| Invariante | Quién lo hace cumplir |
|---|---|
| `is_slep_staff=true` ⇒ `unit_id` con valor, `rbd` nulo y `positions` vacía. `false` ⇒ `rbd` con valor, `positions` con ≥ 1 elemento y `unit_id` nulo. **`null` (sin asignar, F6) ⇒ `unit_id`, `rbd` y `positions` vacíos**; solo el alta automática con Google lo admite (`UserCreateUnassigned`), el alta manual y el CSV exigen asignación, y un usuario ya asignado no vuelve a `null` (el PATCH ignora los `null`) | `check_mode` (compartida por el modelo de alta y la edición) |
| `rbd` existe en `establishments` | `users_service`, vía `establishments_service` (L5) |
| `unit_id` existe y la unidad está activa | `users_service`, vía `units_service` |
| `access[].role` pertenece a `platforms.roles` de esa plataforma; una entrada por plataforma | `users_service`, vía `platforms_service` |
| Toda cuenta creada por el admin (alta, CSV, `bulk-create`) nace con `access: [datos/viewer]` (C26, 2026-10-23); el alta con Google también (C24); el admin sembrado lleva `iam/admin` y `datos/admin` | `users_service.create_many` (`DEFAULT_PLATFORM_ID`, `DEFAULT_ROLE`) |
| Siempre queda al menos un usuario activo con `iam/admin`; no se desactiva ni degrada al último, tampoco en masa | `users_service` |
| Un admin global no puede desactivarse a sí mismo | `users_service` |
| `hashed_password` y `token_hash` no aparecen en ninguna respuesta | un test recorre el JSON completo, como INT02 |

**Índices:** `email` único **parcial** (`{email: {$type: "string"}}`: el admin legado no tiene
correo y dos documentos sin el campo chocarían en un índice único normal);
`auth_providers.subject` único parcial (solo `provider: "google"`); `unit_id`; `rbd`;
`positions` (multikey); `access.platform_id`; `status`; `last_activity_at`.

### 9.4 ✅ `units`

```json
{"_id":"ObjectId","code":"SD-GT","name":"Subdirección de Gestión Territorial","level":3,
  "parent_id":"ObjectId|null","ancestors":["ObjectId(DE)"],"head_user_id":"ObjectId|null",
  "order":3,"status":"active|inactive","created_at":"ISODate","updated_at":"ISODate"}
```

`code` es un slug en mayúsculas, único y **estable: no cambia si la unidad se renombra**; es lo
que el CSV usa para referirla. Invariantes: una sola unidad de nivel 1 sin padre; niveles 2 y 3
cuelgan del nivel 1, el 4 del 3 y el 5 del 4; el nivel 2 no tiene hijas; el nombre es único entre
hermanas; mover reescribe los `ancestors` de todo el subárbol; no se desactiva una unidad con
usuarios activos ni con hijas activas. **Índices:** `code` único; `(parent_id, name)` único;
`ancestors` (multikey); `level`. **Seed:** `units_service.ensure_bootstrap_units()` desde una
constante del módulo, solo con la colección vacía.

### 9.5 ✅ `platforms`

```json
{"_id":"datos","name":"Gestión de Establecimientos","base_url":"https://datos.slepllanquihue.gob.cl",
  "roles":["admin","editor","viewer"],"status":"active"}
```

Sembradas: `iam` (roles `["admin"]`), `datos` y `selloverde` (`["admin","editor","viewer"]`).
`_id` es un slug estable. `iam` es una plataforma lógica (ADR-009). El dominio **de correo** es
`@slepllanquihue.cl`; el **web** es `*.slepllanquihue.gob.cl`. No son el mismo. Las credenciales
y URLs de redirección de las plataformas consumidoras se diseñan en F7 (`04` §10).

### 9.6 ✅ `subrogations` (propiedad de `units`, prioridad Could)

```json
{"_id":"ObjectId","unit_id":"ObjectId","subrogate_user_id":"ObjectId","starts_at":"ISODate",
  "ends_at":"ISODate|null","reason":"VACACIONES|LICENCIA|COMISION|VACANCIA|OTRO",
  "document_ref":"Resolución Exenta N° …|null","created_by":"ObjectId","created_at":"ISODate",
  "cancelled_at":"ISODate|null"}
```

Colección aparte porque el historial crece sin límite (ADR-010). «Vigente» se calcula por fecha,
sin jobs. Reglas: la registra el admin global; quien subroga es un funcionario SLEP activo, no es la
jefatura titular y pertenece a la unidad o a su subárbol; la unidad está activa; no se superponen dos no
canceladas en una unidad (los intervalos contiguos sí caben); `ends_at` es obligatorio salvo `VACANCIA` y
debe ser posterior a `starts_at`. **No transfiere permisos.** Cancelar fija `cancelled_at` y es idempotente.
Las fechas son UTC sin zona. Índices: `(unit_id, cancelled_at, starts_at desc)` y `subrogate_user_id`.
`current` (vigente hoy) no se guarda: se calcula al leer (`units_service._subrogation_public`).

### 9.7 ✅ `auth_tokens` (propiedad de `auth`)

```json
{"_id":"ObjectId","user_id":"ObjectId","purpose":"invite|reset","token_hash":"sha256(…)",
  "expires_at":"ISODate","used_at":"ISODate|null","created_by":"ObjectId","created_at":"ISODate"}
```

El token (`secrets.token_urlsafe(32)`) solo viaja en el correo; la base guarda su sha256 (64 hex).
**Hay un único documento por `(user_id, purpose)`** y emitir uno nuevo lo reemplaza con un `upsert`: invalidar
el anterior y emitir el nuevo es la misma operación atómica (ajuste respecto del borrador, que borraba y
volvía a insertar). Índices: único `(user_id, purpose)`, único `token_hash` y TTL sobre `expires_at`
(`expireAfterSeconds: 0`). Vigencia: 72 h (`invite`) y 24 h (`reset`). El canje es un
`find_one_and_update` con `used_at: null` y `expires_at > ahora`: solo una petición gana. Un documento ya
usado permanece hasta que el TTL lo borre, y un token usado no se vuelve a canjear aunque el usuario
cambie de estado (`test_BE46_*`).

### 9.8 ✅ `counterparts`: cambio

Se agrega `user_id: Optional[str] = None`, nunca obligatorio (ADR-011). Si viene, se valida contra `users`
(`422 user_not_found`); en `PUT`, `""` desvincula y omitirlo lo conserva. El backfill es
`backend/scripts/backfill_counterpart_users.py`: ensayo por defecto, empareja por correo normalizado y solo
escribe con `--apply` (sin pisar un vínculo existente salvo `--overwrite`).

### 9.9 ✅ `audit_log` y `rate_limits` (ADR-014)

```json
{"_id":"ObjectId","at":"ISODate","actor_id":"ObjectId","action":"user.create|access.grant|…",
  "target_type":"user|unit|subrogation","target_id":"…","changes":{"campo":["antes","después"]},"bulk_id":"string|null"}
```

`audit_log` es solo de agregado (el service no expone ninguna operación que edite o borre; un test lo
verifica sobre el AST); `changes` jamás contiene hashes, contraseñas ni tokens y `personal_phone` se enmascara
(`[REDACTED]`). `actor_id` es `null` para acciones del sistema (arranque, seed). `bulk_id` agrupa un lote. Las
acciones son: `user.create|update|disable|enable|invite|password_reset|password_set|autoprovision` (esta última: alta automática con Google, `actor_id` nulo),
`access.grant|revoke`, `unit.create|update|move|deactivate|activate|head`, `platform.update`,
`subrogation.create|cancel`, `resource_grant.create|revoke` (ADR-021). Una operación fallida (409) o sin cambios reales no deja registro. Índices:
`(at desc)`, `(target_type, target_id, at desc)`, `(actor_id, at desc)` y `bulk_id` (disperso).

`rate_limits` guarda `{key, count, expires_at}`; la clave es `<alcance>:<sha256[:32]>` de lo que se limita
(correo, IP, id), así que no contiene datos en claro. Índices: único `key` y TTL sobre `expires_at`. Es una
ventana fija por clave: al vencer, la siguiente `hit` abre una nueva.

### 9.9.1 ✅ `resource_grants` (propiedad de `access`, ADR-021 fase 1)

```json
{"_id":"ObjectId","resource_type":"portal_resource|vault","resource_id":"string | \"*\"",
 "subject_type":"user | unit","subject_id":"id de la persona o de la unidad","include_subunits":"bool",
 "granted_by":"id","granted_at":"ISODate"}
```

Una fila = «esta persona puede **ver** este recurso». `resource_id: "*"` cubre todos los recursos de ese tipo
(p. ej. todas las bóvedas). El sujeto es una persona o (fase 4) una unidad: cubre a quien tenga `unit_id` = esa unidad y,
con `include_subunits`, a quien esté en un descendiente (`units.ancestors`, ADR-010). Quien no tiene unidad no queda cubierto. Índices: único `(resource_type, resource_id, subject_type, subject_id)` y
`(subject_type, subject_id, resource_type)` para «¿qué puede ver esta persona?». Cada alta y baja se audita
como `resource_grant.create|revoke` (objetivo `resource_grant`). Solo `iam/admin` la escribe.

### 9.9.2 ✅ `vault_credentials` (propiedad de `vault`, ADR-021 fase 2)

```json
{"_id":"ObjectId","rbd":"string","name":"string","username":"string | null","password_enc":"token Fernet",
 "url":"http(s)://… | null","created_by":"id","created_at":"ISODate","updated_by":"id","updated_at":"ISODate"}
```

Varias credenciales por establecimiento (SIGE es una más). `password_enc` se cifra con Fernet y la llave
`VAULT_KEY`; **no sale en ninguna respuesta** salvo `POST …/reveal` (`03` §8.6), no entra en `audit_log` y no
se guardan contraseñas antiguas. Índice `(rbd)`. Cambios auditados como `vault.create|update|delete` y
`vault.reveal` (objetivo `vault`, `target_id` = id de la credencial); el log lleva `rbd`, `name` y los campos
visibles que cambiaron, y de la contraseña solo `password_changed: true`.

### 9.9.3 ✅ `portal_topics` y `portal_resources` (propiedad de `portal`, ADR-021 fase 3)

```json
// portal_topics
{"_id":"ObjectId","name":"string","parent_id":"id del tema padre | null"}
// portal_resources
{"_id":"ObjectId","title":"string","url":"http(s)://…","description":"string | null","platform":"string",
 "topic_id":"id","unit_id":"id | null","data_categories":["students|sensitive|external|staff|internal"],"catastro_level":"0 | 1 | 2","visibility":"org | restricted",
 "cover_type":"image/png | image/jpeg | image/webp | null","cover_data":"bytes | null",
 "created_by":"id","created_at":"ISODate","updated_by":"id","updated_at":"ISODate"}
```

Los temas tienen **dos niveles** (el padre no puede tener padre) y un tema con subtemas o recursos no se borra.
`platform` se detecta del host de la URL al guardar (tabla fija en `portal_service._PLATFORMS`; otro host se
muestra tal cual). `catastro_level` **lo deduce el servidor** del cuestionario `data_categories` (`portal_entity.level_of`): cualquiera de `students`, `sensitive` o `external` → 2; si no, `staff` o `internal` → 1; ninguna → 0. El cliente no lo envía. `visibility` nace de ese nivel: `restricted` si es 2, `org` si es 0 o 1; subir el nivel
a 2 restringe sin esperar al administrador, y solo `iam/admin` cambia `visibility` directamente. `unit_id` es la
unidad responsable y no da permisos. Quién ve un recurso `restricted` lo deciden las concesiones
`resource_type="portal_resource"` de `resource_grants` (§9.9.1); al borrar el recurso se borran sus concesiones.
`cover_*` es la carátula opcional (una imagen que ilustra la tarjeta cuando el enlace solo muestra un login): hasta 512 KB, tipo por sus primeros bytes (sin SVG), guardada en el mismo documento y **excluida por proyección de listas y lecturas** (`has_cover` la anuncia; los bytes salen solo por `GET …/cover`). Índices: `portal_topics(parent_id)` y `portal_resources(topic_id)`. Auditoría: `portal_topic.*` y
`portal_resource.*` (`create|update|delete`).

### 9.9.4 ✅ Colecciones de `reminders` (ADR-022, S2; `test_BE71_*` y `test_BE72_*`)

Diez colecciones propias del módulo, con prefijo `reminder`. **No leen `users` ni `units`**: de la plataforma solo
consumen la sesión y el acceso. Las fechas son cadenas ISO (ADR-005); las marcas de tiempo, `ISODate` sin zona.
Los índices se crean en `DatabaseService.ensure_indexes`.

```json
// reminders: un indicador por recordatorio
{"_id":"ObjectId","teams":["slug"],"indicator_id":"id","indicator_name":"copia del texto",
 "mdvs":[{"id":"hex","text":"copia del texto"}],"to":["correo"],"cc":["correo"],
 "first_on":"AAAA-MM-DD","second_on":"AAAA-MM-DD","due_on":"AAAA-MM-DD","drive_url":"https://drive.google.com/…",
 "template_id":"id","note":"string ≤ 300","last_notice_on":"AAAA-MM-DD | null","first_sent":"bool (R44: un «enviar ahora» antes de first_on ya fue el primer aviso)","cancelled_at":"ISODate | null",
 "created_by":"id","created_at":"ISODate","updated_at":"ISODate"}
// reminder_deliveries: una por (recordatorio, MdV)
{"_id":"ObjectId","reminder_id":"id","mdv_id":"hex","status":"pending|under_review|approved|rejected|cancelled",
 "holds":"true | (ausente)","notified":"bool (rechazo avisado)","notify_token":"transitorio mientras se envía el aviso de rechazo","rejection_template_id":"plantilla elegida al rechazar | (ausente)","observation":"string","delivered_by":"correo | (ausente)","delivered_at":"ISODate | (ausente)",
 "history":[{"from":"…","to":"…","by":"correo","at":"ISODate","note":"string","delivered_by":"correo (solo al marcar)"}],
 "created_at":"ISODate","updated_at":"ISODate"}
// reminder_notice_log: solo agregado
{"reminder_id":"id","on":"AAAA-MM-DD","type":"first|second|final|overdue|manual|review","recipients":3,"ok":true,"error":"código","at":"ISODate"}
// reminder_holidays: _id = la fecha ISO        reminder_instruments: {abbr, name, legacy_id, active}
// reminder_teams: {slug, name, active}
// reminder_indicators: {legacy_id, instrument_id, team_slugs, name, active,
//                       mdvs:[{id:"hex", seed_key, text, active}]}   (los MdV llevan un `id` propio y estable)
// reminder_directory: {email (minúsculas), name, kind: persona|grupo, created_at}
// reminder_groups: {name, name_key, emails, created_by, created_at}
// reminder_templates: {kind: aviso|rechazo, name, name_key, subject, blocks:[{type, value}], active, default, created_by, created_at, updated_at}
```

**Garantías en la base, no en el código.** `reminder_deliveries` tiene un índice único sobre
`(reminder_id, mdv_id)` y otro **único parcial sobre `mdv_id` con filtro `holds: true`**: un MdV está en un solo
recordatorio activo. `holds` es `true` mientras la entrega está `pending`, `under_review` o `rejected`; aprobar o
cancelar lo quita (el MdV queda libre) y reabrir lo vuelve a poner, así que reabrir falla con `mdv_taken` si otro
recordatorio ya lo tomó. Una entrega cambia de estado solo si sigue en el estado de origen (el filtro del `update`
lleva `status`), de modo que dos marcas simultáneas no pasan las dos. `reminders.last_notice_on` se reserva con
una actualización condicional antes de enviar y se devuelve si el envío falla (un correo por recordatorio y día).
`reminder_templates` tiene un índice único parcial por `kind` con `default: true` (una predeterminada por tipo).
No hay transacciones: la creación compensa a mano. `reminder_deliveries` **sustituye** la idea de una colección de
reservas de MdV. El texto del indicador y de los MdV se **copia** al crear el recordatorio (R24). Reglas:
`backend/app/reminders/REGLAS.md`.

### 9.10 ✅ Migración del admin sembrado

Hoy el único usuario es `{username, hashed_password, full_name, role}` (§6) y no tiene correo.
`users_service.ensure_bootstrap_admin()` (invocado por `run_bootstrap()` en `main.py`, desde el `lifespan`, **después** de
`db_service.connect()`, que ya hace seed de establecimientos e índices) lo migra en el mismo `_id`: `email` desde
`BOOTSTRAP_ADMIN_EMAIL` (obligatoria, sin default), `auth_providers` con el hash original,
`access` `iam/admin` y `datos/admin`, `status: active`, y la unidad `AF-TI`. Es idempotente y
tolera la carrera de dos workers (`DuplicateKeyError`). Con la base vacía crea el admin con
`ADMIN_PASSWORD` y `must_change_password: true`. `seed_service._seed_admin_user` se retira, y
`ensure_bootstrap_units()` corre antes. Rollback: el documento conserva `username`,
`hashed_password` y `role` durante la migración, así que volver al código anterior sigue
funcionando.

### 9.11 Campos sensibles nuevos

| Campo | Ubicación | Tratamiento previsto |
|---|---|---|
| `users.auth_providers[].hashed_password` | `users` | Nunca sale. Test que recorre el JSON. |
| `auth_tokens.token_hash` | `auth_tokens` | Nunca sale. |
| `users.personal_phone` | `users` | Dato personal (Ley 19.628; Ley 21.719 desde dic-2026). Fuera de la proyección del listado; solo lo ven el admin global y el propio usuario. |
| `users.email`, nombres | `users` | Visibles solo para `iam/admin` y el propio usuario; `GET /api/units` solo expone id y nombre a mostrar de las jefaturas. |
| `GMAIL_REFRESH_TOKEN`, `GOOGLE_CLIENT_SECRET`, `SMTP_PASSWORD` | entorno | Secretos como `JWT_SECRET`. Nunca en el repo ni en logs. `SMTP_PASSWORD` (ADR-017) da acceso SMTP e IMAP a la casilla remitente. |

### 9.12 Ciclo de vida del usuario

```mermaid
stateDiagram-v2
    [*] --> invited : alta por admin, CSV o bulk-create (invitación enviada)
    invited --> invited : invitación vencida o correo fallido, el admin reenvía (token nuevo)
    invited --> active : primer acceso (canje del enlace o primer login con Google)
    invited --> disabled : desactivación (individual o masiva)
    active --> disabled : desactivación (individual o masiva)
    disabled --> active : reactivación, si tiene contraseña o Google vinculado
    disabled --> invited : reactivación sin credencial (supuesto A4)
    active --> active : restablecimiento por el admin (enlace reset, cierra sesiones)
```

Todo usuario nace `invited` (alta individual, CSV o `bulk-create`). Si el correo falla, sigue
`invited` y `users.invitation.last_error` lo muestra; si el enlace vence, el admin reenvía y se
emite un token nuevo que invalida el anterior. Pasa a `active` con el primer acceso (canje del
enlace o primer login con Google). Desactivar es el «eliminar» (soft delete): corta la sesión en
la siguiente petición y es reversible. Reactivar deja `active` si el usuario tiene contraseña o
Google vinculado; si nunca definió credencial, vuelve a `invited`. Restablecer la contraseña
deja `active` y cierra las sesiones abiertas.
