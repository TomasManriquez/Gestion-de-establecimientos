# Brief: módulo `reminders` en Gestión de Establecimientos (v3)

> Para el agente de Claude Code. Léelo completo antes de tocar código.
> **La fuente de verdad del diseño es `06` ADR-022 (aceptada el 2026-11-09).** Si este brief y el ADR difieren, manda el ADR.
> Lee también `05-guia-de-extension.md`, `06` (ADR-009, ADR-012, ADR-015, ADR-017) y `04-seguridad-y-acceso.md`.
> Cambios de la v3 respecto de la v2 (2026-11-09): un solo indicador por recordatorio; equipos propios del módulo (no
> `units`); grupos de acceso rápido; catálogo, directorio y feriados ya normalizados; decisiones de §5 resueltas.

## 1. Objetivo

Traspasar a esta plataforma (FastAPI + MongoDB) un sistema que hoy vive en Sheets + Apps Script + AppSheet:
**recordatorios por correo para que los equipos entreguen los medios de verificación (MdV) de un indicador**, con el
estado de cada documento visible para todos los destinatarios.

**Por qué fallaba el anterior:** un mismo enlace en el correo cambiaba el estado de toda la tarea sin saber quién
hacía clic. Aquí el correo sigue siendo uno por recordatorio, pero la acción ocurre **después de iniciar sesión** y
**por documento**.

## 2. Material de partida (sin versionar, en `pre-reminders/`)

| Qué | Dónde | Estado |
|---|---|---|
| Código de la primera traducción (entidad, reglas puras, service, plantillas, 38 pruebas con `mongomock`) | `pre-reminders/reminders_*.py`, `test_*.py`, `conftest.py` | Reutilizable en parte; ver §3.6 |
| Reglas del modelo anterior | `pre-reminders/REGLAS.md` | R1, R2 (parcial), R4, R13–R15 y R18 **obsoletas**; hay que reescribirlo |
| Catálogo normalizado | `pre-reminders/seed/catalog_seed.json` | 7 instrumentos, 10 equipos, 107 indicadores, 190 MdV, 9 feriados |
| Directorio normalizado | `pre-reminders/seed/directory_seed.csv` | `correo;nombre;tipo`, 314 filas (9 alias) |
| Planilla original y Apps Script | `pre-reminders/pre-appscritps/`, `data_model.json` | Solo referencia. Se migra el catálogo, no el historial |

**Supuestos del brief v2, ya verificados contra el repo:** `settings.PUBLIC_BASE_URL` existe y es obligatoria;
`users` usa `first_name`/`last_name` (no `full_name`); **`mail_service.send(to: str, …)` no admite varios
destinatarios ni CC** (hay que extenderlo); no existen catálogos ni feriados en la plataforma; el rol `reviewer` no
existe (se resuelve con la plataforma `recordatorios`); `PLATFORMS_SEED` solo se siembra con la colección vacía.

## 3. Modelo

### 3.1 Creación del recordatorio

```
Instrumento
 └─ Equipo(s) (1 o más)        → filtran los indicadores disponibles
     └─ Indicador (uno solo)   → trae sus MdV y su carpeta de Drive raíz
         └─ Destinatarios      → "Para" (autocompletado del directorio, o un grupo guardado) y "CC"
             └─ MdV            → por cada uno, etiqueta opcional "dirigido a": un correo o "equipo completo"
```
Más: fecha límite y días antes del primer aviso. Si hace falta otro indicador, es otro recordatorio.
Los indicadores sin MdV (84 a 89) no se ofrecen hasta que se les cargue uno.

### 3.2 Directorio y grupos de acceso rápido

- `reminder_directory` (`correo`, `nombre`, `tipo` persona|grupo). Se carga con un script idempotente; **no es `users`**.
  El autocompletado sugiere solo `tipo=persona`: los alias no inician sesión y **no hay lista de excepciones en el código**.
- Se puede escribir un correo que no esté en el directorio (dirección válida). Si es de un dominio permitido se agrega
  al directorio como persona (default a confirmar); si es de otro dominio recibe el correo pero no puede marcar, y la
  interfaz lo advierte, igual que si lo escrito coincide con un `tipo=grupo`.
- Al crear un recordatorio se puede **guardar la selección como grupo** con nombre propio (compartido entre
  editores, con `created_by`). Elegir un grupo **copia** sus correos al recordatorio.
- El recordatorio guarda una **copia** de sus destinatarios: quitar un correo del recordatorio no lo quita del grupo,
  y cambiar el grupo no altera recordatorios ya creados. Quitar un correo de un grupo es una acción aparte.
- **No se lee ni se escribe `users` ni `units`.** El módulo solo consume la sesión y el acceso.

### 3.3 Entregas

Una por **(recordatorio, MdV)**, índice único. Campos: `status`, `observations`, `history`, `directed_to`
(informativo, no restringe), `submitted_by`, `updated_at`. Puede marcar cualquier persona con sesión cuyo correo esté
entre los destinatarios guardados del recordatorio; el rol de plataforma no interviene.

### 3.4 El correo (como máximo uno por recordatorio y día, solo en los días del calendario)

- **Para:** correos seleccionados. **CC:** los agregados. **Asunto:** `Instrumento - Indicador`.
- **Cuerpo:** saludo, fecha límite y la lista de MdV activos (`pending`, `rejected`; los rechazados con su observación).
- Dos botones: **Carpeta Drive** y **Entregar** (`/recordatorios/{id}`, sin secreto: la identidad la da el login).
- Los destinatarios salen siempre del recordatorio guardado. No hay endpoint genérico de envío (ADR-012).

### 3.5 La vista del enlace

1. Login con Google. 2. «Qué está entregando»: todos los MdV del recordatorio, con casilla, quién lo marcó, estado y
fecha de actualización; se marcan uno o varios y se confirma. 3. Todos los destinatarios ven el mismo estado.
Etiquetas: `pending`→pendiente, `under_review`→en revisión, `approved`→entregado, `rejected`→observado (con la
observación). Solo `pending` y `rejected` tienen casilla habilitada.

### 3.6 Reglas

- **Se conservan:** máquina de estados (R3), observaciones al rechazar (R5), transiciones atómicas e idempotentes (R6),
  estado derivado (R7), calendario (R8–R12), envío manual (R16), «hoy» en `America/Santiago` (R17).
- **Cambian:** la deduplicación diaria pasa de la entrega al recordatorio (reserva condicional sobre
  `last_notice_on`, que se libera si el envío falla); el recordatorio deja de avisar sin MdV activos; la confirmación
  múltiple aplica cada transición por separado y de forma atómica.
- **Rechazo:** el aviso va a todos los destinatarios.

## 4. Convenciones de la plataforma (obligatorias)

- Receta de módulos (`05` §1). Los archivos extra `reminders_rules.py` y `reminders_templates.py` los cubre ADR-022.
- El service no importa `fastapi`, recibe ids o valores (no `current_user`), lanza errores de dominio con `code`.
- Escrituras devuelven el documento (BE-07). Pydantic v2. Toda ruta declara `require_access` (las de marcar, `None`).
- Correo solo por `mail_service.send`, extendido de forma compatible hacia atrás (lista en `to`, `cc` opcional).
- Rutas bajo `/api/v1/reminders/…` (D10). Sin endpoint de envío genérico.
- Tests con `mail_service` y `db_service` mockeados; las pruebas de concurrencia también contra Mongo real.

## 5. Decisiones

Resueltas el 2026-11-09: `directed_to` solo informativa · dependencia del alta automática de Google para quien no
tiene cuenta · plataforma `recordatorios` para quien gestiona · un indicador por recordatorio · grupos de acceso rápido
creados por el usuario · DAF se queda como `DAF` · los alias de grupo no se sugieren, sin excepciones en el código · migrar solo catálogo, directorio y feriados.

**Defaults aceptados el 2026-11-09 junto con el ADR-022:**
1. Asunto: `Instrumento - Indicador`.
2. El correo lista solo los MdV pendientes y rechazados.
3. El rechazo se avisa a todos los destinatarios.
4. Un correo puede estar en varios grupos y equipos.
5. Los correos escritos a mano que no están en el directorio se agregan a él (solo de dominios permitidos).

## 6. Trabajo pendiente, en orden

1. Aprobar ADR-022. Crear la plataforma `recordatorios` (script de alta, no solo seed).
2. Colecciones con prefijo `reminder*` e `ensure_indexes()` al arrancar; script de carga del catálogo, directorio y feriados.
3. Extender `mail_service.send` (lista en `to`, `cc`) sin romper invitaciones ni restablecimientos; probarlo.
4. Adaptar entidad, reglas, service, plantillas y pruebas al conftest real; reescribir `REGLAS.md`.
5. Controller: crear/editar, catálogo, directorio, grupos, vista del recordatorio, confirmación múltiple,
   aprobar/rechazar/cancelar, enviar ahora.
6. Frontend: formulario jerárquico (§3.1) y «Qué está entregando» (§3.5).
7. Job diario desde el cron del host; `tzdata` en `requirements.txt`; documentar en `07`. Actualizar `02`, `03`, `04`.

## 7. Criterios de aceptación

- Quitar un correo de un recordatorio no lo quita del grupo ni del directorio.
- Un grupo guardado aparece en el siguiente recordatorio con sus correos.
- Una persona marca un MdV: solo ese MdV cambia, y todos los destinatarios ven el cambio con fecha.
- Alguien que no es destinatario inicia sesión y abre el enlace: ve que no tiene acceso y no puede marcar.
- Dos ejecuciones del job el mismo día envían un solo correo por recordatorio.
- Un rechazo muestra la observación y el MdV vuelve a aparecer en los avisos.
- El estado del recordatorio siempre se calcula.
- Los indicadores sin MdV no se pueden elegir al crear un recordatorio.
