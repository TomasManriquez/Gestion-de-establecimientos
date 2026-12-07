"""BE79 — auditoría del código (2026-12): un corte en mal momento no deja MdV bloqueados, un error inesperado no
silencia el aviso del día, y el correo de rechazo ni cambia de plantilla al reintentar ni se duplica."""
import pytest
from bson import ObjectId

from app.mail.mail_service import MailError
from app.reminders import reminders_service as svc
from tests.conftest import run
from tests.test_BE73_reminders_api import P, code
from tests.test_BE74_reminders_notices import _marked, at, env, job, sent  # noqa: F401  (fixture `env` y ayudas)


# ---------------------------------------------------------------- 1. MdV bloqueados
def test_BE79_a_failure_while_saving_the_deliveries_leaves_nothing_behind(env, monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("mongo caído")
    monkeypatch.setattr(env.db.reminder_deliveries, "insert_many", boom)
    with pytest.raises(RuntimeError):
        env.create()
    assert env.db.reminders.docs == [] and env.db.reminder_deliveries.docs == []
    monkeypatch.undo()
    assert env.create().status_code == 201                                                  # los MdV siguen libres


def test_BE79_a_crash_between_the_two_inserts_can_be_cancelled_and_frees_the_mdv(env, monkeypatch):
    """El proceso muere con una entrega ya guardada y la compensación también falla: el recordatorio existe, así que
    se puede cancelar y el MdV vuelve a estar disponible (antes quedaba bloqueado sin dueño)."""
    real_one = env.db.reminder_deliveries.insert_one

    async def half(docs, *a, **k):
        await real_one(docs[0])
        raise RuntimeError("el proceso murió")

    async def no_cleanup(*a, **k):
        raise RuntimeError("tampoco se pudo compensar")
    monkeypatch.setattr(env.db.reminder_deliveries, "insert_many", half)
    monkeypatch.setattr(env.db.reminder_deliveries, "delete_many", no_cleanup)
    with pytest.raises(RuntimeError):
        env.create()
    monkeypatch.undo()
    assert len(env.db.reminders.docs) == 1 and len(env.db.reminder_deliveries.docs) == 1
    rid = str(env.db.reminders.docs[0]["_id"])
    assert env.c.post(f"{P}/{rid}/cancel", headers=env.h["editor"]).status_code == 200
    assert env.create().status_code == 201


def test_BE79_editing_a_reminder_cancelled_meanwhile_does_not_leave_a_blocking_delivery(env, monkeypatch):
    rem = env.make(mdv_ids=env.mdvs[:1])
    real_one = env.db.reminder_deliveries.insert_one

    async def insert_then_cancel(doc, *a, **k):
        out = await real_one(doc, *a, **k)
        for r in env.db.reminders.docs:                                                     # la cancelan justo en medio
            r["cancelled_at"] = at("2026-11-20")
        return out
    monkeypatch.setattr(env.db.reminder_deliveries, "insert_one", insert_then_cancel)
    r = env.c.patch(f"{P}/{rem['id']}", json={"mdv_ids": env.mdvs[:2]}, headers=env.h["editor"])
    assert r.status_code == 409 and code(r) == "reminder_cancelled"
    new = [d for d in env.db.reminder_deliveries.docs if d["mdv_id"] == env.mdvs[1]]
    assert new and all(d["status"] == "cancelled" and not d.get("holds") for d in new)


# ---------------------------------------------------------------- 2. error inesperado en el aviso
def test_BE79_unexpected_error_in_send_releases_the_day_and_is_logged(env, mailbox, monkeypatch):
    rem = env.make()
    real = svc._send

    async def broken(*a, **k):
        raise KeyError("campo viejo")
    monkeypatch.setattr(svc, "_send", broken)
    with pytest.raises(KeyError):
        run(svc.send_notice(rem["id"], svc.NoticeType.FIRST, at("2026-11-23")))
    assert env.db.reminders.docs[0]["last_notice_on"] is None                                # la reserva se devolvió
    assert any(not l["ok"] and l["error"] == "unexpected_error" for l in env.db.reminder_notice_log.docs)
    monkeypatch.setattr(svc, "_send", real)
    assert sent(job("2026-11-23")) == [(rem["id"], "first")]                                 # el mismo día se reintenta


def test_BE79_a_broken_record_does_not_stop_the_other_reminders(env, mailbox):
    bad = env.make(mdv_ids=[env.mdvs[0]])
    good = env.make(mdv_ids=[env.mdvs[1]], to=["otra.persona@slepllanquihue.cl"], cc=[])
    for r in env.db.reminders.docs:
        if str(r["_id"]) == bad["id"]:
            del r["second_on"]                                                               # dato viejo sin el campo
    s = job("2026-11-23")
    assert sent(s) == [(good["id"], "first")]
    assert s["failed"] == [{"reminder_id": bad["id"], "code": "unexpected_error", "detail": "KeyError"}]
    assert s["considered"] == 2


# ---------------------------------------------------------------- 3. correo de rechazo
def _custom_rejection_template(env):
    blocks = [{"type": "medios", "value": ""}, {"type": "nota", "value": ""}, {"type": "boton", "value": "Corregir"}]
    r = env.c.post(f"{P}/templates", json={"kind": "rechazo", "name": "Propia", "subject": "PROPIA {indicador}", "active": True,
                                           "default": False, "blocks": blocks}, headers=env.h["admin"])
    assert r.status_code == 201, r.text
    return r.json()["template"]["id"]


def test_BE79_retrying_the_rejection_notice_keeps_the_template_chosen_when_rejecting(env, mailbox):
    tid = _custom_rejection_template(env)
    rem, ids = _marked(env, mailbox, 1)
    mailbox.fail_with = MailError("mail_timeout")
    env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta", "template_id": tid}, headers=env.h["editor"])
    mailbox.fail_with = None
    r = env.c.post(f"{P}/{rem['id']}/retry-rejection-notice", headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["sent"] == 1
    assert mailbox.messages[-1]["subject"].startswith("PROPIA")                                # no la predeterminada


def test_BE79_two_simultaneous_retries_send_the_rejection_notice_once(env, mailbox, monkeypatch):
    rem, ids = _marked(env, mailbox, 1)
    mailbox.fail_with = MailError("mail_timeout")
    env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta"}, headers=env.h["editor"])
    mailbox.fail_with = None
    real, inner = svc.holidays_set, []

    async def second_click_arrives_after_the_first_read(*a, **k):                           # justo entre leer y reservar
        if not inner:
            inner.append(None)                                                              # marca antes: la llamada interna también pasa por aquí
            inner[0] = await svc.notify_rejections(rem["id"], at("2026-11-20"))
        return await real(*a, **k)
    monkeypatch.setattr(svc, "holidays_set", second_click_arrives_after_the_first_read)
    first = run(svc.notify_rejections(rem["id"], at("2026-11-20")))
    assert inner[0]["sent"] == 1 and first["sent"] == 0                                    # solo uno de los dos envía
    assert len(mailbox.messages) == 1


def test_BE79_a_failed_rejection_notice_gives_the_claim_back(env, mailbox):
    rem, ids = _marked(env, mailbox, 1)
    mailbox.fail_with = MailError("mail_timeout")
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta"}, headers=env.h["editor"])
    assert r.json()["notice"]["failed"][0]["code"] == "mail_timeout"
    d = env.db.reminder_deliveries.docs[0]
    assert d["notified"] is False and "notify_token" not in d
