"""BE71 — Persistencia atómica y carga inicial del módulo reminders (ADR-022, S2).

Con la base simulada (`tests/fake_mongo.py`), que modela índices únicos y parciales. La prueba contra un Mongo de
verdad, con peticiones realmente simultáneas, es `test_BE72_reminders_real_mongo.py`.
"""
from datetime import date, datetime

import pytest

from app.reminders import reminders_seed
from app.reminders.reminders_entity import C_DELIVERIES, C_REMINDERS, DeliveryStatus as S, NoticeType
from app.reminders.reminders_rules import (
    RECIPIENT, REVIEWER, CleanReminder, MdvView, Recipients, ReminderError,
)
from app.reminders.reminders_service import (
    create_reminder, held_mdvs, log_notice, release_notice, reserve_notice, transition_delivery,
)

NOW = datetime(2026, 11, 19, 12, 0)
TODAY = date(2026, 11, 23)


async def _indexes(db):
    """Los mismos índices únicos que crea `DatabaseService.ensure_indexes` (si cambian allá, cambian aquí)."""
    await db[C_DELIVERIES].create_index([("reminder_id", 1), ("mdv_id", 1)], unique=True)
    await db[C_DELIVERIES].create_index("mdv_id", unique=True, partialFilterExpression={"holds": True})


def _clean(*mdv_ids):
    return CleanReminder(
        teams=("gestion-de-personas",), indicator_id="i1", indicator_name="Inducción oportuna",
        mdvs=tuple(MdvView(m, f"texto {m}") for m in mdv_ids), recipients=Recipients(("a@slepllanquihue.cl",), ()),
        first=date(2026, 11, 23), second=date(2026, 12, 3), due=date(2026, 12, 18),
        drive_url="https://drive.google.com/drive/folders/x", template_id="t1", note="")


def _run(coro):
    from tests.conftest import run
    return run(coro)


@pytest.fixture
def db(fake_db):
    _run(_indexes(fake_db))
    return fake_db


def err(coro):
    with pytest.raises(ReminderError) as e:
        _run(coro)
    return e.value.code


def deliveries(db, **filt):
    return [d for d in db[C_DELIVERIES].docs if all(d.get(k) == v for k, v in filt.items())]


# ============================================================ crear

def test_BE71_create_stores_reminder_and_one_pending_delivery_per_mdv(db):
    r = _run(create_reminder(_clean("m1", "m2"), created_by="u1", now=NOW))
    assert [d["mdv_id"] for d in deliveries(db, reminder_id=str(r["_id"]))] == ["m1", "m2"]
    assert all(d["status"] == "pending" and d["holds"] is True for d in db[C_DELIVERIES].docs)
    assert r["last_notice_on"] is None and r["cancelled_at"] is None
    assert [m["text"] for m in r["mdvs"]] == ["texto m1", "texto m2"]            # R24: copia del texto
    assert _run(held_mdvs(["m1", "m2", "m3"])) == {"m1", "m2"}


def test_BE71_R08_same_mdv_cannot_be_in_two_active_reminders(db):
    _run(create_reminder(_clean("m1"), created_by="u1", now=NOW))
    assert err(create_reminder(_clean("m1"), created_by="u2", now=NOW)) == "mdv_taken"
    assert len(db[C_REMINDERS].docs) == 1 and len(db[C_DELIVERIES].docs) == 1      # no quedó nada a medias


def test_BE71_R08_partial_overlap_rolls_back_the_free_mdvs_too(db):
    _run(create_reminder(_clean("m2"), created_by="u1", now=NOW))
    assert err(create_reminder(_clean("m1", "m2", "m3"), created_by="u2", now=NOW)) == "mdv_taken"
    assert [d["mdv_id"] for d in db[C_DELIVERIES].docs] == ["m2"]                  # m1 y m3 no se quedaron
    assert len(db[C_REMINDERS].docs) == 1


# ============================================================ transiciones

def _make(db, *mdv_ids):
    r = _run(create_reminder(_clean(*mdv_ids), created_by="u1", now=NOW))
    return r, {d["mdv_id"]: str(d["_id"]) for d in deliveries(db, reminder_id=str(r["_id"]))}


def _go(delivery_id, current, target, actor, **kw):
    return _run(transition_delivery(delivery_id, current=current, target=target, actor=actor, by="x@slepllanquihue.cl",
                                    now=NOW, **kw))


def test_BE71_R06_full_flow_mark_reject_remark_approve(db):
    _, ids = _make(db, "m1")
    d = ids["m1"]
    assert _go(d, S.PENDING, S.UNDER_REVIEW, RECIPIENT)["status"] == "under_review"
    rej = _go(d, S.UNDER_REVIEW, S.REJECTED, REVIEWER, observation="  Falta la firma  ")
    assert rej["status"] == "rejected" and rej["observation"] == "Falta la firma" and rej["holds"] is True
    assert _go(d, S.REJECTED, S.UNDER_REVIEW, RECIPIENT)["observation"] == ""
    appr = _go(d, S.UNDER_REVIEW, S.APPROVED, REVIEWER)
    assert appr["status"] == "approved" and "holds" not in appr                       # R08: aprobar libera el MdV
    assert [(h["from"], h["to"]) for h in appr["history"]] == [
        ("pending", "under_review"), ("under_review", "rejected"), ("rejected", "under_review"),
        ("under_review", "approved")]
    assert appr["history"][1]["note"] == "Falta la firma"


def test_BE71_R06_invalid_forbidden_and_missing_observation(db):
    _, ids = _make(db, "m1")
    d = ids["m1"]
    assert err(transition_delivery(d, current=S.PENDING, target=S.APPROVED, actor=REVIEWER, by="x", now=NOW)) == "invalid_transition"
    assert err(transition_delivery(d, current=S.PENDING, target=S.UNDER_REVIEW, actor=REVIEWER, by="x", now=NOW)) == "forbidden_transition"
    _go(d, S.PENDING, S.UNDER_REVIEW, RECIPIENT)
    assert err(transition_delivery(d, current=S.UNDER_REVIEW, target=S.REJECTED, actor=REVIEWER, by="x", now=NOW)) == "observation_required"
    assert err(transition_delivery("0" * 24, current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT, by="x", now=NOW)) == "not_found"
    assert err(transition_delivery("no-es-id", current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT, by="x", now=NOW)) == "not_found"


def test_BE71_R06_second_identical_change_loses_with_stale_state(db):
    _, ids = _make(db, "m1")
    _go(ids["m1"], S.PENDING, S.UNDER_REVIEW, RECIPIENT)
    assert err(transition_delivery(ids["m1"], current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT,
                                   by="x", now=NOW)) == "stale_state"
    assert len(deliveries(db, mdv_id="m1")[0]["history"]) == 1                      # la segunda no escribió historial


def test_BE71_R09_reopen_fails_while_another_reminder_holds_the_mdv(db):
    _, ids = _make(db, "m1")
    d = ids["m1"]
    _go(d, S.PENDING, S.UNDER_REVIEW, RECIPIENT)
    _go(d, S.UNDER_REVIEW, S.APPROVED, REVIEWER)
    _make(db, "m1")                                                                  # el MdV quedó libre: otro lo toma
    assert err(transition_delivery(d, current=S.APPROVED, target=S.UNDER_REVIEW, actor=REVIEWER, by="x", now=NOW)) == "mdv_taken"
    assert deliveries(db, _id=deliveries(db, status="approved")[0]["_id"])[0]["status"] == "approved"   # sin cambios


def test_BE71_R09_reopen_works_when_the_mdv_is_free_and_holds_it_again(db):
    _, ids = _make(db, "m1")
    d = ids["m1"]
    _go(d, S.PENDING, S.UNDER_REVIEW, RECIPIENT)
    _go(d, S.UNDER_REVIEW, S.APPROVED, REVIEWER)
    assert _run(held_mdvs(["m1"])) == set()
    assert _go(d, S.APPROVED, S.UNDER_REVIEW, REVIEWER)["holds"] is True
    assert _run(held_mdvs(["m1"])) == {"m1"}


def test_BE71_R06_cancelled_reminder_admits_no_transitions(db):
    r, ids = _make(db, "m1")
    db[C_REMINDERS].docs[0]["cancelled_at"] = NOW
    assert err(transition_delivery(ids["m1"], current=S.PENDING, target=S.UNDER_REVIEW, actor=RECIPIENT,
                                   by="x", now=NOW)) == "reminder_cancelled"


def test_BE71_remove_pending_mdv_cancels_delivery_and_frees_it(db):
    _, ids = _make(db, "m1")
    assert "holds" not in _go(ids["m1"], S.PENDING, S.CANCELLED, REVIEWER)
    assert _run(held_mdvs(["m1"])) == set()
    _make(db, "m1")                                                                  # otro recordatorio ya puede pedirlo


# ============================================================ aviso del día

def test_BE71_R13_notice_reservation_is_one_per_day(db):
    r, _ = _make(db, "m1")
    rid = str(r["_id"])
    first = _run(reserve_notice(rid, TODAY))
    assert first == {"previous": None}
    assert _run(reserve_notice(rid, TODAY)) is None                                  # el job corrió dos veces: no envía de nuevo
    assert _run(reserve_notice(rid, date(2026, 11, 24))) == {"previous": "2026-11-23"}


def test_BE71_R13_released_reservation_can_be_taken_again(db):
    r, _ = _make(db, "m1")
    rid = str(r["_id"])
    got = _run(reserve_notice(rid, TODAY))
    _run(release_notice(rid, TODAY, got["previous"]))                                # el envío falló
    assert db[C_REMINDERS].docs[0]["last_notice_on"] is None
    assert _run(reserve_notice(rid, TODAY)) == {"previous": None}


def test_BE71_R13_cancelled_or_unknown_reminder_reserves_nothing(db):
    r, _ = _make(db, "m1")
    db[C_REMINDERS].docs[0]["cancelled_at"] = NOW
    assert _run(reserve_notice(str(r["_id"]), TODAY)) is None
    assert _run(reserve_notice("no-es-id", TODAY)) is None


def test_BE71_notice_log_is_append_only(db):
    _run(log_notice("r1", on=TODAY, kind=NoticeType.FIRST, recipients=3, ok=True, now=NOW))
    _run(log_notice("r1", on=TODAY, kind=NoticeType.MANUAL, recipients=3, ok=False, now=NOW, error="mail_timeout"))
    docs = db["reminder_notice_log"].docs
    assert [(d["type"], d["ok"], d["error"]) for d in docs] == [("first", True, ""), ("manual", False, "mail_timeout")]


# ============================================================ carga inicial

def _count(db, name):
    return len(db[name].docs)


def test_BE71_seed_plan_counts_match_the_adr(fake_db):
    p = _run(reminders_seed.plan(fake_db, now=NOW))
    assert p.counts == {"plataforma": 1, "instrumentos": 7, "equipos": 10, "indicadores": 107, "correos": 314,
                        "feriados": 9, "plantillas": 2}
    assert _run(fake_db.platforms.count_documents({})) == 0                          # planear no escribe


def test_BE71_seed_apply_loads_everything_and_is_idempotent(fake_db):
    p = _run(reminders_seed.plan(fake_db, now=NOW))
    _run(reminders_seed.apply(fake_db, p))
    assert [_count(fake_db, c) for c in ("reminder_instruments", "reminder_teams", "reminder_indicators",
                                         "reminder_directory", "reminder_holidays", "reminder_templates")] == [7, 10, 107, 314, 9, 2]
    assert _run(fake_db.platforms.find_one({"_id": "recordatorios"}))["roles"] == ["admin", "editor", "viewer"]
    assert sum(len(i["mdvs"]) for i in fake_db.reminder_indicators.docs) == 190
    assert _run(reminders_seed.plan(fake_db, now=NOW)).total == 0                    # segunda corrida: nada que hacer


def test_BE71_seed_directory_kinds_and_normalization(fake_db):
    _run(reminders_seed.apply(fake_db, _run(reminders_seed.plan(fake_db, now=NOW))))
    kinds = {}
    for d in fake_db.reminder_directory.docs:
        kinds[d["kind"]] = kinds.get(d["kind"], 0) + 1
        assert d["email"] == d["email"].casefold()
    assert kinds == {"persona": 305, "grupo": 9}
    assert not [d for d in fake_db.reminder_directory.docs if d["email"].startswith("adriana.villanueva@")]


def test_BE71_seed_default_templates_are_valid_and_default(fake_db):
    _run(reminders_seed.apply(fake_db, _run(reminders_seed.plan(fake_db, now=NOW))))
    kinds = sorted((t["kind"], t["default"], t["active"]) for t in fake_db.reminder_templates.docs)
    assert kinds == [("aviso", True, True), ("rechazo", True, True)]


def test_BE71_seed_never_overwrites_manual_edits(fake_db):
    _run(reminders_seed.apply(fake_db, _run(reminders_seed.plan(fake_db, now=NOW))))
    ind = fake_db.reminder_indicators.docs[0]
    ind["name"], ind["active"] = "Nombre corregido a mano", False
    ind["mdvs"][0]["text"], ind["mdvs"][0]["active"] = "MdV renombrado", False
    fake_db.reminder_teams.docs[0]["name"] = "Equipo renombrado"
    fake_db.reminder_templates.docs[0]["subject"] = "Asunto editado"
    fake_db.reminder_holidays.docs.pop()                                              # un feriado borrado a propósito reaparece
    p = _run(reminders_seed.plan(fake_db, now=NOW))
    assert p.counts == {"feriados": 1}
    _run(reminders_seed.apply(fake_db, p))
    assert fake_db.reminder_indicators.docs[0]["name"] == "Nombre corregido a mano"
    assert fake_db.reminder_indicators.docs[0]["mdvs"][0]["text"] == "MdV renombrado"
    assert fake_db.reminder_teams.docs[0]["name"] == "Equipo renombrado"
    assert fake_db.reminder_templates.docs[0]["subject"] == "Asunto editado"


def test_BE71_seed_adds_only_a_missing_mdv_to_an_existing_indicator(fake_db):
    _run(reminders_seed.apply(fake_db, _run(reminders_seed.plan(fake_db, now=NOW))))
    ind = fake_db.reminder_indicators.docs[0]
    n = len(ind["mdvs"])
    gone = ind["mdvs"].pop(0)
    p = _run(reminders_seed.plan(fake_db, now=NOW))
    assert p.counts == {"medios de verificación": 1}
    _run(reminders_seed.apply(fake_db, p))
    again = fake_db.reminder_indicators.docs[0]["mdvs"]
    assert len(again) == n                                                            # volvió a haber los mismos
    assert again[-1]["seed_key"] == gone["seed_key"] and again[-1]["id"] != gone["id"]   # con su propio id


def test_BE71_seed_two_mdvs_without_legacy_id_get_distinct_keys(fake_db):
    _run(reminders_seed.apply(fake_db, _run(reminders_seed.plan(fake_db, now=NOW))))
    keys = [m["seed_key"] for i in fake_db.reminder_indicators.docs for m in i["mdvs"]]
    assert len(keys) == len(set(keys)) == 190
    assert any(k.startswith("60:n") for k in keys) and any(k.startswith("71:n") for k in keys)


def test_BE71_seed_files_are_consistent():
    cat = reminders_seed.load_catalog()
    assert len(cat["instruments"]) == 7 and len(cat["teams"]) == 10 and len(cat["indicators"]) == 107
    assert reminders_seed.load_directory()[0]["email"] == "adriana.villanuevaja@slepllanquihue.cl"
