# Reglas de negocio del módulo `reminders`

Fuente: ADR-022 (`Documentacion/06-decisiones-adr.md`). Cada regla está implementada en
`reminders_rules.py` (R01-R24) o `reminders_templates.py` (R25-R30) con su identificador en el docstring, y
verificada por `tests/test_BE69_reminders_rules.py` y `tests/test_BE70_reminders_templates.py` (el nombre de cada
test lleva el identificador). Son reglas **puras**: no tocan la base ni el correo; el service (segmento S2-S3) las
aplica con los datos guardados. Las marcadas **(propuesta)** no salieron de una decisión explícita: confirmar.

## Accesos

| ID | Regla |
|---|---|
| R01 | Plataforma `recordatorios`, solo por concesión desde Usuarios. `viewer`: ve todo el panel. `editor`: además crea, edita, cancela, «enviar ahora», revisa entregas, grupos y **elige** plantillas. `admin`: además **edita** plantillas, catálogo, feriados y directorio. Sin rol o con un rol desconocido: nada. |
| R02 | Destinatario = su correo está en `to` o `cc` del recordatorio, sin distinguir mayúsculas. |
| R03 | Ve el detalle de un recordatorio quien tiene cualquier rol, o el destinatario aunque no tenga rol. |
| R04 | Marca una entrega solo un destinatario. Ser `editor` o `admin` no basta. |

## Entregas (una por recordatorio y MdV)

| ID | Regla |
|---|---|
| R05 | Entran en los avisos los MdV `pending` y `rejected`. Lo que está en revisión no se recuerda. |
| R06 | Transiciones: destinatario `pending→under_review` y `rejected→under_review`; revisor `under_review→approved`, `under_review→rejected`, **`approved→under_review` (reabrir, en cualquier caso)** y `pending→cancelled` (quitar el MdV). Ninguna otra. Un recordatorio cancelado no admite ninguna. |
| R07 | Rechazar exige observación de 5 a 300 caracteres. El correo de rechazo va a todos los destinatarios. |
| R08 | Un MdV está ocupado mientras su entrega está `pending`, `under_review` o `rejected` en un recordatorio no cancelado. Aprobarla lo libera (se puede pedir en otro período). |
| R09 | Reabrir un aprobado lo vuelve a ocupar: no se puede si otro recordatorio activo ya lo tomó. |
| — | Un `editor` que además es destinatario puede aprobar lo que él mismo marcó, sin registro especial. |

## Calendario y estado

| ID | Regla |
|---|---|
| R10 | «Hoy» es la fecha en `America/Santiago`. |
| R11 | Día hábil: lunes a viernes que no sea feriado (`reminder_holidays`). |
| R12 | `{dias_habiles}`: días hábiles después de hoy hasta la fecha límite inclusive; 0 = vence hoy; negativo = días hábiles vencido. `{plazo}` lo dice en palabras. |
| R13 | Aviso automático, uno por día hábil como máximo: primer aviso, segundo aviso, ventana final (los últimos 5 días hábiles **hasta la fecha límite inclusive**) y, pasada la fecha, **vencido** cada día hábil hasta cumplir o cancelar. **Si el segundo aviso cae dentro de la ventana final, sale como aviso urgente** (el mismo tipo que la ventana). No sale si no queda nada abierto o si ya salió uno hoy. |
| R14 | «Enviar ahora» se puede cualquier día, aunque ya haya salido uno, pero **cuenta como el correo del día**. **No reemplaza al segundo aviso:** enviado entre el primero y el segundo, el segundo sale igual en su fecha. Excepción: enviado **el mismo día** que toca un aviso, ese correo es el del día y el automático no sale (uno por día). Enviado **antes de la primera fecha**, es el primer aviso (R44). Falla si no hay nada abierto. |
| R15 | Estado derivado: `cancelled`; si hay algo abierto, `alert` (≤ 5 días hábiles o vencido) o `pending`; si no, `review` si hay algo en revisión; si no, `done`. Las entregas canceladas no cuentan. |

## Formulario (crear y editar)

| ID | Regla |
|---|---|
| R16 | Se parte por el equipo (uno o más): solo se ofrecen indicadores activos de esos equipos con al menos un MdV activo. |
| R17 | Al menos un MdV, sin repetir, activos, del indicador y no ocupados (R08). |
| R18 | Primer aviso **posterior a hoy** (también con «crear y enviar ahora»); segundo aviso posterior al primero; fecha límite no anterior al segundo. **Las tres en día hábil (propuesta).** Al editar, una fecha que no cambió puede estar en el pasado. |
| R19 | Correos válidos, sin repetir; un CC no repite un Para; al menos un Para; **50 en total como máximo (propuesta, ⚠️ tope real sin verificar)**. Advierte sin bloquear: otro dominio (recibe pero no marca) y alias de grupo (no inicia sesión). |
| R20 | Carpeta de Drive obligatoria: `https://drive.google.com/…`. |
| R21 | Comentario adicional opcional, hasta 300 caracteres. |
| R22 | Plantilla elegida: activa y del tipo que corresponde (aviso al crear, rechazo al rechazar). |
| R23 | Al editar: cambian destinatarios, fechas, plantilla, comentario y carpeta; se **agrega** un MdV libre del mismo indicador; se **quita** uno solo si está pendiente; nunca queda sin MdV; el indicador no cambia. |
| R24 | Al crear se **copia** el texto del indicador y de los MdV: un renombrado posterior del catálogo no lo altera. |

## Plantillas de correo

| ID | Regla |
|---|---|
| R25 | Bloques `texto`, `medios`, `nota`, `boton`, `carpeta`; nombre ≤ 60, asunto de una línea ≤ 150, texto ≤ 1000, botón ≤ 40, hasta 20 bloques. Variables cerradas: `{instrumento}`, `{indicador}`, `{vencimiento}`, `{dias_habiles}`, `{plazo}`; una desconocida no se guarda. No hay variable con el nombre de una persona ni de un equipo: el correo es uno solo para todos los destinatarios y el saludo es «Estimados(as):». |
| R26 | **(propuesta)** Toda plantilla tiene un bloque `medios` y uno `boton`: sin ellos el correo no sirve para entregar. |
| R27 | Sin bloque `nota` se guarda **con advertencia**: el comentario adicional o la observación no llegarían al correo. |
| R28 | Por tipo, exactamente una predeterminada y activa; para desactivarla primero se elige otra. |
| R29 | Todo texto y todo dato se escapa; el asunto queda en una línea; `nota` se omite si no hay comentario; los rechazados llevan su observación; el botón apunta a `/recordatorios/{id}`. |
| R30 | `{dias_habiles}`, `{plazo}` y `{vencimiento}` se calculan **en cada envío**, no al crear. |

## API (S3)

| ID | Regla |
|---|---|
| R31 | Un recordatorio que la persona no puede ver (R03) responde `404`, igual que uno inexistente. `/mine` lista los activos donde su correo está en `to` o `cc`. |
| R32 | Marcar es por lote: lo que ya no se puede marcar se informa en `failed` y no frena al resto; si nada pasó, el error es el del primero. Las entregas deben ser del recordatorio de la URL. |
| R33 | Aprobar, rechazar y reabrir tienen el mismo formato de lote; rechazar valida la observación **antes** de cambiar nada. |
| R34 | Solo `admin` crea y edita plantillas y mantiene el catálogo y los feriados; el editor elige entre las plantillas activas. |
| R35 | Un correo escrito a mano, de dominio permitido y fuera del directorio, se agrega como persona; uno de otro dominio no. |
| R36 | Cancelar libera los MdV abiertos y en revisión; las aprobadas quedan. Los MdV quitados al editar quedan `cancelled` y reactivarlos reutiliza su entrega. |

## Correo y job (S4)

| ID | Regla |
|---|---|
| R37 | Un solo correo para todos: `Para` = `to`, `CC` = `cc`. La lista trae solo lo abierto (`pending`, `rejected`); lo rechazado lleva su observación. El botón apunta a `PUBLIC_BASE_URL/recordatorios/{id}`, sin secreto. |
| R38 | Si el envío falla se devuelve la reserva del día (el cron reintenta), se deja en la bitácora con el código y se responde `mail_failed`. El job continúa con los demás recordatorios. |
| R39 | El recordatorio sigue enviándose con su plantilla aunque esté inactiva; si la plantilla ya no existe, con la predeterminada del tipo. |
| R40 | Rechazar guarda primero y avisa después, a **todos** los destinatarios, con la plantilla de rechazo: un correo por cada observación distinta. Si el correo falla el rechazo se conserva y `retry-rejection-notice` lo reintenta; una entrega vuelta a rechazar se avisa de nuevo. |
| R41 | «Crear y enviar ahora» crea y envía como «enviar ahora» (R14); si el correo falla, el recordatorio queda creado. La primera fecha sigue siendo posterior a hoy (R18). |
| R42 | El job es idempotente: dos ejecuciones simultáneas o repetidas el mismo día envían un solo correo por recordatorio (reserva atómica de `last_notice_on`). |
| R43 | **Quién entregó el archivo.** Al marcar se guarda `delivered_by` (por defecto quien marca; si se indica otra persona, debe ser destinataria, si no `invalid_deliverer` y no cambia nada) y `delivered_at`. Quien marca queda siempre en `history.by`, tomado de la sesión: lo declarado no suplanta a nadie. Rechazar o reabrir no lo borra; volver a marcar lo reemplaza. |
| R44 | **«Enviar ahora» antes de la primera fecha es el primer aviso.** Si se envía (o se crea con «Crear y enviar ahora», R41) cuando hoy es anterior a `first_on`, el recordatorio queda con `first_sent` y el job no envía otro el día de `first_on`. Solo se marca si el correo salió. El segundo aviso y la ventana final no cambian. |
| R45 | **Aviso a quienes revisan.** Cada acción de marcar entrega envía **un** correo a las cuentas activas con rol `editor` o `admin` en `recordatorios` (los mismos que pueden aprobar o rechazar; se conceden en Usuarios › Accesos, no hay otra lista): quién entregó, qué medios y el enlace al seguimiento. Es de mejor esfuerzo: si el correo falla o no hay revisores, la entrega queda marcada igual y se anota en la bitácora (`type: review`). No cuenta como el correo del día (R13/R14). |
| R46 | **Los envíos se pueden ver.** Cada correo queda en `reminder_notice_log` y en el log de la aplicación (`warning` si falló). El administrador los consulta en `GET /{id}/notices` y en el seguimiento, dentro del recordatorio (lista «Envíos»). |
| R47 | **Un corte o un error no dejan estado a medias.** Al crear, el recordatorio se guarda **antes** que sus entregas (si el proceso muere en medio, queda un recordatorio que se puede cancelar, nunca entregas que bloquean MdV sin dueño). Agregar un MdV al editar se deshace si el recordatorio se canceló mientras tanto (`reminder_cancelled`). Un error inesperado al enviar un aviso devuelve la reserva del día, queda en la bitácora (`unexpected_error`) y no frena a los demás recordatorios del job (aparece en `failed`). |
| R48 | **El correo de rechazo no se duplica ni cambia de plantilla.** Se reserva (`notified` con una marca propia) antes de enviar, así que dos clics o dos pestañas lo mandan una vez; si falla, la reserva se devuelve. La plantilla elegida al rechazar se guarda (`rejection_template_id`) y el reintento la usa. |
