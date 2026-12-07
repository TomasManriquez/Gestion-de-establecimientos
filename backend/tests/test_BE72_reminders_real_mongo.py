"""BE72 — Concurrencia real del módulo reminders contra un MongoDB de verdad (ADR-022, S2).

La base simulada (`fake_mongo.py`) ejecuta una operación a la vez, así que no puede demostrar que el índice único
parcial ni el filtro por estado resistan peticiones simultáneas. Estas pruebas necesitan un Mongo real y se
saltan si no hay uno. Para correrlas:

    docker run -d --rm --ulimit nofile=65536:65536 --name reminders-test-mongo -p 27099:27017 mongo:7.0
    REMINDERS_REAL_MONGO_URL=mongodb://localhost:27099 python -m pytest tests/test_BE72_reminders_real_mongo.py
    docker stop reminders-test-mongo

Cada prueba usa una base propia (`rem_test_<id>`) que borra al terminar. `--ulimit nofile` es necesario: cada base
lleva ~25 colecciones con índices y mongod difiere el cierre de los archivos de una base borrada; con el límite
bajo por defecto de algunos Docker (WSL) mongod se cae (`WT error 24`, «Too many open files») en la 10.ª prueba.
"""
import asyncio
import os
import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from unittest.mock import patch

import pytest
from pymongo.errors import DuplicateKeyError

from app.database.database_service import DatabaseService, db_service
from app.reminders import reminders_seed
from app.reminders.reminders_entity import C_DELIVERIES, C_REMINDERS, C_TEMPLATES, DeliveryStatus as S
from app.reminders.reminders_rules import RECIPIENT, REVIEWER, CleanReminder, MdvView, Recipients, ReminderError
from app.reminders.reminders_service import create_reminder, reserve_notice, transition_delivery

URL = os.environ.get("REMINDERS_REAL_MONGO_URL")
pytestmark = pytest.mark.skipif(not URL, reason="REMINDERS_REAL_MONGO_URL no está definida (ver el docstring)")

NOW = datetime(2026, 11, 19, 12, 0)


def _clean(*mdv_ids):
    return CleanReminder(
        teams=("gestion-de-personas",), indicator_id="i1", indicator_name="Indicador",
        mdvs=tuple(MdvView(m, f"texto {m}") for m in mdv_ids), recipients=Recipients(("a@slepllanquihue.cl",), ()),
        first=date(2026, 11, 23), second=date(2026, 12, 3), due=date(2026, 12, 18),
        drive_url="https://drive.google.com/drive/folders/x", template_id="t1", note="")


@asynccontextmanager
async def real_db():
    from motor.motor_asyncio import AsyncIOMotorClient
    client = AsyncIOMotorClient(URL, serverSelectionTimeoutMS=5000)
    db = client[f"rem_test_{uuid.uuid4().hex[:10]}"]
    ds = DatabaseService()
    ds.db = db
    await ds.ensure_indexes()                       # los índices de producción, no una copia
    try:
        with patch.object(db_service, "db", db):
            yield db
    finally:
        await client.drop_database(db.name)
        client.close()


def _codes(results):
    return sorted(type(r).__name__ if not isinstance(r, ReminderError) else r.code for r in results)


async def test_BE72_partial_unique_index_exists_with_holds_filter():
    async with real_db() as db:
        info = await db[C_DELIVERIES].index_information()
        partial = [v for v in info.values() if v.get("unique") and v.get("key") == [("mdv_id", 1)]]
        assert len(partial) == 1 and partial[0]["partialFilterExpression"] == {"holds": True}


async def test_BE72_R08_only_one_of_many_simultaneous_creates_wins_the_mdv():
    async with real_db() as db:
        results = await asyncio.gather(*[create_reminder(_clean("m1"), created_by=f"u{i}", now=NOW) for i in range(25)],
                                       return_exceptions=True)
        wins = [r for r in results if isinstance(r, dict)]
        assert len(wins) == 1
        assert _codes([r for r in results if not isinstance(r, dict)]) == ["mdv_taken"] * 24
        assert await db[C_REMINDERS].count_documents({}) == 1 and await db[C_DELIVERIES].count_documents({}) == 1


async def test_BE72_R08_overlapping_sets_never_leave_orphans_or_double_hold():
    async with real_db() as db:
        sets = [("m1", "m2"), ("m2", "m3"), ("m3", "m4"), ("m4", "m1"), ("m5",), ("m5", "m6")]
        results = await asyncio.gather(*[create_reminder(_clean(*s), created_by="u", now=NOW) for s in sets],
                                       return_exceptions=True)
        assert all(isinstance(r, dict) or (isinstance(r, ReminderError) and r.code == "mdv_taken") for r in results)
        held = [d["mdv_id"] async for d in db[C_DELIVERIES].find({"holds": True})]
        assert len(held) == len(set(held))                                      # ningún MdV en dos recordatorios
        owners = {d["reminder_id"] async for d in db[C_DELIVERIES].find({})}
        assert owners == {str(d["_id"]) async for d in db[C_REMINDERS].find({})}   # no quedaron entregas huérfanas


async def test_BE72_R06_simultaneous_marks_on_one_delivery_only_one_passes():
    async with real_db() as db:
        r = await create_reminder(_clean("m1"), created_by="u", now=NOW)
        did = str((await db[C_DELIVERIES].find_one({}))["_id"])
        results = await asyncio.gather(*[
            transition_delivery(did, current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT, by=f"p{i}@x.cl", now=NOW)
            for i in range(20)], return_exceptions=True)
        assert len([x for x in results if isinstance(x, dict)]) == 1
        assert _codes([x for x in results if not isinstance(x, dict)]) == ["stale_state"] * 19
        assert len((await db[C_DELIVERIES].find_one({}))["history"]) == 1


async def test_BE72_R09_reopen_and_new_reminder_race_for_a_freed_mdv():
    async with real_db() as db:
        await create_reminder(_clean("m1"), created_by="u", now=NOW)
        did = str((await db[C_DELIVERIES].find_one({}))["_id"])
        await transition_delivery(did, current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT, by="p", now=NOW)
        await transition_delivery(did, current=S.UNDER_REVIEW, target=S.APPROVED, actor=REVIEWER, by="e", now=NOW)
        reopen, create = await asyncio.gather(
            transition_delivery(did, current=S.APPROVED, target=S.UNDER_REVIEW, actor=REVIEWER, by="e", now=NOW),
            create_reminder(_clean("m1"), created_by="u2", now=NOW), return_exceptions=True)
        assert isinstance(reopen, dict) != isinstance(create, dict)             # gana uno solo
        loser = create if isinstance(reopen, dict) else reopen
        assert isinstance(loser, ReminderError) and loser.code == "mdv_taken"
        assert await db[C_DELIVERIES].count_documents({"mdv_id": "m1", "holds": True}) == 1


async def test_BE72_R13_simultaneous_job_runs_reserve_the_days_notice_once():
    async with real_db() as db:
        r = await create_reminder(_clean("m1"), created_by="u", now=NOW)
        rid = str(r["_id"])
        got = await asyncio.gather(*[reserve_notice(rid, date(2026, 11, 23)) for _ in range(20)])
        assert len([g for g in got if g is not None]) == 1
        assert (await db[C_REMINDERS].find_one({}))["last_notice_on"] == "2026-11-23"


async def test_BE72_R28_only_one_default_template_per_kind():
    async with real_db() as db:
        await reminders_seed.apply(db, await reminders_seed.plan(db, now=NOW))
        dup = {"kind": "aviso", "name": "Otra", "name_key": "otra", "subject": "x", "blocks": [], "active": True,
               "default": True}
        with pytest.raises(DuplicateKeyError):
            await db[C_TEMPLATES].insert_one(dict(dup))
        await db[C_TEMPLATES].insert_one({**dup, "default": False})            # una no predeterminada sí cabe


async def test_BE72_seed_loads_into_a_real_database_twice_without_duplicating():
    async with real_db() as db:
        p = await reminders_seed.plan(db, now=NOW)
        await reminders_seed.apply(db, p)
        counts = [await db[c].count_documents({}) for c in
                  ("reminder_instruments", "reminder_teams", "reminder_indicators", "reminder_directory",
                   "reminder_holidays", "reminder_templates")]
        assert counts == [7, 10, 107, 314, 9, 2]
        assert (await reminders_seed.plan(db, now=NOW)).total == 0
        assert await db.platforms.count_documents({"_id": "recordatorios"}) == 1


# ----- los flujos del service (S3) con la semántica de Mongo de verdad: regex, $pull, índices parciales -----

AWARE_NOW = datetime(2026, 11, 20, 12, 0, tzinfo=__import__("datetime").timezone.utc)


async def test_BE72_service_flows_behave_the_same_on_a_real_database():
    from app.reminders import reminders_service as svc
    async with real_db() as db:
        await reminders_seed.apply(db, await reminders_seed.plan(db, now=NOW))
        ind = await db.reminder_indicators.find_one({"legacy_id": 2})
        mdvs = [m["id"] for m in ind["mdvs"]]
        tpl = str((await db[C_TEMPLATES].find_one({"kind": "aviso"}))["_id"])
        body = {"teams": ["gestion-de-personas"], "indicator_id": str(ind["_id"]), "mdv_ids": mdvs[:3],
                "to": ["ana@slepllanquihue.cl"], "cc": [], "first_on": "2026-11-23", "second_on": "2026-12-03",
                "due_on": "2026-12-18", "drive_url": "https://drive.google.com/drive/folders/x", "template_id": tpl, "note": ""}
        rem = (await svc.create(body, created_by="u1", now=AWARE_NOW))["reminder"]
        assert rem["status"] == "pending" and rem["days_left"] == 19
        ids = [i["delivery_id"] for i in rem["items"]]
        assert (await svc.mark(rem["id"], ids, email="Ana@slepllanquihue.cl", now=AWARE_NOW))["done"] == ids
        assert (await svc.review(rem["id"], ids[:1], "approve", by="e@slepllanquihue.cl", now=AWARE_NOW))["done"] == ids[:1]
        assert (await svc.review(rem["id"], ids[1:], "reject", by="e@slepllanquihue.cl", now=AWARE_NOW, observation="Falta firma"))["done"] == ids[1:]
        got = await svc.get_reminder(rem["id"], AWARE_NOW)
        assert [i["status"] for i in got["items"]] == ["approved", "rejected", "rejected"] and got["status"] == "pending"
        assert [r["id"] for r in await svc.my_reminders("ANA@slepllanquihue.cl", AWARE_NOW)] == [rem["id"]]
        assert [r["id"] for r in await svc.list_reminders(AWARE_NOW, q="inducción")] == [rem["id"]]
        assert await svc.list_reminders(AWARE_NOW, q=".*") == []                              # el texto se escapa
        # editar: quitar un MdV pendiente es imposible aquí (están rechazados); agregar el cuarto sí
        up = await svc.update(rem["id"], {"mdv_ids": mdvs[:4]}, by="e", now=AWARE_NOW)
        assert [i["status"] for i in up["reminder"]["items"]][-1] == "pending"
        # catálogo
        await svc.patch_mdv(str(ind["_id"]), mdvs[3], name="Renombrado", active=None)
        assert (await db.reminder_indicators.find_one({"_id": ind["_id"]}))["mdvs"][3]["text"] == "Renombrado"
        assert (await svc.get_reminder(rem["id"], AWARE_NOW))["items"][3]["text"] != "Renombrado"       # R24
        # grupos: $pull
        g = await svc.create_group("Jefaturas", ["a@slepllanquihue.cl", "b@slepllanquihue.cl"], created_by="u", now=AWARE_NOW)
        assert (await svc.remove_group_email(g["id"], "A@slepllanquihue.cl"))["emails"] == ["b@slepllanquihue.cl"]
        # directorio: solo personas
        await db.reminder_directory.insert_one({"email": "zz.persona@slepllanquihue.cl", "name": "Zeta Persona", "kind": "persona"})
        await db.reminder_directory.insert_one({"email": "zz.alias@slepllanquihue.cl", "name": "Zeta Alias", "kind": "grupo"})
        assert [d["email"] for d in await svc.search_directory("zeta")] == ["zz.persona@slepllanquihue.cl"]
        # cancelar libera los MdV
        await svc.cancel(rem["id"], by="e", now=AWARE_NOW)
        assert await db[C_DELIVERIES].count_documents({"holds": True}) == 0
        assert (await svc.create(body, created_by="u2", now=AWARE_NOW))["reminder"]["status"] == "pending"


async def test_BE72_default_template_switch_respects_the_unique_partial_index():
    from app.reminders import reminders_service as svc
    async with real_db() as db:
        await reminders_seed.apply(db, await reminders_seed.plan(db, now=NOW))
        t = {"kind": "aviso", "name": "Formal", "subject": "{indicador}", "active": True, "default": True,
             "blocks": [{"type": "medios", "value": ""}, {"type": "boton", "value": "Ir"}]}
        made = await svc.create_template(t, by="a", now=AWARE_NOW)
        assert made["warnings"] == ["no_note_block"]
        assert await db[C_TEMPLATES].count_documents({"kind": "aviso", "default": True}) == 1
        assert (await db[C_TEMPLATES].find_one({"kind": "aviso", "default": True}))["name"] == "Formal"


async def test_BE72_R13_simultaneous_daily_jobs_send_one_mail_per_reminder(mailbox):
    """Dos cron (o dos réplicas) corriendo a la vez: cada recordatorio recibe un solo correo ese día."""
    from app.reminders import reminders_service as svc
    async with real_db() as db:
        await reminders_seed.apply(db, await reminders_seed.plan(db, now=NOW))
        ind = await db.reminder_indicators.find_one({"legacy_id": 2})
        tpl = str((await db[C_TEMPLATES].find_one({"kind": "aviso"}))["_id"])
        for k in range(3):
            await svc.create({"teams": ["gestion-de-personas"], "indicator_id": str(ind["_id"]), "mdv_ids": [ind["mdvs"][k]["id"]],
                              "to": ["ana@slepllanquihue.cl"], "cc": [], "first_on": "2026-11-23", "second_on": "2026-12-03",
                              "due_on": "2026-12-18", "drive_url": "https://drive.google.com/drive/folders/x",
                              "template_id": tpl, "note": ""}, created_by="u", now=AWARE_NOW)
        runs = await asyncio.gather(*[svc.run_daily(datetime(2026, 11, 23, 12, 0, tzinfo=__import__("datetime").timezone.utc)) for _ in range(8)])
        assert sum(len(r["sent"]) for r in runs) == 3 and len(mailbox.messages) == 3
        assert await db["reminder_notice_log"].count_documents({"ok": True}) == 3
