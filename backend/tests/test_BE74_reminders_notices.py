"""BE74 — Correo, rechazo con aviso y job diario del módulo reminders (ADR-022, S4).

El buzón es el falso de `conftest` (ADR-012). El reloj del controlador se fija en el viernes 20/11/2026; el job se
llama con la hora que cada test necesita.
"""
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.mail.mail_service import MailError
from app.reminders import reminders_controller, reminders_seed
from app.reminders import reminders_service as svc
from tests.conftest import prepare_org, run
from tests.test_BE73_reminders_api import NOW, P, USERS, Env, code


@pytest.fixture
def env(fake_db):
    prepare_org(fake_db, *USERS)
    run(reminders_seed.apply(fake_db, run(reminders_seed.plan(fake_db, now=datetime(2026, 11, 19)))))
    from app.main import app
    with patch.object(reminders_controller, "_now", lambda: NOW):
        yield Env(TestClient(app, raise_server_exceptions=True), fake_db)


def at(day: str, hour: int = 12) -> datetime:
    """Instante de ese día (UTC; a las 12:00 UTC es la mañana en Santiago)."""
    y, m, d = map(int, day.split("-"))
    return datetime(y, m, d, hour, 0, tzinfo=timezone.utc)


def job(day: str) -> dict:
    return run(svc.run_daily(at(day)))


def sent(summary):
    return [(s["reminder_id"], s["type"]) for s in summary["sent"]]


# ============================================================ «enviar ahora» y el contenido del correo

def test_BE74_send_now_goes_to_all_recipients_with_the_template_content(env, mailbox):
    rem = env.make(to=["ana@slepllanquihue.cl", "b@slepllanquihue.cl"], cc=["jefa@slepllanquihue.cl"], note="Incluir <el anexo>")
    r = env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    assert r.status_code == 200 and r.json() == {"sent": True, "type": "manual", "recipients": 3}
    (m,) = mailbox.messages
    assert m["to"] == ["ana@slepllanquihue.cl", "b@slepllanquihue.cl"] and m["cc"] == ["jefa@slepllanquihue.cl"]
    assert m["subject"].startswith("CDC - Porcentaje de funcionarios que ingresan")             # `Instrumento - Indicador`
    for item in rem["items"]:
        assert item["text"] in m["html"] and item["text"] in m["text"]
    assert "Incluir &lt;el anexo&gt;" in m["html"] and "<el anexo>" not in m["html"]            # todo dato se escapa
    assert f"http://localhost:5173/recordatorios/{rem['id']}" in m["html"] + m["text"]            # botón Entregar, sin secreto
    assert "https://drive.google.com/drive/folders/abc" in m["html"] and "Estimados(as):" in m["text"]
    assert "quedan 19 días hábiles" in m["text"]                                                   # {plazo} calculado hoy
    log = env.db.reminder_notice_log.docs
    assert [(d["type"], d["ok"], d["recipients"]) for d in log] == [("manual", True, 3)]
    assert env.db.reminders.docs[0]["last_notice_on"] == "2026-11-20"


def test_BE74_send_now_lists_only_what_is_still_open_and_shows_rejection_comments(env, mailbox):
    rem = env.make()
    a, b, c = env.items(rem).values()
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [a, b]}, headers=env.h["ana"])
    env.c.post(f"{P}/{rem['id']}/approve", json={"delivery_ids": [a]}, headers=env.h["editor"])
    env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": [b], "observation": "Falta la firma"}, headers=env.h["editor"])
    mailbox.messages.clear()
    env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    text = mailbox.messages[0]["text"]
    assert rem["items"][0]["text"] not in text                                                    # el aprobado no se lista
    assert rem["items"][1]["text"] in text and "Falta la firma" in text and rem["items"][2]["text"] in text


def test_BE74_R14_send_now_works_twice_a_day_and_counts_as_the_days_notice(env, mailbox):
    rem = env.make()
    assert env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"]).status_code == 200
    assert env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"]).status_code == 200   # la excepción: otra vez hoy
    assert len(mailbox.messages) == 2
    assert job("2026-11-20")["sent"] == []                                                       # y el programado de hoy ya no sale


def test_BE74_send_now_errors_and_permissions(env, mailbox):
    rem = env.make()
    ids = list(env.items(rem).values())
    assert env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["viewer"]).status_code == 403
    assert env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["ana"]).status_code == 403
    assert env.c.post(f"{P}/6600000000000000000000ff/send-now", headers=env.h["editor"]).status_code == 404
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids}, headers=env.h["ana"])
    mailbox.messages.clear()                                                                     # aviso a revisores (R45)
    r = env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    assert r.status_code == 409 and code(r) == "nothing_to_send"                                  # todo en revisión: nada que recordar
    env.c.post(f"{P}/{rem['id']}/cancel", headers=env.h["editor"])
    assert code(env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])) == "reminder_cancelled"
    assert mailbox.messages == []


def test_BE74_failed_send_returns_the_reservation_and_is_logged(env, mailbox):
    rem = env.make()
    mailbox.fail_with = MailError("mail_timeout")
    r = env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    assert r.status_code == 502 and code(r) == "mail_failed" and r.json()["detail"]["detail"] == "mail_timeout"
    assert env.db.reminders.docs[0]["last_notice_on"] is None                                    # el día no quedó consumido
    assert [(d["ok"], d["error"]) for d in env.db.reminder_notice_log.docs] == [(False, "mail_timeout")]
    mailbox.fail_with = None
    assert env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"]).status_code == 200


def test_BE74_inactive_template_keeps_sending_for_reminders_that_already_use_it(env, mailbox):
    rem = env.make()
    other = env.c.post(f"{P}/templates", json={"kind": "aviso", "name": "Otra", "subject": "Otro asunto {indicador}",
                                               "blocks": [{"type": "medios"}, {"type": "boton", "value": "Ir"}], "default": True},
                       headers=env.h["admin"]).json()["template"]
    env.c.put(f"{P}/templates/{env.template}", json={"kind": "aviso", "name": "Estándar", "subject": "{instrumento} - {indicador}",
                                                     "blocks": [{"type": "medios"}, {"type": "boton", "value": "Ir"}], "active": False,
                                                     "default": False}, headers=env.h["admin"])
    assert other["default"] is True
    env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    assert mailbox.messages[0]["subject"].startswith("CDC - ")                                   # sigue con su plantilla aunque esté inactiva


# ============================================================ crear y enviar ahora

def test_BE74_create_and_send_now_sends_the_first_mail_and_counts_as_todays(env, mailbox):
    r = env.create(send_now=True)
    assert r.status_code == 201 and r.json()["notice"] == {"sent": True, "type": "manual", "recipients": 2}
    assert len(mailbox.messages) == 1 and job("2026-11-20")["sent"] == []
    no = env.create(mdv_ids=[env.mdvs[3]])
    assert "notice" not in no.json()                                                              # sin la opción no hay correo
    assert len(mailbox.messages) == 1


def test_BE74_create_and_send_now_still_creates_when_the_mail_fails(env, mailbox):
    mailbox.fail_with = MailError("mail_send_failed")
    r = env.create(send_now=True)
    assert r.status_code == 201 and r.json()["notice"]["sent"] is False and r.json()["notice"]["code"] == "mail_failed"
    assert len(env.db.reminders.docs) == 1
    assert env.create(first_on="2026-11-20", mdv_ids=[env.mdvs[3]], send_now=True).status_code == 422                    # la primera fecha sigue siendo posterior a hoy


# ============================================================ rechazo con aviso a todos

def _marked(env, mailbox, n=2):
    rem = env.make(mdv_ids=env.mdvs[:n], to=["ana@slepllanquihue.cl", "b@slepllanquihue.cl"], cc=["jefa@slepllanquihue.cl"])
    ids = list(env.items(rem).values())
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids}, headers=env.h["ana"])
    mailbox.messages.clear()                                                  # el aviso a revisores (R45) no es lo que se prueba aquí
    return rem, ids


def test_BE74_reject_emails_every_recipient_with_the_comment_and_the_rejected_items(env, mailbox):
    rem, ids = _marked(env, mailbox)
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": [ids[1]], "observation": " Falta la <firma> "}, headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["done"] == [ids[1]] and r.json()["notice"] == {"sent": 1, "failed": []}
    (m,) = mailbox.messages
    assert m["to"] == ["ana@slepllanquihue.cl", "b@slepllanquihue.cl"] and m["cc"] == ["jefa@slepllanquihue.cl"]   # a todos
    assert m["subject"].startswith("Entrega rechazada: ")
    assert "Falta la &lt;firma&gt;" in m["html"] and "<firma>" not in m["html"]
    assert rem["items"][1]["text"] in m["text"] and rem["items"][0]["text"] not in m["text"]         # solo lo rechazado
    assert "Corregir y entregar" in m["html"] and f"/recordatorios/{rem['id']}" in m["text"]
    assert m["text"].count("Falta la <firma>") == 1                                                  # la observación sale una vez
    assert env.db.reminder_deliveries.docs[1]["notified"] is True


def test_BE74_reject_batch_with_one_comment_sends_one_mail(env, mailbox):
    rem, ids = _marked(env, mailbox)
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Versión desactualizada"}, headers=env.h["editor"])
    assert r.json()["notice"]["sent"] == 1 and len(mailbox.messages) == 1
    assert all(t in mailbox.messages[0]["text"] for t in (rem["items"][0]["text"], rem["items"][1]["text"]))


def test_BE74_rejection_is_saved_when_the_mail_fails_and_can_be_retried(env, mailbox):
    rem, ids = _marked(env, mailbox, 1)
    mailbox.fail_with = MailError("mail_timeout")
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta la firma"}, headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["done"] == ids                                        # el rechazo quedó guardado
    assert r.json()["notice"] == {"sent": 0, "failed": [{"code": "mail_timeout", "delivery_ids": ids}]}
    view = env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()
    assert view["items"][0]["status"] == "rejected" and view["items"][0]["observation"] == "Falta la firma"
    mailbox.fail_with = None
    retry = env.c.post(f"{P}/{rem['id']}/retry-rejection-notice", headers=env.h["editor"])
    assert retry.status_code == 200 and retry.json() == {"sent": 1, "failed": []} and len(mailbox.messages) == 1
    assert env.c.post(f"{P}/{rem['id']}/retry-rejection-notice", headers=env.h["editor"]).json() == {"sent": 0, "failed": []}   # ya salió
    assert env.c.post(f"{P}/{rem['id']}/retry-rejection-notice", headers=env.h["viewer"]).status_code == 403


def test_BE74_rejected_again_after_a_correction_notifies_again(env, mailbox):
    rem, ids = _marked(env, mailbox, 1)
    env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Primera vez"}, headers=env.h["editor"])
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids}, headers=env.h["ana"])
    mailbox.messages[:] = [m for m in mailbox.messages if not m["subject"].startswith("Entrega por revisar")]   # R45
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Segunda vez"}, headers=env.h["editor"])
    assert r.json()["notice"]["sent"] == 1 and len(mailbox.messages) == 2 and "Segunda vez" in mailbox.messages[1]["text"]


def test_BE74_reject_template_must_be_a_rejection_template_and_validates_before_changing_anything(env, mailbox):
    rem, ids = _marked(env, mailbox, 1)
    bad = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta firma", "template_id": env.template},
                     headers=env.h["editor"])
    assert bad.status_code == 422 and code(bad) == "template_not_found"
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()["items"][0]["status"] == "under_review"
    brief = env.c.post(f"{P}/templates", json={"kind": "rechazo", "name": "Breve", "subject": "Rechazo: {indicador}",
                                               "blocks": [{"type": "medios"}, {"type": "nota"}, {"type": "boton", "value": "Corregir"}]},
                       headers=env.h["admin"]).json()["template"]
    ok = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": "Falta firma", "template_id": brief["id"]},
                    headers=env.h["editor"])
    assert ok.status_code == 200 and mailbox.messages[0]["subject"].startswith("Rechazo: ")


def test_BE74_reject_without_comment_sends_nothing_and_changes_nothing(env, mailbox):
    rem, ids = _marked(env, mailbox, 1)
    r = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": ids, "observation": " "}, headers=env.h["editor"])
    assert r.status_code == 422 and mailbox.messages == []


# ============================================================ job diario

def _calendar_reminder(env, **kw):
    return env.make(**kw)


def test_BE74_R13_daily_job_sends_each_notice_on_its_day_and_never_twice(env, mailbox):
    rem = _calendar_reminder(env)                                         # primero 23/11, segundo 3/12, límite 18/12
    rid = rem["id"]
    assert job("2026-11-21")["sent"] == [] and job("2026-11-22")["sent"] == []        # sábado y domingo (y antes de la fecha)
    first = job("2026-11-23")
    assert sent(first) == [(rid, "first")] and first["considered"] == 1 and len(mailbox.messages) == 1
    again = job("2026-11-23")                                                          # el cron corrió dos veces
    assert again["sent"] == [] and len(mailbox.messages) == 1
    assert job("2026-11-24")["sent"] == []
    assert sent(job("2026-12-03")) == [(rid, "second")]
    assert job("2026-12-11")["sent"] == []
    assert sent(job("2026-12-14")) == [(rid, "final")]                                 # ventana final: 14 al 18
    assert "quedan 4 días hábiles" in mailbox.messages[-1]["text"]                     # {dias_habiles} cambia en cada envío
    assert sent(job("2026-12-18")) == [(rid, "final")] and "vence hoy" in mailbox.messages[-1]["text"]
    assert job("2026-12-19")["sent"] == [] and job("2026-12-25")["sent"] == []        # sábado y feriado
    assert sent(job("2026-12-21")) == [(rid, "overdue")]                               # vencido: sigue avisando
    assert "venció hace 1 día hábil" in mailbox.messages[-1]["text"]                   # 18/12 → 21/12: pasó un día hábil
    assert len(mailbox.messages) == 5


def test_BE74_job_reports_business_day_and_skips_holidays(env, mailbox):
    _calendar_reminder(env, first_on="2026-12-01", second_on="2026-12-03")
    h = job("2026-12-08")                                                              # feriado
    assert h["business_day"] is False and h["sent"] == [] and mailbox.messages == []
    assert job("2026-12-01")["business_day"] is True


def test_BE74_R13_second_notice_inside_the_final_window_goes_out_as_urgent(env, mailbox):
    rem = _calendar_reminder(env, second_on="2026-12-16")
    assert sent(job("2026-12-16")) == [(rem["id"], "final")]


def test_BE74_R44_send_now_before_the_first_date_is_the_first_notice(env, mailbox):
    rem = _calendar_reminder(env)                                                       # primero 23/11, segundo 3/12
    env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])                    # 20/11, antes del primero
    assert len(mailbox.messages) == 1
    assert job("2026-11-23")["sent"] == [] and len(mailbox.messages) == 1               # el primero ya salió: no se repite
    assert env.db.reminders.docs[0]["first_sent"] is True
    assert sent(job("2026-12-03")) == [(rem["id"], "second")]                           # el segundo no cambia


def test_BE74_R44_create_and_send_now_does_not_send_the_first_again_on_its_date(env, mailbox):
    r = env.create(send_now=True)                                                       # hoy 20/11; primero 23/11
    assert r.status_code == 201 and len(mailbox.messages) == 1
    assert job("2026-11-23")["sent"] == [] and len(mailbox.messages) == 1


def test_BE74_R44_a_failed_send_now_does_not_consume_the_first_notice(env, mailbox):
    mailbox.fail_with = MailError("mail_send_failed")
    env.create(send_now=True)
    assert env.db.reminders.docs[0]["first_sent"] is False
    mailbox.fail_with = None
    assert [t for _, t in sent(job("2026-11-23"))] == ["first"]


def test_BE74_R14_send_now_between_first_and_second_does_not_replace_the_second(env, mailbox):
    rem = _calendar_reminder(env)
    assert sent(job("2026-11-23")) == [(rem["id"], "first")]
    with patch.object(reminders_controller, "_now", lambda: at("2026-11-27")):
        env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])               # entre el primero y el segundo
    assert sent(job("2026-12-03")) == [(rem["id"], "second")]                          # el segundo sale igual en su fecha


def test_BE74_R14_the_reminder_tells_whether_a_notice_already_went_out_today(env, mailbox):
    rem = env.make()
    get = lambda: env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()["notice_today"]
    assert get() is False
    env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])
    assert get() is True                                                                  # la pantalla pide confirmar otro envío


def test_BE74_R14_send_now_on_the_day_of_a_notice_takes_that_days_slot(env, mailbox):
    """Un solo correo por día: si «enviar ahora» sale el mismo día que toca el segundo aviso, ese correo ES el del día
    (mismo contenido) y el job no manda otro; el siguiente es el de la ventana final."""
    rem = _calendar_reminder(env)
    assert sent(job("2026-11-23")) == [(rem["id"], "first")]
    with patch.object(reminders_controller, "_now", lambda: at("2026-12-03")):
        env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])               # el día del segundo, antes del job
    assert sent(job("2026-12-03")) == []                                               # no hay segundo aparte
    assert [t for _, t in sent(job("2026-12-04"))] != ["second"]


def test_BE74_job_sends_nothing_for_cancelled_in_review_or_not_yet_started(env, mailbox):
    cancelled = _calendar_reminder(env, mdv_ids=[env.mdvs[0]])
    env.c.post(f"{P}/{cancelled['id']}/cancel", headers=env.h["editor"])
    review = _calendar_reminder(env, mdv_ids=[env.mdvs[1]])
    env.c.post(f"{P}/{review['id']}/mark", json={"delivery_ids": list(env.items(review).values())}, headers=env.h["ana"])
    mailbox.messages.clear()                                                         # aviso a revisores (R45)
    future = _calendar_reminder(env, mdv_ids=[env.mdvs[2]], first_on="2026-12-01", second_on="2026-12-03")
    s = job("2026-11-23")
    assert s["sent"] == [] and s["considered"] == 1 and mailbox.messages == []          # ni el cancelado ni el que aún no empieza se consideran


def test_BE74_job_failure_does_not_consume_the_day_nor_stop_other_reminders(env, mailbox):
    one = _calendar_reminder(env, mdv_ids=[env.mdvs[0]])
    two = _calendar_reminder(env, mdv_ids=[env.mdvs[1]], to=["otra.persona@slepllanquihue.cl"], cc=[])
    real_send = mailbox.send
    calls = {"n": 0}

    async def flaky(to, subject, html, text, cc=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise MailError("mail_timeout")
        await real_send(to, subject, html, text, cc)
    with patch("app.mail.mail_service.mail_service.send", flaky):
        s = job("2026-11-23")
    assert [f["code"] for f in s["failed"]] == ["mail_failed"] and len(s["sent"]) == 1         # uno falló, el otro salió
    failed_id = s["failed"][0]["reminder_id"]
    assert next(d for d in env.db.reminders.docs if str(d["_id"]) == failed_id)["last_notice_on"] is None
    retry = job("2026-11-23")                                                                  # el cron reintenta y ahora sale
    assert sent(retry) == [(failed_id, "first")] and len(mailbox.messages) == 2


def test_BE74_job_uses_the_santiago_date_not_utc(env, mailbox):
    _calendar_reminder(env)
    # 02:00 UTC del martes 24/11 son las 23:00 del lunes 23/11 en Santiago (UTC-3): todavía es el primer aviso
    s = run(svc.run_daily(datetime(2026, 11, 24, 2, 0, tzinfo=timezone.utc)))
    assert s["date"] == "2026-11-23" and [x["type"] for x in s["sent"]] == ["first"]


# ============================================================ permisos de las rutas nuevas

@pytest.mark.parametrize("method,path,roles", [
    ("POST", f"{P}/6600000000000000000000ff/send-now", {"admin", "editor"}),
    ("POST", f"{P}/6600000000000000000000ff/retry-rejection-notice", {"admin", "editor"}),
])
def test_BE74_new_routes_need_editor_or_admin(env, method, path, roles):
    for who, role in (("admin", "admin"), ("editor", "editor"), ("viewer", "viewer"), ("ana", None)):
        r = env.c.request(method, path, headers=env.h[who])
        assert (r.status_code not in (401, 403)) == (role in roles)
    assert env.c.request(method, path).status_code == 401


def test_BE74_the_reminder_view_tells_which_calendar_notices_already_went_out(env, mailbox):
    rem = _calendar_reminder(env)                                                         # primero 23/11, segundo 3/12, límite 18/12
    get = lambda: env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()
    assert get()["sent"] == {"first": None, "second": None, "final": 0, "overdue": 0}
    assert get()["final_from"] == "2026-12-14"                                            # 5 días hábiles hasta el 18 (el 8/12 es feriado)
    job("2026-11-23")
    job("2026-12-03")
    job("2026-12-14")
    assert get()["sent"] == {"first": "2026-11-23", "second": "2026-12-03", "final": 1, "overdue": 0}


def test_BE74_a_send_now_before_the_first_date_shows_as_the_first_notice_in_the_view(env, mailbox):
    rem = _calendar_reminder(env)
    env.c.post(f"{P}/{rem['id']}/send-now", headers=env.h["editor"])                      # 20/11, antes del primero
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()["sent"]["first"] == "2026-11-20"
