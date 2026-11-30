"""BE77 — R45: al entregar un MdV se avisa a quienes revisan (ADR-022). Un correo por acción de marcar, a las cuentas
activas con rol `editor` o `admin` en `recordatorios`; si el correo falla, la entrega queda marcada igual."""
from app.mail.mail_service import MailError
from tests.test_BE73_reminders_api import P
from tests.test_BE74_reminders_notices import env  # noqa: F401  (fixture `env` con el buzón falso)

REVIEWERS = ["doble@slepllanquihue.cl", "rem.admin@slepllanquihue.cl", "rem.editor@slepllanquihue.cl"]


def _mark(env, rem, ids, who="ana", **extra):
    return env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids, **extra}, headers=env.h[who])


def _reviews(mailbox):
    return [m for m in mailbox.messages if m["subject"].startswith("Entrega por revisar")]


def test_BE77_marking_notifies_the_reviewers_with_who_delivered_and_what(env, mailbox):
    rem = env.make()
    d = list(env.items(rem).values())
    r = _mark(env, rem, d[:2], delivered_by="jefa@slepllanquihue.cl")
    assert r.status_code == 200 and r.json()["review_notice"] == {"sent": True, "recipients": 3}
    (msg,) = _reviews(mailbox)
    assert sorted(msg["to"]) == REVIEWERS and msg["cc"] is None
    assert "jefa@slepllanquihue.cl" in msg["text"] and msg["text"].count("\n- ") == 2          # un correo por acción, con los dos MdV
    assert "/recordatorios" in msg["text"] and rem["indicator_name"] in msg["subject"]


def test_BE77_only_active_accounts_with_editor_or_admin_role_are_notified(env, mailbox):
    rem = env.make()                                                                           # el editor crea antes de desactivarse
    for u in env.db.users.docs:
        if u["email"] == "rem.editor@slepllanquihue.cl":
            u["status"] = "disabled"
    _mark(env, rem, [list(env.items(rem).values())[0]])
    (msg,) = _reviews(mailbox)
    assert sorted(msg["to"]) == ["doble@slepllanquihue.cl", "rem.admin@slepllanquihue.cl"]    # sin viewer, sin desactivada ni sin rol


def test_BE77_a_failed_mail_does_not_undo_the_delivery(env, mailbox):
    rem = env.make()
    one = list(env.items(rem).values())[0]
    mailbox.fail_with = MailError("mail_send_failed")
    r = _mark(env, rem, [one])
    assert r.status_code == 200 and r.json()["done"] == [one] and r.json()["review_notice"]["sent"] is False
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()["counts"]["under_review"] == 1
    assert any(l["type"] == "review" and not l["ok"] for l in env.db.reminder_notice_log.docs)


def test_BE77_nothing_is_sent_when_nothing_was_marked_or_nobody_reviews(env, mailbox):
    rem = env.make()
    one = list(env.items(rem).values())[0]
    assert _mark(env, rem, [one]).status_code == 200 and len(_reviews(mailbox)) == 1
    assert _mark(env, rem, [one]).status_code == 409 and len(_reviews(mailbox)) == 1          # ya no se puede marcar: sin correo
    rem2 = env.make(mdv_ids=[env.mdvs[3]])
    for u in env.db.users.docs:                                                                # nadie conserva rol en recordatorios
        u["access"] = [a for a in u["access"] if a["platform_id"] != "recordatorios"]
    r = _mark(env, rem2, [list(env.items(rem2).values())[0]])
    assert r.json()["review_notice"] == {"sent": False, "recipients": 0} and len(_reviews(mailbox)) == 1
