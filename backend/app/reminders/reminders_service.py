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
import logging
import re
from datetime import date, datetime
from typing import Dict, Iterable, List, Optional, Set, Tuple

from bson import ObjectId
from pymongo.errors import BulkWriteError, DuplicateKeyError

from app.config import settings
from app.mail.mail_service import MailError, mail_service
from app.database.database_service import db_service
from app.users.users_service import users_service
from app.reminders.reminders_entity import (
    C_DELIVERIES, C_DIRECTORY, C_GROUPS, C_HOLIDAYS, C_INDICATORS, C_INSTRUMENTS, C_NOTICE_LOG, C_REMINDERS, C_TEAMS,
    C_TEMPLATES, PLATFORM_ID, Action, DeliveryStatus, DirectoryKind, NoticeType, Role,
)
from app.reminders.reminders_rules import (
    HOLDING_STATUSES, RECIPIENT, REVIEWER, CleanReminder, IndicatorView, MdvView, ReminderDraft,
    ReminderError, TemplateRef, business_days_left, resolve_deliverer, can, can_mark, check_dates, check_drive_url, check_note,
    check_reminder_not_cancelled, check_template_choice, check_transition, derive_status, normalize_recipients,
    final_window, is_business_day, notice_for, plan_mdv_changes, today_in_santiago, validate_new_reminder, validate_observation,
)
from app.reminders.reminders_templates import (
    Block, RenderContext, RenderItem, TemplateData, render, render_review_notice, validate_template)

S = DeliveryStatus


logger = logging.getLogger(__name__)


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
    """Guarda el recordatorio y una entrega `pending` por MdV. El recordatorio va **primero**: si el proceso muere
    entre los dos pasos queda un recordatorio sin entregas (no bloquea ningún MdV y se puede cancelar), nunca
    entregas que bloquean sin dueño. Si otro recordatorio ocupa alguno de los MdV (índice único parcial) deshace lo
    insertado y lanza `mdv_taken`."""
    reminder_id = ObjectId()
    rid = str(reminder_id)
    deliveries = [{"_id": ObjectId(), "reminder_id": rid, "mdv_id": m.id, "status": S.PENDING.value, "holds": True,
                   "observation": "", "history": [], "created_at": now, "updated_at": now} for m in clean.mdvs]
    doc = {
        "_id": reminder_id, "teams": list(clean.teams), "instrument": clean.instrument, "indicator_id": clean.indicator_id,
        "indicator_name": clean.indicator_name, "mdvs": [{"id": m.id, "text": m.text} for m in clean.mdvs],
        "to": list(clean.recipients.to), "cc": list(clean.recipients.cc),
        "first_on": clean.first.isoformat(), "second_on": clean.second.isoformat(), "due_on": clean.due.isoformat(),
        "drive_url": clean.drive_url, "template_id": clean.template_id, "note": clean.note,
        "last_notice_on": None, "first_sent": False, "cancelled_at": None, "created_by": created_by, "created_at": now, "updated_at": now,
    }
    await db_service.db[C_REMINDERS].insert_one(doc)
    try:
        await db_service.db[C_DELIVERIES].insert_many(deliveries)
    except Exception as exc:
        await db_service.db[C_DELIVERIES].delete_many({"reminder_id": rid})       # compensa lo que sí entró
        await db_service.db[C_REMINDERS].delete_one({"_id": reminder_id})
        if isinstance(exc, (DuplicateKeyError, BulkWriteError)) and _is_duplicate(exc):
            raise ReminderError("mdv_taken")
        raise
    return doc


async def transition_delivery(delivery_id: str, *, current: DeliveryStatus, target: DeliveryStatus, actor: str,
                              by: str, now: datetime, observation: Optional[str] = None,
                              delivered_by: Optional[str] = None) -> dict:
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
    if delivered_by:                                  # R43: quién entregó el archivo y cuándo (la última entrega)
        update["$set"]["delivered_by"], update["$set"]["delivered_at"] = delivered_by, now
        update["$push"]["history"]["delivered_by"] = delivered_by
    if target in HOLDING_STATUSES:
        update["$set"]["holds"] = True
    else:
        update["$unset"] = {"holds": ""}
    if target == S.REJECTED:
        update["$set"]["notified"] = False          # el correo de rechazo de esta vez aún no salió (S4)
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
    await db_service.db[C_NOTICE_LOG].insert_one({
        "reminder_id": reminder_id, "on": on.isoformat(), "type": kind.value, "recipients": recipients,
        "ok": ok, "error": error, "at": now})
    (logger.info if ok else logger.warning)("reminder notice reminder=%s type=%s on=%s ok=%s recipients=%s error=%s",
                                            reminder_id, kind.value, on.isoformat(), ok, recipients, error or "-")


# ======================================================================================= lecturas y formato

def _plain(value):
    """Convierte `ObjectId` a texto y `_id` a `id`, recursivamente, para responder JSON."""
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, dict):
        return {("id" if k == "_id" else k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _stamp(now: datetime) -> datetime:
    """Las marcas de tiempo se guardan sin zona (UTC), como en el resto de la plataforma; el calendario usa la hora con zona."""
    return now.replace(tzinfo=None) if now.tzinfo else now


def _email(value: str) -> str:
    return (value or "").strip().casefold()


async def holidays_set() -> Set[date]:
    return {date.fromisoformat(d["_id"]) async for d in db_service.db[C_HOLIDAYS].find({}, {"_id": 1})}


async def _teams_by_slug() -> Dict[str, str]:
    return {t["slug"]: t["name"] async for t in db_service.db[C_TEAMS].find({}, {"slug": 1, "name": 1})}


async def _indicator_view(indicator_id: str) -> Optional[IndicatorView]:
    oid = _oid(indicator_id)
    doc = None if oid is None else await db_service.db[C_INDICATORS].find_one({"_id": oid})
    if doc is None:
        return None
    inst = await db_service.db[C_INSTRUMENTS].find_one({"_id": _oid(doc.get("instrument_id"))}) if _oid(doc.get("instrument_id")) else None
    return IndicatorView(str(doc["_id"]), doc["name"], tuple(doc.get("team_slugs", [])),
                         tuple(MdvView(m["id"], m["text"], m.get("active", True)) for m in doc.get("mdvs", [])),
                         doc.get("active", True), (inst or {}).get("abbr", ""))


async def _template_ref(template_id: str) -> Optional[TemplateRef]:
    oid = _oid(template_id)
    doc = None if oid is None else await db_service.db[C_TEMPLATES].find_one({"_id": oid})
    return None if doc is None else TemplateRef(str(doc["_id"]), doc["kind"], bool(doc.get("active")))


async def _group_emails() -> Set[str]:
    return {d["email"] async for d in db_service.db[C_DIRECTORY].find({"kind": DirectoryKind.GROUP.value}, {"email": 1})}


async def _remember_emails(emails: Iterable[str], now: datetime) -> None:
    """Un correo escrito a mano, de un dominio permitido y que no está en el directorio, se agrega como persona
    para sugerirlo después (ADR-022, punto 6). Los de otro dominio no entran."""
    domains = {d.casefold() for d in settings.ALLOWED_EMAIL_DOMAINS}
    for e in emails:
        if e.rpartition("@")[2] not in domains:
            continue
        if await db_service.db[C_DIRECTORY].find_one({"email": e}) is None:
            try:
                await db_service.db[C_DIRECTORY].insert_one({"email": e, "name": e.partition("@")[0], "kind": "persona",
                                                             "created_at": now})
            except DuplicateKeyError:
                pass


def _sent_summary(doc: dict, log: List[dict]) -> dict:
    """Qué avisos del calendario ya salieron (solo envíos correctos de la bitácora): la fecha del primero y del
    segundo, y cuántos finales y vencidos. Un «enviar ahora» anterior a la primera fecha cuenta como el primero (R44).
    Los correos de rechazo y a revisores no son avisos del calendario."""
    ok = [r for r in log if r.get("ok") and not str(r.get("error", "")).startswith("rejection")]
    first = next((r["on"] for r in sorted(ok, key=lambda r: r["on"]) if r["type"] == "first"), None)
    if first is None and doc.get("first_sent"):
        first = next((r["on"] for r in sorted(ok, key=lambda r: r["on"]) if r["type"] == "manual" and r["on"] < doc["first_on"]), None)
    second = next((r["on"] for r in sorted(ok, key=lambda r: r["on"]) if r["type"] in ("second",)), None)
    count = lambda t: sum(1 for r in ok if r["type"] == t)
    return {"first": first, "second": second, "final": count("final"), "overdue": count("overdue")}


def _view(doc: dict, deliveries: List[dict], teams: Dict[str, str], holidays: Set[date], today: date,
          log: Optional[List[dict]] = None) -> dict:
    """Recordatorio como lo ve la API: con las entregas, el plazo en días hábiles y el estado derivado."""
    by_mdv = {d["mdv_id"]: d for d in deliveries}
    items = []
    for m in doc.get("mdvs", []):
        d = by_mdv.get(m["id"])
        items.append({"delivery_id": str(d["_id"]) if d else None, "mdv_id": m["id"], "text": m["text"],
                      "status": d["status"] if d else "cancelled", "observation": (d or {}).get("observation", ""),
                      "delivered_by": (d or {}).get("delivered_by"), "delivered_at": (d or {}).get("delivered_at")})
    statuses = [DeliveryStatus(i["status"]) for i in items]
    due = date.fromisoformat(doc["due_on"])
    left = business_days_left(today, due, holidays)
    cancelled = bool(doc.get("cancelled_at"))
    counts: Dict[str, int] = {}
    for st in statuses:
        counts[st.value] = counts.get(st.value, 0) + 1
    return {"id": str(doc["_id"]), "instrument": doc.get("instrument", ""), "indicator_id": doc["indicator_id"],
            "indicator_name": doc["indicator_name"], "teams": [{"slug": t, "name": teams.get(t, t)} for t in doc["teams"]],
            "items": items, "counts": counts, "to": doc["to"], "cc": doc["cc"], "first_on": doc["first_on"],
            "second_on": doc["second_on"], "due_on": doc["due_on"], "days_left": left,
            "status": derive_status(statuses, cancelled=cancelled, days_left=left).value, "drive_url": doc["drive_url"],
            "template_id": doc["template_id"], "note": doc["note"], "last_notice_on": doc.get("last_notice_on"),
            "notice_today": doc.get("last_notice_on") == today.isoformat(),
            "final_from": final_window(due, holidays)[0].isoformat(), "sent": _sent_summary(doc, log or []),
            "cancelled": cancelled, "created_by": doc["created_by"], "created_at": doc["created_at"]}


async def _views(docs: List[dict], now: datetime) -> List[dict]:
    if not docs:
        return []
    today, hol, teams = today_in_santiago(now), await holidays_set(), await _teams_by_slug()
    ids = [str(d["_id"]) for d in docs]
    grouped: Dict[str, List[dict]] = {}
    async for d in db_service.db[C_DELIVERIES].find({"reminder_id": {"$in": ids}}):
        grouped.setdefault(d["reminder_id"], []).append(d)
    logs: Dict[str, List[dict]] = {}
    async for r in db_service.db[C_NOTICE_LOG].find({"reminder_id": {"$in": ids}, "ok": True}):
        logs.setdefault(r["reminder_id"], []).append(r)
    return [_view(d, grouped.get(str(d["_id"]), []), teams, hol, today, logs.get(str(d["_id"]))) for d in docs]


async def list_reminders(now: datetime, *, status: Optional[str] = None, team: Optional[str] = None,
                         instrument: Optional[str] = None, q: Optional[str] = None) -> List[dict]:
    """Panel: todos los recordatorios, del vencimiento más próximo al más lejano. `q` busca en el indicador."""
    filt: dict = {}
    if team:
        filt["teams"] = team
    if instrument:
        filt["instrument"] = instrument
    if q and q.strip():
        filt["indicator_name"] = {"$regex": re.escape(q.strip()), "$options": "i"}        # D5: el texto se escapa
    docs = [d async for d in db_service.db[C_REMINDERS].find(filt).sort("due_on", 1)]
    views = await _views(docs, now)
    return [v for v in views if not status or v["status"] == status]


async def my_reminders(email: str, now: datetime) -> List[dict]:
    """Lo que ve un destinatario: los recordatorios activos donde su correo está en `to` o `cc`."""
    e = _email(email)
    docs = [d async for d in db_service.db[C_REMINDERS].find(
        {"$or": [{"to": e}, {"cc": e}], "cancelled_at": None}).sort("due_on", 1)]
    return await _views(docs, now)


async def get_reminder(reminder_id: str, now: datetime) -> Optional[dict]:
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    return None if doc is None else (await _views([doc], now))[0]


async def list_notices(reminder_id: str, limit: int = 100) -> Optional[list]:
    """Envíos del recordatorio, el más reciente primero (R46). `None` si no existe."""
    oid = _oid(reminder_id)
    if oid is None or await db_service.db[C_REMINDERS].find_one({"_id": oid}, {"_id": 1}) is None:
        return None
    rows = [r async for r in db_service.db[C_NOTICE_LOG].find({"reminder_id": reminder_id}).sort("at", -1).limit(limit)]
    return [{"on": r["on"], "type": r["type"], "recipients": r.get("recipients", 0), "ok": bool(r.get("ok")),
             "error": r.get("error", ""), "at": r["at"].isoformat() if hasattr(r["at"], "isoformat") else r["at"]} for r in rows]


# ======================================================================================= recordatorios

async def create(body: dict, *, created_by: str, now: datetime, send_now: bool = False) -> dict:
    """Crea un recordatorio validando todo el formulario (R16-R22, R24). Devuelve el recordatorio y las
    advertencias (otro dominio, alias de grupo)."""
    today, hol = today_in_santiago(now), await holidays_set()
    draft = ReminderDraft(
        teams=tuple(body["teams"]), indicator_id=body["indicator_id"], mdv_ids=tuple(body["mdv_ids"]),
        to=tuple(body["to"]), cc=tuple(body.get("cc", [])), first=date.fromisoformat(body["first_on"]),
        second=date.fromisoformat(body["second_on"]), due=date.fromisoformat(body["due_on"]),
        drive_url=body["drive_url"], template_id=body["template_id"], note=body.get("note", ""))
    clean = validate_new_reminder(
        draft, today=today, holidays=hol, indicator=await _indicator_view(body["indicator_id"]),
        held_mdvs=await held_mdvs(body["mdv_ids"]), template=await _template_ref(body["template_id"]),
        allowed_domains=settings.ALLOWED_EMAIL_DOMAINS, group_emails=await _group_emails())
    doc = await create_reminder(clean, created_by=created_by, now=_stamp(now))
    await _remember_emails(clean.recipients.to + clean.recipients.cc, _stamp(now))
    out = {"reminder": await get_reminder(str(doc["_id"]), now),
           "warnings": [{"code": c, "email": e} for c, e in clean.warnings]}
    if send_now:                                       # «crear y enviar ahora»: si el correo falla, el recordatorio queda creado
        out["notice"] = await _try_send(str(doc["_id"]), NoticeType.MANUAL, now)
    return out


async def _live_statuses(rid: str) -> Dict[str, DeliveryStatus]:
    return {d["mdv_id"]: DeliveryStatus(d["status"]) async for d in db_service.db[C_DELIVERIES].find({"reminder_id": rid})}


async def update(reminder_id: str, body: dict, *, by: str, now: datetime) -> dict:
    """Edita un recordatorio (R23): destinatarios, fechas, plantilla, comentario, carpeta, y agregar o quitar MdV."""
    stamp = _stamp(now)
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    check_reminder_not_cancelled(bool(doc.get("cancelled_at")))
    today, hol = today_in_santiago(now), await holidays_set()
    fields: dict = {}
    warnings: List[Tuple[str, str]] = []

    if "to" in body or "cc" in body:
        rec = normalize_recipients(body["to"] if body.get("to") is not None else doc["to"],
                                   body["cc"] if body.get("cc") is not None else doc["cc"],
                                   allowed_domains=settings.ALLOWED_EMAIL_DOMAINS, group_emails=await _group_emails())
        fields["to"], fields["cc"], warnings = list(rec.to), list(rec.cc), list(rec.warnings)
    dates = {k: body.get(k) or doc[k] for k in ("first_on", "second_on", "due_on")}
    if any(body.get(k) for k in dates):
        check_dates(date.fromisoformat(dates["first_on"]), date.fromisoformat(dates["second_on"]),
                    date.fromisoformat(dates["due_on"]), today=today, holidays=hol,
                    first_unchanged=dates["first_on"] == doc["first_on"], second_unchanged=dates["second_on"] == doc["second_on"])
        fields.update(dates)
    if body.get("drive_url") is not None:
        fields["drive_url"] = check_drive_url(body["drive_url"])
    if body.get("note") is not None:
        fields["note"] = check_note(body["note"])
    if body.get("template_id") is not None and body["template_id"] != doc["template_id"]:
        check_template_choice(await _template_ref(body["template_id"]), "aviso")
        fields["template_id"] = body["template_id"]

    added: List[str] = []
    if body.get("mdv_ids") is not None:
        ind = await _indicator_view(doc["indicator_id"])
        if ind is None:
            raise ReminderError("indicator_not_found")
        current = await _live_statuses(str(oid))
        wanted = body["mdv_ids"]
        new_ids = [m for m in wanted if current.get(m) in (None, DeliveryStatus.CANCELLED)]
        plan = plan_mdv_changes(current, wanted, ind, await held_mdvs(new_ids))
        texts = {m.id: m.text for m in ind.mdvs}
        try:
            for mdv_id in plan.add:
                await _attach_mdv(str(oid), mdv_id, by, stamp, doc, texts)
                added.append(mdv_id)
        except ReminderError:
            for mdv_id in added:                                                  # deshace lo agregado en esta llamada
                await db_service.db[C_DELIVERIES].update_one(
                    {"reminder_id": str(oid), "mdv_id": mdv_id, "status": "pending"},
                    {"$set": {"status": "cancelled", "updated_at": stamp}, "$unset": {"holds": ""}})
            raise
        for mdv_id in plan.cancel:
            res = await db_service.db[C_DELIVERIES].update_one(
                {"reminder_id": str(oid), "mdv_id": mdv_id, "status": "pending"},
                {"$set": {"status": "cancelled", "updated_at": stamp}, "$unset": {"holds": ""},
                 "$push": {"history": {"from": "pending", "to": "cancelled", "by": by, "at": stamp, "note": ""}}})
            if res.matched_count == 0:
                raise ReminderError("mdv_not_removable", mdv_id)                  # alguien la marcó mientras tanto
    if fields or added or body.get("mdv_ids") is not None:
        fields["updated_at"] = stamp
        res = await db_service.db[C_REMINDERS].update_one({"_id": oid, "cancelled_at": None}, {"$set": fields})
        if res.matched_count == 0:
            raise ReminderError("reminder_cancelled")                              # lo cancelaron mientras se editaba
    if "to" in fields:
        await _remember_emails(fields["to"] + fields["cc"], stamp)
    return {"reminder": await get_reminder(str(oid), now), "warnings": [{"code": c, "email": e} for c, e in warnings]}


async def _attach_mdv(rid: str, mdv_id: str, by: str, now: datetime, doc: dict, texts: Dict[str, str]) -> None:
    """Agrega un MdV a un recordatorio existente: reactiva su entrega cancelada o crea una nueva."""
    col = db_service.db[C_DELIVERIES]
    try:
        existing = await col.find_one({"reminder_id": rid, "mdv_id": mdv_id})
        if existing is not None:
            await col.update_one({"_id": existing["_id"], "status": "cancelled"},
                                 {"$set": {"status": "pending", "holds": True, "observation": "", "updated_at": now},
                                  "$push": {"history": {"from": "cancelled", "to": "pending", "by": by, "at": now, "note": ""}}})
        else:
            await col.insert_one({"_id": ObjectId(), "reminder_id": rid, "mdv_id": mdv_id, "status": "pending",
                                  "holds": True, "observation": "", "history": [], "created_at": now, "updated_at": now})
    except DuplicateKeyError:
        raise ReminderError("mdv_taken", mdv_id)
    # Se cancela con el mismo filtro que `cancel`: si lo cancelaron mientras editábamos, la entrega recién agregada
    # se deshace aquí y no queda bloqueando el MdV de un recordatorio cancelado.
    change = {"$set": {"updated_at": now}}
    if not any(m["id"] == mdv_id for m in doc.get("mdvs", [])):
        change["$push"] = {"mdvs": {"id": mdv_id, "text": texts[mdv_id]}}
    res = await db_service.db[C_REMINDERS].update_one({"_id": doc["_id"], "cancelled_at": None}, change)
    if res.matched_count == 0:
        await col.update_one({"reminder_id": rid, "mdv_id": mdv_id, "status": "pending"},
                             {"$set": {"status": "cancelled", "updated_at": now}, "$unset": {"holds": ""}})
        raise ReminderError("reminder_cancelled")


async def cancel(reminder_id: str, *, by: str, now: datetime) -> dict:
    """Cancela el recordatorio: libera los MdV de sus entregas abiertas o en revisión. Las aprobadas quedan."""
    stamp = _stamp(now)
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    check_reminder_not_cancelled(bool(doc.get("cancelled_at")))
    await db_service.db[C_REMINDERS].update_one({"_id": oid, "cancelled_at": None}, {"$set": {"cancelled_at": stamp, "updated_at": stamp}})
    for st in HOLDING_STATUSES:
        await db_service.db[C_DELIVERIES].update_many(
            {"reminder_id": str(oid), "status": st.value},
            {"$set": {"status": "cancelled", "updated_at": stamp}, "$unset": {"holds": ""},
             "$push": {"history": {"from": st.value, "to": "cancelled", "by": by, "at": stamp, "note": "recordatorio cancelado"}}})
    return await get_reminder(str(oid), now)


# ======================================================================================= entregas

async def _batch(reminder_id: str, delivery_ids: List[str], fn) -> dict:
    done, failed = [], []
    for did in dict.fromkeys(delivery_ids):
        try:
            await fn(did)
            done.append(did)
        except ReminderError as exc:
            failed.append({"delivery_id": did, "code": exc.code})
    return {"done": done, "failed": failed}


async def _delivery_of(reminder_id: str, delivery_id: str) -> dict:
    oid = _oid(delivery_id)
    d = None if oid is None else await db_service.db[C_DELIVERIES].find_one({"_id": oid})
    if d is None or d["reminder_id"] != reminder_id:
        raise ReminderError("not_found")
    return d


async def mark(reminder_id: str, delivery_ids: List[str], *, email: str, now: datetime,
               delivered_by: Optional[str] = None) -> dict:
    """Un destinatario marca MdV como entregados (R04, R06). Un MdV que ya no se puede marcar no frena a los demás."""
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None or not can_mark(email, doc["to"], doc["cc"]):
        raise ReminderError("not_recipient")
    check_reminder_not_cancelled(bool(doc.get("cancelled_at")))
    deliverer = resolve_deliverer(email, delivered_by, doc["to"], doc["cc"])             # antes de cambiar nada

    async def one(did: str):
        d = await _delivery_of(reminder_id, did)
        await transition_delivery(did, current=DeliveryStatus(d["status"]), target=DeliveryStatus.UNDER_REVIEW,
                                  actor=RECIPIENT, by=_email(email), now=_stamp(now), delivered_by=deliverer)
    result = await _batch(reminder_id, delivery_ids, one)
    if not result["done"] and result["failed"]:
        raise ReminderError(result["failed"][0]["code"])
    # R45: avisar a quienes revisan. Es de mejor esfuerzo: si el correo falla, la entrega ya quedó marcada.
    return {**result, "review_notice": await notify_reviewers(doc, result["done"], deliverer, now)}


async def reviewer_emails() -> List[str]:
    """Correos de quienes pueden aprobar o rechazar: cuentas activas con rol `editor` o `admin` en la plataforma
    `recordatorios` (se conceden en Usuarios › Accesos; no hay otra lista que mantener)."""
    return await users_service.emails_with_role(PLATFORM_ID, [Role.ADMIN.value, Role.EDITOR.value])


async def notify_reviewers(doc: dict, delivery_ids: List[str], deliverer: str, now: datetime) -> dict:
    """R45. Un solo correo por acción de marcar, a todos los revisores, con lo entregado y quién lo entregó."""
    rid = str(doc["_id"])
    today = today_in_santiago(now)
    try:
        ids = [o for o in (_oid(i) for i in delivery_ids) if o is not None]
        mdv_of = {str(d["_id"]): d["mdv_id"] async for d in db_service.db[C_DELIVERIES].find({"_id": {"$in": ids}})}
        texts = {m["id"]: m["text"] for m in doc.get("mdvs", [])}
        items = [texts[m] for m in mdv_of.values() if m in texts]
        to = await reviewer_emails()
        if not items or not to:
            return {"sent": False, "recipients": len(to)}
        subject, html, text = render_review_notice(
            instrument=doc.get("instrument", ""), indicator=doc["indicator_name"], deliverer=deliverer, items=items,
            url=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/recordatorios")
        await mail_service.send(to=to, subject=subject, html=html, text=text)
    except (MailError, ReminderError) as exc:
        await log_notice(rid, on=today, kind=NoticeType.REVIEW, recipients=0, ok=False, now=_stamp(now), error=exc.code)
        return {"sent": False, "recipients": 0, "code": exc.code}
    await log_notice(rid, on=today, kind=NoticeType.REVIEW, recipients=len(to), ok=True, now=_stamp(now))
    return {"sent": True, "recipients": len(to)}


async def reject(reminder_id: str, delivery_ids: List[str], *, observation: str, template_id: Optional[str], by: str,
                 now: datetime) -> dict:
    """Rechaza y avisa a todos los destinatarios. El rechazo queda guardado aunque el correo falle: el aviso se
    reintenta con `notify_rejections` (decisión del 2026-11-20)."""
    if template_id:
        check_template_choice(await _template_ref(template_id), "rechazo")          # antes de cambiar nada
    result = await review(reminder_id, delivery_ids, "reject", by=by, now=now, observation=observation)
    if template_id and result["done"]:                    # el reintento usa la misma plantilla que se eligió al rechazar
        ids = [o for o in (_oid(d) for d in result["done"]) if o is not None]
        await db_service.db[C_DELIVERIES].update_many({"_id": {"$in": ids}}, {"$set": {"rejection_template_id": template_id}})
    return {**result, "notice": await notify_rejections(reminder_id, now, template_id)}


_REVIEW = {"approve": DeliveryStatus.APPROVED, "reject": DeliveryStatus.REJECTED, "reopen": DeliveryStatus.UNDER_REVIEW}


async def review(reminder_id: str, delivery_ids: List[str], action: str, *, by: str, now: datetime,
                 observation: Optional[str] = None) -> dict:
    """Aprobar, rechazar o reabrir (R06, R07, R09). Rechazar valida la observación antes de cambiar nada."""
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    check_reminder_not_cancelled(bool(doc.get("cancelled_at")))
    target = _REVIEW[action]
    note = validate_observation(observation) if action == "reject" else None

    async def one(did: str):
        d = await _delivery_of(reminder_id, did)
        await transition_delivery(did, current=DeliveryStatus(d["status"]), target=target, actor=REVIEWER, by=_email(by),
                                  now=_stamp(now), observation=note)
    result = await _batch(reminder_id, delivery_ids, one)
    if not result["done"] and result["failed"]:
        raise ReminderError(result["failed"][0]["code"])
    return result


# ======================================================================================= catálogo

async def catalog() -> dict:
    """Equipos e instrumentos activos, para los filtros y el primer paso del formulario."""
    db = db_service.db
    teams = [t async for t in db[C_TEAMS].find({"active": True}).sort("name", 1)]
    counts: Dict[str, int] = {}
    async for i in db[C_INDICATORS].find({"active": True}, {"team_slugs": 1, "mdvs": 1}):
        if any(m.get("active", True) for m in i.get("mdvs", [])):
            for slug in i.get("team_slugs", []):
                counts[slug] = counts.get(slug, 0) + 1
    instruments = [i async for i in db[C_INSTRUMENTS].find({"active": True}).sort("abbr", 1)]
    return {"teams": [{"slug": t["slug"], "name": t["name"], "indicators": counts.get(t["slug"], 0)} for t in teams],
            "instruments": [{"id": str(i["_id"]), "abbr": i["abbr"], "name": i["name"]} for i in instruments]}


async def offerable(team_slugs: List[str]) -> List[dict]:
    """Indicadores que el formulario ofrece para esos equipos (R16), con los MdV ya cubiertos marcados (R17)."""
    if not team_slugs:
        return []
    db = db_service.db
    docs = [d async for d in db[C_INDICATORS].find({"active": True, "team_slugs": {"$in": team_slugs}}).sort("name", 1)]
    docs = [d for d in docs if any(m.get("active", True) for m in d.get("mdvs", []))]
    held = await held_mdvs([m["id"] for d in docs for m in d.get("mdvs", [])])
    insts = {str(i["_id"]): i["abbr"] async for i in db[C_INSTRUMENTS].find({}, {"abbr": 1})}
    return [{"id": str(d["_id"]), "name": d["name"], "instrument": insts.get(d.get("instrument_id"), ""),
             "team_slugs": d.get("team_slugs", []),
             "mdvs": [{"id": m["id"], "text": m["text"], "held": m["id"] in held} for m in d.get("mdvs", []) if m.get("active", True)]}
            for d in docs]


async def patch_indicator(indicator_id: str, *, name: Optional[str], active: Optional[bool]) -> dict:
    oid = _oid(indicator_id)
    fields = {k: v for k, v in (("name", name.strip() if name else None), ("active", active)) if v is not None}
    if not fields:
        raise ReminderError("nothing_to_update")
    doc = None if oid is None else await db_service.db[C_INDICATORS].find_one_and_update({"_id": oid}, {"$set": fields})
    if doc is None:
        raise ReminderError("not_found")
    return _plain(await db_service.db[C_INDICATORS].find_one({"_id": oid}))


async def patch_mdv(indicator_id: str, mdv_id: str, *, name: Optional[str], active: Optional[bool]) -> dict:
    oid = _oid(indicator_id)
    if name is None and active is None:
        raise ReminderError("nothing_to_update")
    doc = None if oid is None else await db_service.db[C_INDICATORS].find_one({"_id": oid, "mdvs.id": mdv_id})
    if doc is None:
        raise ReminderError("not_found")
    # Se reemplaza la lista de MdV completa (leer-modificar-escribir): es una operación rara del administrador y
    # así no depende del operador posicional, que la base simulada de los tests no modela.
    mdvs = [dict(m) for m in doc["mdvs"]]
    for m in mdvs:
        if m["id"] == mdv_id:
            if name is not None:
                m["text"] = name.strip()
            if active is not None:
                m["active"] = active
    await db_service.db[C_INDICATORS].update_one({"_id": oid, "mdvs.id": mdv_id}, {"$set": {"mdvs": mdvs}})
    return _plain(await db_service.db[C_INDICATORS].find_one({"_id": oid}))


# ======================================================================================= directorio y grupos

async def search_directory(q: str, limit: int = 8) -> List[dict]:
    """Autocompletado: solo personas (los alias de grupo no se sugieren). `q` se escapa (D5)."""
    text = (q or "").strip()
    if not text:
        return []
    rx = {"$regex": re.escape(text), "$options": "i"}
    cursor = db_service.db[C_DIRECTORY].find({"kind": DirectoryKind.PERSON.value, "$or": [{"name": rx}, {"email": rx}]}).sort("name", 1).limit(limit)
    return [{"email": d["email"], "name": d["name"]} async for d in cursor]


async def list_groups() -> List[dict]:
    return [_plain(g) async for g in db_service.db[C_GROUPS].find({}).sort("name", 1)]


async def create_group(name: str, emails: List[str], *, created_by: str, now: datetime) -> dict:
    rec = normalize_recipients(emails, [], allowed_domains=settings.ALLOWED_EMAIL_DOMAINS, group_emails=set())
    doc = {"_id": ObjectId(), "name": name.strip(), "name_key": name.strip().casefold(), "emails": list(rec.to),
           "created_by": created_by, "created_at": _stamp(now)}
    try:
        await db_service.db[C_GROUPS].insert_one(doc)
    except DuplicateKeyError:
        raise ReminderError("name_taken")
    return _plain(doc)


async def delete_group(group_id: str) -> None:
    oid = _oid(group_id)
    res = None if oid is None else await db_service.db[C_GROUPS].delete_one({"_id": oid})
    if res is None or res.deleted_count == 0:
        raise ReminderError("not_found")


async def remove_group_email(group_id: str, email: str) -> dict:
    """Quitar un correo de un grupo es una acción aparte; no toca los recordatorios ya creados (ADR-022, punto 6)."""
    oid = _oid(group_id)
    doc = None if oid is None else await db_service.db[C_GROUPS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    e = _email(email)
    if e not in doc["emails"]:
        raise ReminderError("not_found")
    if len(doc["emails"]) == 1:
        raise ReminderError("group_not_empty")
    await db_service.db[C_GROUPS].update_one({"_id": oid}, {"$pull": {"emails": e}})
    return _plain(await db_service.db[C_GROUPS].find_one({"_id": oid}))


# ======================================================================================= plantillas

def _template_data(body: dict) -> TemplateData:
    return TemplateData(kind=body["kind"], name=body["name"], subject=body["subject"],
                        blocks=tuple(Block(b["type"], b.get("value", "")) for b in body["blocks"]),
                        active=body.get("active", True), default=body.get("default", False))


async def list_templates(*, kind: Optional[str] = None, only_active: bool = False) -> List[dict]:
    filt: dict = {}
    if kind:
        filt["kind"] = kind
    if only_active:
        filt["active"] = True
    return [_plain(t) async for t in db_service.db[C_TEMPLATES].find(filt).sort([("kind", 1), ("name", 1)])]


async def _set_default(kind: str, keep_id: Optional[ObjectId]) -> None:
    """Deja una sola predeterminada por tipo: primero se quita a las otras (el índice no admite dos)."""
    await db_service.db[C_TEMPLATES].update_many({"kind": kind, "default": True, "_id": {"$ne": keep_id}}, {"$set": {"default": False}})


async def create_template(body: dict, *, by: str, now: datetime) -> dict:
    t = _template_data(body)
    warnings = validate_template(t)
    if t.default and not t.active:
        raise ReminderError("default_inactive", t.kind)
    oid = ObjectId()
    doc = {"_id": oid, "kind": t.kind, "name": t.name.strip(), "name_key": t.name.strip().casefold(), "subject": t.subject.strip(),
           "blocks": [{"type": b.type, "value": b.value} for b in t.blocks], "active": t.active, "default": False,
           "created_by": by, "created_at": _stamp(now), "updated_at": _stamp(now)}
    try:
        await db_service.db[C_TEMPLATES].insert_one(doc)
    except DuplicateKeyError:
        raise ReminderError("name_taken")
    if t.default:
        await _set_default(t.kind, oid)
        await db_service.db[C_TEMPLATES].update_one({"_id": oid}, {"$set": {"default": True}})
    return {"template": _plain(await db_service.db[C_TEMPLATES].find_one({"_id": oid})), "warnings": list(warnings)}


async def update_template(template_id: str, body: dict, *, now: datetime) -> dict:
    oid = _oid(template_id)
    cur = None if oid is None else await db_service.db[C_TEMPLATES].find_one({"_id": oid})
    if cur is None:
        raise ReminderError("not_found")
    t = _template_data(body)
    if t.kind != cur["kind"]:
        raise ReminderError("template_kind_locked")
    warnings = validate_template(t)
    if cur.get("default") and not t.default:
        raise ReminderError("default_required", t.kind)                       # para quitarla se elige otra predeterminada
    if (t.default or cur.get("default")) and not t.active:
        raise ReminderError("default_inactive", t.kind)
    fields = {"name": t.name.strip(), "name_key": t.name.strip().casefold(), "subject": t.subject.strip(),
              "blocks": [{"type": b.type, "value": b.value} for b in t.blocks], "active": t.active, "updated_at": _stamp(now)}
    if t.default and not cur.get("default"):
        await _set_default(t.kind, oid)
        fields["default"] = True
    try:
        await db_service.db[C_TEMPLATES].update_one({"_id": oid}, {"$set": fields})
    except DuplicateKeyError:
        raise ReminderError("name_taken")
    return {"template": _plain(await db_service.db[C_TEMPLATES].find_one({"_id": oid})), "warnings": list(warnings)}


# ======================================================================================= feriados

async def list_holidays() -> List[dict]:
    return [{"date": d["_id"], "name": d.get("name", "")} async for d in db_service.db[C_HOLIDAYS].find({}).sort("_id", 1)]


async def add_holiday(day: str, name: str) -> dict:
    try:
        await db_service.db[C_HOLIDAYS].insert_one({"_id": day, "name": name.strip()})
    except DuplicateKeyError:
        raise ReminderError("name_taken")
    return {"date": day, "name": name.strip()}


async def remove_holiday(day: str) -> None:
    res = await db_service.db[C_HOLIDAYS].delete_one({"_id": day})
    if res.deleted_count == 0:
        raise ReminderError("not_found")


# ======================================================================================= acceso

def role_of(user: dict) -> Optional[str]:
    """Rol de la persona en la plataforma `recordatorios`, o `None` si no tiene concesión."""
    entry = next((a for a in user.get("access", []) if a.get("platform_id") == PLATFORM_ID), None)
    return entry.get("role") if entry else None


def context(user: dict) -> dict:
    """Lo que la interfaz necesita saber de quien consulta: su rol y qué acciones le corresponden."""
    role = role_of(user)
    valid = role in {r.value for r in Role}
    # `email_domains`: el formulario avisa de un correo de otro dominio (recibe, pero no puede marcar). Solo con rol.
    return {"role": role if valid else None, "actions": [a.value for a in Action if can(role, a)],
            "email_domains": list(settings.ALLOWED_EMAIL_DOMAINS) if valid else []}


# ======================================================================================= correo (S4)

def _deliver_url(reminder_id: str) -> str:
    """Enlace del botón «Entregar»: sin secreto, la identidad la da el inicio de sesión (ADR-022, punto 7)."""
    return f"{settings.PUBLIC_BASE_URL.rstrip('/')}/recordatorios/{reminder_id}"


async def _load_template(template_id: Optional[str], kind: str) -> TemplateData:
    """La plantilla del recordatorio, aunque esté inactiva (los ya creados siguen con ella); si no existe, la
    predeterminada del tipo."""
    oid = _oid(template_id) if template_id else None
    doc = None if oid is None else await db_service.db[C_TEMPLATES].find_one({"_id": oid})
    if doc is None or doc["kind"] != kind:
        doc = await db_service.db[C_TEMPLATES].find_one({"kind": kind, "default": True})
    if doc is None:
        raise ReminderError("template_not_found")
    return TemplateData(kind=doc["kind"], name=doc["name"], subject=doc["subject"],
                        blocks=tuple(Block(b["type"], b.get("value", "")) for b in doc["blocks"]),
                        active=bool(doc.get("active")), default=bool(doc.get("default")))


async def _send(doc: dict, tpl: TemplateData, items: List[RenderItem], note: str, now: datetime, hol: Set[date]) -> int:
    """Renderiza y envía un correo a todos los destinatarios del recordatorio. Devuelve cuántos eran."""
    today = today_in_santiago(now)
    ctx = RenderContext(
        instrument=doc.get("instrument", ""), indicator=doc["indicator_name"], due=date.fromisoformat(doc["due_on"]),
        days_left=business_days_left(today, date.fromisoformat(doc["due_on"]), hol), items=tuple(items), note=note,
        drive_url=doc["drive_url"], deliver_url=_deliver_url(str(doc["_id"])))
    subject, html, text = render(tpl, ctx)
    await mail_service.send(to=doc["to"], subject=subject, html=html, text=text, cc=doc["cc"] or None)
    return len(doc["to"]) + len(doc["cc"])


async def send_notice(reminder_id: str, kind: NoticeType, now: datetime) -> dict:
    """Envía el aviso del recordatorio con su plantilla: la lista trae solo lo abierto (`pending`, `rejected`).
    Un aviso automático reserva antes el correo del día (R13) y devuelve `{"sent": False}` si otro proceso ya lo
    tomó; «enviar ahora» (R14) va aunque ya haya salido uno, pero igual cuenta como el correo del día. Si el envío
    falla se devuelve la reserva, se deja en la bitácora y se lanza `mail_failed`."""
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    check_reminder_not_cancelled(bool(doc.get("cancelled_at")))
    deliveries = [d async for d in db_service.db[C_DELIVERIES].find({"reminder_id": reminder_id})]
    by_mdv = {d["mdv_id"]: d for d in deliveries}
    items = [RenderItem(m["text"], DeliveryStatus(by_mdv[m["id"]]["status"]), by_mdv[m["id"]].get("observation", ""))
             for m in doc.get("mdvs", []) if m["id"] in by_mdv and DeliveryStatus(by_mdv[m["id"]]["status"]) in (S.PENDING, S.REJECTED)]
    if not items:
        raise ReminderError("nothing_to_send")
    today = today_in_santiago(now)
    if kind == NoticeType.MANUAL:
        previous = doc.get("last_notice_on")
        await db_service.db[C_REMINDERS].update_one({"_id": oid}, {"$set": {"last_notice_on": today.isoformat()}})
    else:
        taken = await reserve_notice(reminder_id, today)
        if taken is None:
            return {"sent": False, "reason": "already_sent"}
        previous = taken["previous"]
    try:
        count = await _send(doc, await _load_template(doc.get("template_id"), "aviso"), items, doc.get("note", ""), now,
                            await holidays_set())
    except (MailError, ReminderError) as exc:
        code = exc.code
        await release_notice(reminder_id, today, previous)
        await log_notice(reminder_id, on=today, kind=kind, recipients=0, ok=False, now=_stamp(now), error=code)
        raise ReminderError("mail_failed", code)
    except Exception:
        # Cualquier otro error (dato viejo sin campo, fallo de Mongo...): la reserva no puede quedar puesta sin
        # haber enviado nada. Se devuelve, se anota y se relanza para que el llamador lo vea.
        logger.exception("reminder notice unexpected error reminder=%s type=%s", reminder_id, kind.value)
        await release_notice(reminder_id, today, previous)
        await log_notice(reminder_id, on=today, kind=kind, recipients=0, ok=False, now=_stamp(now), error="unexpected_error")
        raise
    await log_notice(reminder_id, on=today, kind=kind, recipients=count, ok=True, now=_stamp(now))   # el correo ya salió: primero el rastro
    if kind == NoticeType.MANUAL and today < date.fromisoformat(doc["first_on"]):
        # R44: enviar antes de la primera fecha ES el primer aviso; el job no lo repite ese día.
        await db_service.db[C_REMINDERS].update_one({"_id": oid}, {"$set": {"first_sent": True}})
    return {"sent": True, "type": kind.value, "recipients": count}


async def _try_send(reminder_id: str, kind: NoticeType, now: datetime) -> dict:
    try:
        return await send_notice(reminder_id, kind, now)
    except ReminderError as exc:
        return {"sent": False, "code": exc.code, "detail": exc.detail}


async def notify_rejections(reminder_id: str, now: datetime, template_id: Optional[str] = None) -> dict:
    """Avisa a todos los destinatarios de los rechazos que aún no se avisaron: un correo por cada observación
    distinta, con la plantilla de rechazo. Marca `notified` solo si el envío salió; lo que falla se reintenta."""
    oid = _oid(reminder_id)
    doc = None if oid is None else await db_service.db[C_REMINDERS].find_one({"_id": oid})
    if doc is None:
        raise ReminderError("not_found")
    pending = [d async for d in db_service.db[C_DELIVERIES].find(
        {"reminder_id": reminder_id, "status": S.REJECTED.value, "notified": {"$ne": True}})]
    if not pending:
        return {"sent": 0, "failed": []}
    texts = {m["id"]: m["text"] for m in doc.get("mdvs", [])}
    groups: Dict[Tuple[str, Optional[str]], List[dict]] = {}
    for d in pending:                                     # un correo por observación y plantilla distintas
        groups.setdefault((d.get("observation", ""), template_id or d.get("rejection_template_id")), []).append(d)
    hol, today = await holidays_set(), today_in_santiago(now)
    sent, failed = 0, []
    for (observation, tid), ds in groups.items():
        # Se reservan antes de enviar (con una marca propia): dos clics o dos pestañas no mandan el correo dos veces.
        token = str(ObjectId())
        await db_service.db[C_DELIVERIES].update_many(
            {"_id": {"$in": [d["_id"] for d in ds]}, "status": S.REJECTED.value, "notified": {"$ne": True}},
            {"$set": {"notified": True, "notify_token": token}})
        mine = [d async for d in db_service.db[C_DELIVERIES].find({"reminder_id": reminder_id, "notify_token": token})]
        if not mine:
            continue                                      # otro proceso ya los tomó
        items = [RenderItem(texts.get(d["mdv_id"], ""), S.REJECTED, "") for d in mine]        # la observación va en el bloque `nota`
        ids = [d["_id"] for d in mine]
        try:
            count = await _send(doc, await _load_template(tid, "rechazo"), items, observation, now, hol)
        except Exception as exc:
            await db_service.db[C_DELIVERIES].update_many(
                {"_id": {"$in": ids}, "notify_token": token}, {"$set": {"notified": False}, "$unset": {"notify_token": ""}})
            code = exc.code if isinstance(exc, (MailError, ReminderError)) else "unexpected_error"
            await log_notice(reminder_id, on=today, kind=NoticeType.MANUAL, recipients=0, ok=False, now=_stamp(now),
                             error=f"rejection:{code}")
            if not isinstance(exc, (MailError, ReminderError)):
                logger.exception("reminder rejection notice unexpected error reminder=%s", reminder_id)
            failed.append({"code": code, "delivery_ids": [str(i) for i in ids]})
            continue
        await db_service.db[C_DELIVERIES].update_many({"_id": {"$in": ids}}, {"$unset": {"notify_token": ""}})
        await log_notice(reminder_id, on=today, kind=NoticeType.MANUAL, recipients=count, ok=True, now=_stamp(now), error="rejection")
        sent += 1
    return {"sent": sent, "failed": failed}


async def run_daily(now: datetime) -> dict:
    """Job diario (lo dispara el cron del host, ADR-022 punto 9): envía el aviso que toca hoy a cada recordatorio.
    Es idempotente: correrlo dos veces el mismo día no duplica correos (reserva de `last_notice_on`, R13). Un
    recordatorio que falla no frena a los demás."""
    today, hol = today_in_santiago(now), await holidays_set()
    summary = {"date": today.isoformat(), "business_day": is_business_day(today, hol), "considered": 0, "sent": [],
               "skipped": [], "failed": []}
    docs = [d async for d in db_service.db[C_REMINDERS].find({"cancelled_at": None, "first_on": {"$lte": today.isoformat()}})]
    for doc in docs:
        rid = str(doc["_id"])
        summary["considered"] += 1
        try:
            await _daily_one(doc, rid, today, hol, now, summary)
        except Exception as exc:                                    # un registro raro no frena a los demás
            logger.exception("reminder daily job failed reminder=%s", rid)
            summary["failed"].append({"reminder_id": rid, "code": "unexpected_error", "detail": type(exc).__name__})
    return summary


async def _daily_one(doc: dict, rid: str, today: date, hol: Set[date], now: datetime, summary: dict) -> None:
    open_exists = await db_service.db[C_DELIVERIES].find_one({"reminder_id": rid, "status": {"$in": ["pending", "rejected"]}}) is not None
    last = doc.get("last_notice_on")
    kind = notice_for(today, first=date.fromisoformat(doc["first_on"]), second=date.fromisoformat(doc["second_on"]),
                      due=date.fromisoformat(doc["due_on"]), holidays=hol, last_notice_on=date.fromisoformat(last) if last else None,
                      has_open=open_exists, cancelled=False, first_sent=bool(doc.get("first_sent")))
    if kind is None:
        return
    try:
        res = await send_notice(rid, kind, now)
    except ReminderError as exc:
        summary["failed"].append({"reminder_id": rid, "code": exc.code, "detail": exc.detail})
        return
    (summary["sent"] if res["sent"] else summary["skipped"]).append({"reminder_id": rid, "type": kind.value})
