"""Persistencia atómica del módulo reminders (ADR-022). Aplica las reglas de `reminders_rules.py` sobre Mongo.

Este segmento (S2) solo contiene las operaciones donde la concurrencia importa; el resto del service (listados,
edición, directorio, plantillas, rutas de destinatario) llega con el controller (S3).

Garantías que descansan en la base de datos, no en una comprobación previa:
  - un MdV está en un solo recordatorio activo: índice único PARCIAL sobre `reminder_deliveries.mdv_id` con
    `holds: true` (R08). Quien pierde la carrera recibe `mdv_taken`.
  - una entrega cambia de estado solo si sigue en el estado de origen (filtro en el `update`), así dos marcas
    simultáneas no pasan las dos (R06).
  - un recordatorio recibe como máximo un correo por día: reserva condicional sobre `last_notice_on` (R13/R14).
No hay transacciones (Mongo en un solo nodo): la creación compensa a mano si falla a medias.
"""
from datetime import date, datetime
from typing import Dict, Iterable, List, Optional, Set

from bson import ObjectId
from pymongo.errors import BulkWriteError, DuplicateKeyError

from app.database.database_service import db_service
from app.reminders.reminders_entity import (
    C_DELIVERIES, C_REMINDERS, DeliveryStatus, NoticeType,
)
from app.reminders.reminders_rules import (
    HOLDING_STATUSES, CleanReminder, ReminderError, check_reminder_not_cancelled, check_transition,
    validate_observation,
)

S = DeliveryStatus


def _oid(value) -> Optional[ObjectId]:
    return value if isinstance(value, ObjectId) else (
        ObjectId(value) if isinstance(value, str) and ObjectId.is_valid(value) and len(value) == 24 else None)


def _is_duplicate(exc: Exception) -> bool:
    if isinstance(exc, DuplicateKeyError):
        return True
    return isinstance(exc, BulkWriteError) and any(
        e.get("code") == 11000 for e in (exc.details or {}).get("writeErrors", []))


async def held_mdvs(mdv_ids: Iterable[str]) -> Set[str]:
    """MdV de la lista que ya ocupa una entrega abierta o en revisión (alimenta el formulario, R17)."""
    ids = list(mdv_ids)
    if not ids:
        return set()
    cursor = db_service.db[C_DELIVERIES].find({"mdv_id": {"$in": ids}, "holds": True}, {"mdv_id": 1})
    return {d["mdv_id"] async for d in cursor}


async def create_reminder(clean: CleanReminder, *, created_by: str, now: datetime) -> dict:
    """Guarda el recordatorio y una entrega `pending` por MdV. Si otro recordatorio ocupa alguno de los MdV
    (índice único parcial) deshace lo insertado y lanza `mdv_taken`."""
    reminder_id = ObjectId()
    rid = str(reminder_id)
    deliveries = [{"_id": ObjectId(), "reminder_id": rid, "mdv_id": m.id, "status": S.PENDING.value, "holds": True,
                   "observation": "", "history": [], "created_at": now, "updated_at": now} for m in clean.mdvs]
    try:
        await db_service.db[C_DELIVERIES].insert_many(deliveries)
    except (DuplicateKeyError, BulkWriteError) as exc:
        await db_service.db[C_DELIVERIES].delete_many({"reminder_id": rid})       # compensa lo que sí entró
        if _is_duplicate(exc):
            raise ReminderError("mdv_taken")
        raise
    doc = {
        "_id": reminder_id, "teams": list(clean.teams), "indicator_id": clean.indicator_id,
        "indicator_name": clean.indicator_name, "mdvs": [{"id": m.id, "text": m.text} for m in clean.mdvs],
        "to": list(clean.recipients.to), "cc": list(clean.recipients.cc),
        "first_on": clean.first.isoformat(), "second_on": clean.second.isoformat(), "due_on": clean.due.isoformat(),
        "drive_url": clean.drive_url, "template_id": clean.template_id, "note": clean.note,
        "last_notice_on": None, "cancelled_at": None, "created_by": created_by, "created_at": now, "updated_at": now,
    }
    try:
        await db_service.db[C_REMINDERS].insert_one(doc)
    except Exception:
        await db_service.db[C_DELIVERIES].delete_many({"reminder_id": rid})
        raise
    return doc


async def transition_delivery(delivery_id: str, *, current: DeliveryStatus, target: DeliveryStatus, actor: str,
                              by: str, now: datetime, observation: Optional[str] = None) -> dict:
    """Cambia una entrega de `current` a `target` de forma atómica (R06). Lanza `invalid_transition` o
    `forbidden_transition` si el paso no existe, `observation_required` al rechazar sin texto, `not_found` si
    la entrega no existe, `reminder_cancelled` si su recordatorio lo está, `stale_state` si otro cambio llegó
    antes y `mdv_taken` si al reabrir otro recordatorio ya ocupa el MdV (R09)."""
    check_transition(current, target, actor)
    note = validate_observation(observation) if target == S.REJECTED else ""
    oid = _oid(delivery_id)
    delivery = None if oid is None else await db_service.db[C_DELIVERIES].find_one({"_id": oid})
    if delivery is None:
        raise ReminderError("not_found")
    reminder = await db_service.db[C_REMINDERS].find_one({"_id": ObjectId(delivery["reminder_id"])})
    check_reminder_not_cancelled(bool(reminder and reminder.get("cancelled_at")))
    update: Dict[str, dict] = {
        "$set": {"status": target.value, "updated_at": now,
                 "observation": note if target == S.REJECTED else ("" if target == S.UNDER_REVIEW else delivery.get("observation", ""))},
        "$push": {"history": {"from": current.value, "to": target.value, "by": by, "at": now, "note": note}},
    }
    if target in HOLDING_STATUSES or target == S.UNDER_REVIEW:
        update["$set"]["holds"] = True
    else:
        update["$unset"] = {"holds": ""}
    try:
        result = await db_service.db[C_DELIVERIES].update_one({"_id": oid, "status": current.value}, update)
    except DuplicateKeyError:
        raise ReminderError("mdv_taken")
    if result.matched_count == 0:
        raise ReminderError("stale_state")
    return await db_service.db[C_DELIVERIES].find_one({"_id": oid})


async def reserve_notice(reminder_id: str, today: date) -> Optional[dict]:
    """Reserva el correo de hoy. Devuelve el valor anterior de `last_notice_on` dentro de un dict
    (`{"previous": ...}`) si la reserva es nuestra, o `None` si otro proceso ya la tomó o el recordatorio está
    cancelado. Es lo que impide dos correos el mismo día aunque el job corra dos veces."""
    oid = _oid(reminder_id)
    if oid is None:
        return None
    before = await db_service.db[C_REMINDERS].find_one_and_update(
        {"_id": oid, "cancelled_at": None, "last_notice_on": {"$ne": today.isoformat()}},
        {"$set": {"last_notice_on": today.isoformat()}})
    return None if before is None else {"previous": before.get("last_notice_on")}


async def release_notice(reminder_id: str, today: date, previous: Optional[str]) -> None:
    """Devuelve la reserva si el envío falló, para que se reintente (solo si sigue siendo la de hoy)."""
    oid = _oid(reminder_id)
    if oid is not None:
        await db_service.db[C_REMINDERS].update_one(
            {"_id": oid, "last_notice_on": today.isoformat()}, {"$set": {"last_notice_on": previous}})


async def log_notice(reminder_id: str, *, on: date, kind: NoticeType, recipients: int, ok: bool, now: datetime,
                     error: str = "") -> None:
    """Bitácora de envíos (`reminder_notice_log`): solo agregado, nunca se edita."""
    from app.reminders.reminders_entity import C_NOTICE_LOG
    await db_service.db[C_NOTICE_LOG].insert_one({
        "reminder_id": reminder_id, "on": on.isoformat(), "type": kind.value, "recipients": recipients,
        "ok": ok, "error": error, "at": now})
