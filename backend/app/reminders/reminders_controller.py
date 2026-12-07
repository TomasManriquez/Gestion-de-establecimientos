"""Rutas del módulo reminders (ADR-022, punto 10). Bajo `/api/v1/reminders` (D10).

Toda ruta declara `require_access` (D3/D4). Las de la plataforma `recordatorios` piden rol; las del destinatario
(`/mine`, el detalle y marcar) piden solo sesión y deciden por el correo, porque ser destinatario no requiere
concesión (ADR-022, punto 4). Una cosa que la persona no puede ver responde 404, igual que una inexistente.
El service no recibe al usuario (L3): recibe su id o su correo como valores.
"""
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.auth.auth_entity import AccessContext
from app.auth.auth_service import require_access
from app.reminders import reminders_service as svc
from app.reminders.reminders_entity import (
    PLATFORM_ID, CatalogPatch, DeliveryIds, GroupBody, HolidayBody, MarkBody, RejectBody, ReminderCreate, ReminderUpdate,
    TemplateBody,
)
from app.reminders.reminders_rules import ReminderError, can_view_reminder

router = APIRouter(prefix="/api/v1/reminders", tags=["reminders"])
_ANY = Depends(require_access(None))
_VIEW = Depends(require_access(PLATFORM_ID, {"admin", "editor", "viewer"}))
_EDIT = Depends(require_access(PLATFORM_ID, {"admin", "editor"}))
_ADMIN = Depends(require_access(PLATFORM_ID, {"admin"}))

_C, _U, _N, _F = (status.HTTP_409_CONFLICT, status.HTTP_422_UNPROCESSABLE_ENTITY, status.HTTP_404_NOT_FOUND,
                  status.HTTP_403_FORBIDDEN)
_ERRORS = {
    "not_found": (_N, "No encontrado"), "indicator_not_found": (_N, "El indicador no existe"),
    "not_recipient": (_F, "No eres destinatario de este recordatorio"),
    "forbidden_transition": (_F, "Esta acción no te corresponde"),
    "invalid_transition": (_C, "Ese paso no es válido para el estado actual"),
    "stale_state": (_C, "Otra persona cambió el estado antes; actualiza e intenta de nuevo"),
    "mdv_taken": (_C, "Un medio de verificación ya está en otro recordatorio activo"),
    "mdv_not_removable": (_C, "Solo se puede quitar un medio de verificación pendiente"),
    "invalid_deliverer": (_U, "La persona que entregó debe ser destinataria del recordatorio"),
    "reminder_cancelled": (_C, "El recordatorio está cancelado"), "nothing_to_send": (_C, "No hay nada abierto que enviar"),
    "name_taken": (_C, "Ya existe uno con ese nombre"), "group_not_empty": (_C, "Un grupo necesita al menos un correo"),
    "default_required": (_C, "Para quitar la predeterminada, elige otra"),
    "default_inactive": (_C, "La predeterminada no puede estar inactiva"),
    "template_kind_locked": (_U, "No se puede cambiar el tipo de una plantilla"),
    "mail_failed": (status.HTTP_502_BAD_GATEWAY, "No se pudo enviar el correo; intenta de nuevo"),
}


def _fail(exc: ReminderError) -> HTTPException:
    code, message = _ERRORS.get(exc.code, (_U, "Dato inválido"))
    return HTTPException(code, detail={"code": exc.code, "message": message, "detail": exc.detail})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _email(ctx: AccessContext) -> str:
    return (ctx.user.get("email") or "").strip().casefold()


async def _run(coro):
    try:
        return await coro
    except ReminderError as exc:
        raise _fail(exc)


# ---------------------------------------------------------------------------------------------- contexto
@router.get("/context")
async def get_context(ctx: AccessContext = _ANY):
    """Rol y acciones de quien consulta (para mostrar u ocultar el menú y los botones)."""
    return svc.context(ctx.user)


# ---------------------------------------------------------------------------------------- recordatorios
@router.get("")
async def list_reminders(status_: Optional[str] = Query(None, alias="status", max_length=20),
                         team: Optional[str] = Query(None, max_length=80), instrument: Optional[str] = Query(None, max_length=60),
                         q: Optional[str] = Query(None, max_length=100), ctx: AccessContext = _VIEW):
    return await svc.list_reminders(_now(), status=status_, team=team, instrument=instrument, q=q)


@router.get("/mine")
async def my_reminders(ctx: AccessContext = _ANY):
    """Los recordatorios donde el correo de la persona es destinatario, tenga o no una concesión."""
    return await svc.my_reminders(_email(ctx), _now())


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_reminder(payload: ReminderCreate, ctx: AccessContext = _EDIT):
    """Con `send_now` envía el primer correo al crear; si el correo falla, el recordatorio queda creado (`notice`)."""
    body = payload.model_dump()
    send_now = body.pop("send_now")
    return await _run(svc.create(body, created_by=ctx.user_id, now=_now(), send_now=send_now))


@router.patch("/{reminder_id}")
async def update_reminder(reminder_id: str, payload: ReminderUpdate, ctx: AccessContext = _EDIT):
    return await _run(svc.update(reminder_id, payload.model_dump(exclude_unset=True), by=_email(ctx), now=_now()))


@router.post("/{reminder_id}/cancel")
async def cancel_reminder(reminder_id: str, ctx: AccessContext = _EDIT):
    return await _run(svc.cancel(reminder_id, by=_email(ctx), now=_now()))


# ---------------------------------------------------------------------------------------------- entregas
@router.post("/{reminder_id}/mark")
async def mark_delivered(reminder_id: str, payload: MarkBody, ctx: AccessContext = _ANY):
    """Marca MdV como entregados. No exige rol: solo ser destinatario (R04). `delivered_by` (opcional) dice quién
    entregó el archivo; por defecto, quien marca (R43)."""
    return await _run(svc.mark(reminder_id, payload.delivery_ids, email=_email(ctx), now=_now(),
                               delivered_by=payload.delivered_by))


@router.post("/{reminder_id}/approve")
async def approve(reminder_id: str, payload: DeliveryIds, ctx: AccessContext = _EDIT):
    return await _run(svc.review(reminder_id, payload.delivery_ids, "approve", by=_email(ctx), now=_now()))


@router.post("/{reminder_id}/reopen")
async def reopen(reminder_id: str, payload: DeliveryIds, ctx: AccessContext = _EDIT):
    return await _run(svc.review(reminder_id, payload.delivery_ids, "reopen", by=_email(ctx), now=_now()))


@router.post("/{reminder_id}/reject")
async def reject(reminder_id: str, payload: RejectBody, ctx: AccessContext = _EDIT):
    """Rechaza con observación obligatoria y avisa a todos los destinatarios. Si el correo falla el rechazo queda
    guardado y `notice.failed` lo informa; se reintenta con `retry-rejection-notice`."""
    return await _run(svc.reject(reminder_id, payload.delivery_ids, observation=payload.observation,
                                 template_id=payload.template_id, by=_email(ctx), now=_now()))


@router.post("/{reminder_id}/retry-rejection-notice")
async def retry_rejection_notice(reminder_id: str, ctx: AccessContext = _EDIT):
    """Reintenta el correo de los rechazos que no salieron."""
    return await _run(svc.notify_rejections(reminder_id, _now()))


@router.post("/{reminder_id}/send-now")
async def send_now(reminder_id: str, ctx: AccessContext = _EDIT):
    """«Enviar ahora»: sale aunque ya haya salido un aviso hoy, pero cuenta como el correo del día (R14)."""
    return await _run(svc.send_notice(reminder_id, svc.NoticeType.MANUAL, _now()))


# --------------------------------------------------------------------------------------------- catálogo
@router.get("/catalog/summary")
async def catalog_summary(ctx: AccessContext = _VIEW):
    return await svc.catalog()


@router.get("/catalog/indicators")
async def catalog_indicators(teams: List[str] = Query(default_factory=list, max_length=20), ctx: AccessContext = _EDIT):
    """Indicadores que el formulario ofrece para los equipos elegidos (R16), con los MdV ocupados marcados."""
    return await svc.offerable(teams)


@router.patch("/indicators/{indicator_id}")
async def patch_indicator(indicator_id: str, payload: CatalogPatch, ctx: AccessContext = _ADMIN):
    return await _run(svc.patch_indicator(indicator_id, name=payload.name, active=payload.active))


@router.patch("/indicators/{indicator_id}/mdvs/{mdv_id}")
async def patch_mdv(indicator_id: str, mdv_id: str, payload: CatalogPatch, ctx: AccessContext = _ADMIN):
    return await _run(svc.patch_mdv(indicator_id, mdv_id, name=payload.name, active=payload.active))


# -------------------------------------------------------------------------------------- directorio y grupos
@router.get("/directory")
async def search_directory(q: str = Query(..., min_length=1, max_length=100), ctx: AccessContext = _EDIT):
    return await svc.search_directory(q)


@router.get("/groups")
async def list_groups(ctx: AccessContext = _EDIT):
    return await svc.list_groups()


@router.post("/groups", status_code=status.HTTP_201_CREATED)
async def create_group(payload: GroupBody, ctx: AccessContext = _EDIT):
    return await _run(svc.create_group(payload.name, payload.emails, created_by=ctx.user_id, now=_now()))


@router.delete("/groups/{group_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_group(group_id: str, ctx: AccessContext = _EDIT):
    await _run(svc.delete_group(group_id))


@router.delete("/groups/{group_id}/emails/{email}")
async def remove_group_email(group_id: str, email: str, ctx: AccessContext = _EDIT):
    return await _run(svc.remove_group_email(group_id, email))


# ------------------------------------------------------------------------------------------- plantillas
@router.get("/templates")
async def list_templates(kind: Optional[str] = Query(None, max_length=20), ctx: AccessContext = _EDIT):
    """El editor ve solo las activas (para elegir); el administrador, todas."""
    return await svc.list_templates(kind=kind, only_active=svc.role_of(ctx.user) != "admin")


@router.post("/templates", status_code=status.HTTP_201_CREATED)
async def create_template(payload: TemplateBody, ctx: AccessContext = _ADMIN):
    return await _run(svc.create_template(payload.model_dump(), by=ctx.user_id, now=_now()))


@router.put("/templates/{template_id}")
async def update_template(template_id: str, payload: TemplateBody, ctx: AccessContext = _ADMIN):
    return await _run(svc.update_template(template_id, payload.model_dump(), now=_now()))


# --------------------------------------------------------------------------------------------- feriados
@router.get("/holidays")
async def list_holidays(ctx: AccessContext = _VIEW):
    return await svc.list_holidays()


@router.post("/holidays", status_code=status.HTTP_201_CREATED)
async def add_holiday(payload: HolidayBody, ctx: AccessContext = _ADMIN):
    return await _run(svc.add_holiday(payload.date, payload.name))


@router.delete("/holidays/{day}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_holiday(day: str, ctx: AccessContext = _ADMIN):
    await _run(svc.remove_holiday(day))


@router.get("/{reminder_id}/notices")
async def list_notices(reminder_id: str, ctx: AccessContext = _ADMIN):
    rows = await svc.list_notices(reminder_id)
    if rows is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": "No encontrado"})
    return rows


# ------------------------------------------------------------------------------------------------ detalle
# Va al final: `/{reminder_id}` casaría con cualquier ruta de un solo segmento declarada después.
@router.get("/{reminder_id}")
async def get_reminder(reminder_id: str, ctx: AccessContext = _ANY):
    view = await svc.get_reminder(reminder_id, _now())
    if view is None or not can_view_reminder(svc.role_of(ctx.user), _email(ctx), view["to"], view["cc"]):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "not_found", "message": "No encontrado"})
    return view
