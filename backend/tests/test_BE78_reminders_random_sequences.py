"""BE78 — Secuencias aleatorias contra invariantes (ADR-022): crear, marcar, rechazar, aprobar, reabrir, editar, cancelar,
«enviar ahora», reintentar el aviso, el job diario y correos que fallan, en cualquier orden. Con semilla fija: si algo
se rompe, el mismo número de semilla lo reproduce. Ninguna operación puede dar 5xx y, pase lo que pase, se cumple:

  I1  un MdV nunca está retenido por dos entregas a la vez;
  I2  el conteo de la lectura suma lo que hay y el estado derivado es coherente con las entregas;
  I3  cada correo que salió quedó en la bitácora una vez (y los que fallaron, como fallidos);
  I4  el job envía a lo más un aviso por recordatorio y día, solo en día hábil, nunca a un cancelado ni sin nada
      abierto, y el primer aviso sale una sola vez;
  I6  un «enviar ahora» exitoso antes de la primera fecha ya es el primer aviso (R44);
  I5  nada vuelve a estado «pendiente» sin pasar por una transición declarada (el historial lo prueba).
"""
import random
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from app.mail.mail_service import MailError
from app.reminders import reminders_controller, reminders_service as svc
from tests.conftest import run
from tests.test_BE73_reminders_api import P
from tests.test_BE74_reminders_notices import at, env  # noqa: F401  (fixture `env`)

START = date(2026, 11, 20)
HOLDING = {"pending", "under_review", "rejected", "approved"}
LEGAL = {("pending", "under_review"), ("under_review", "approved"), ("under_review", "rejected"), ("rejected", "under_review"),
         ("approved", "under_review"), ("pending", "cancelled"), ("under_review", "cancelled"), ("rejected", "cancelled"),
         ("cancelled", "pending"), ("approved", "cancelled")}


def _iso(d):
    return d.isoformat()


class Sim:
    def __init__(self, env, mailbox, rnd):
        self.env, self.mb, self.rnd, self.day = env, mailbox, rnd, START
        self.job_firsts: dict = {}

    # ------------------------------------------------------------ utilidades
    def reminders(self):
        return list(self.env.db.reminders.docs)

    def pick(self):
        docs = self.reminders()
        return str(self.rnd.choice(docs)["_id"]) if docs else None

    def deliveries(self, rid, *statuses):
        return [str(d["_id"]) for d in self.env.db.reminder_deliveries.docs
                if d["reminder_id"] == rid and (not statuses or d["status"] in statuses)]

    def call(self, method, url, who, **kw):
        r = getattr(self.env.c, method)(url, headers=self.env.h[who], **kw)
        mail_down = r.status_code == 502 and r.json()["detail"]["code"] == "mail_failed"       # fallo de correo: es el diseño
        assert r.status_code < 500 or mail_down, (method, url, r.status_code, r.text)
        return r

    def flaky(self):
        self.mb.fail_with = MailError("mail_send_failed") if self.rnd.random() < 0.2 else None

    # ------------------------------------------------------------ operaciones
    def op_create(self):
        e, rnd = self.env, self.rnd
        first = self.day + timedelta(days=rnd.randint(1, 6))
        second, due = first + timedelta(days=rnd.randint(2, 8)), first + timedelta(days=rnd.randint(9, 25))
        ind = rnd.choice([e.ind, str(e.other_ind["_id"])])
        mdvs = e.mdvs if ind == e.ind else [m["id"] for m in e.other_ind["mdvs"]]
        body = e.body(indicator_id=ind, mdv_ids=rnd.sample(mdvs, rnd.randint(1, len(mdvs))), first_on=_iso(first),
                      second_on=_iso(second), due_on=_iso(due), send_now=rnd.random() < 0.4)
        self.flaky()
        self.call("post", P, "editor", json=body)

    def op_mark(self):
        rid = self.pick()
        ids = self.deliveries(rid, "pending", "rejected") if rid else []
        if ids:
            self.flaky()
            self.call("post", f"{P}/{rid}/mark", "ana", json={"delivery_ids": self.rnd.sample(ids, self.rnd.randint(1, len(ids)))})

    def op_review(self):
        rid = self.pick()
        if not rid:
            return
        action = self.rnd.choice(["approve", "reject", "reopen"])
        src = {"approve": ("under_review",), "reject": ("under_review",), "reopen": ("approved", "rejected")}[action]
        ids = self.deliveries(rid, *src)
        if not ids:
            return
        body = {"delivery_ids": self.rnd.sample(ids, self.rnd.randint(1, len(ids)))}
        if action == "reject":
            body["observation"] = "Falta el anexo"
        self.flaky()
        self.call("post", f"{P}/{rid}/{action}", "editor", json=body)

    def op_edit(self):
        rid = self.pick()
        if not rid:
            return
        rnd, doc = self.rnd, next(d for d in self.env.db.reminders.docs if str(d["_id"]) == rid)
        body = {}
        if rnd.random() < 0.5:
            body["note"] = rnd.choice(["", "Revisar anexo", "x" * 50])
        if rnd.random() < 0.4:
            body["to"] = rnd.choice([["ana@slepllanquihue.cl"], ["ana@slepllanquihue.cl", "jefa@slepllanquihue.cl"], []])
        if rnd.random() < 0.4:
            first = self.day + timedelta(days=rnd.randint(0, 5))
            body.update(first_on=_iso(first), second_on=_iso(first + timedelta(days=rnd.randint(1, 8))),
                        due_on=_iso(first + timedelta(days=rnd.randint(9, 25))))
        if rnd.random() < 0.5:
            ind = next(i for i in self.env.db.reminder_indicators.docs if str(i["_id"]) == doc["indicator_id"])
            all_ids = [m["id"] for m in ind["mdvs"]]
            body["mdv_ids"] = rnd.sample(all_ids, rnd.randint(1, len(all_ids)))
        if body:
            self.call("patch", f"{P}/{rid}", "editor", json=body)

    def op_cancel(self):
        rid = self.pick()
        if rid and self.rnd.random() < 0.3:
            self.call("post", f"{P}/{rid}/cancel", "editor")

    def op_send_now(self):
        rid = self.pick()
        if rid:
            self.flaky()
            self.call("post", f"{P}/{rid}/send-now", "editor")

    def op_retry(self):
        rid = self.pick()
        if rid:
            self.flaky()
            self.call("post", f"{P}/{rid}/retry-rejection-notice", "editor")

    def op_job(self):
        self.day += timedelta(days=self.rnd.choice([1, 1, 1, 2, 3]))
        self.flaky()
        hol = run(svc.holidays_set())
        open_before = {str(d["_id"]): any(x["reminder_id"] == str(d["_id"]) and x["status"] in ("pending", "rejected")
                                          for x in self.env.db.reminder_deliveries.docs) for d in self.reminders()}
        cancelled = {str(d["_id"]): bool(d.get("cancelled_at")) for d in self.reminders()}
        summary = run(svc.run_daily(at(_iso(self.day))))
        seen = set()
        for s in summary["sent"]:
            rid = s["reminder_id"]
            assert rid not in seen, ("dos avisos del job el mismo día", rid, self.day)                      # I4
            seen.add(rid)
            assert summary["business_day"] and self.day.weekday() < 5 and self.day not in hol              # I4
            assert not cancelled[rid] and open_before[rid], ("avisó a uno cancelado o sin nada abierto", rid)   # I4
            if s["type"] == "first":
                doc = next(d for d in self.reminders() if str(d["_id"]) == rid)
                early = [x for x in self.env.db.reminder_notice_log.docs if x["reminder_id"] == rid and x["ok"]
                         and x["type"] == "manual" and x["error"] == "" and x["on"] < doc["first_on"]]
                assert not early, ("el primer aviso salió aunque un «enviar ahora» ya lo cumplió (R44)", rid)    # I6
                assert rid not in self.job_firsts, ("el primer aviso salió dos veces", rid)                 # I4
                self.job_firsts[rid] = self.day

    # ------------------------------------------------------------ invariantes
    def check(self):
        db = self.env.db
        held = {}
        for d in db.reminder_deliveries.docs:
            if d.get("holds") and d["status"] in HOLDING:
                held[d["mdv_id"]] = held.get(d["mdv_id"], 0) + 1
            for h in d.get("history", []):
                assert (h["from"], h["to"]) in LEGAL, ("transición no declarada", h)                       # I5
        assert all(n == 1 for n in held.values()), ("MdV retenido por dos entregas", held)                  # I1
        for doc in db.reminders.docs:
            r = self.call("get", f"{P}/{doc['_id']}", "editor")
            body = r.json()
            live = [d for d in db.reminder_deliveries.docs if d["reminder_id"] == str(doc["_id"]) and d["status"] != "cancelled"]
            live_counts = {k: v for k, v in body["counts"].items() if k != "cancelled"}
            assert sum(live_counts.values()) == len(live), ("el conteo no suma", body["counts"], len(live))   # I2
            assert sum(body["counts"].values()) == len(doc["mdvs"])
            statuses = {d["status"] for d in live}
            if doc.get("cancelled_at") or not live:
                assert body["status"] == "cancelled"
            elif statuses & {"pending", "rejected"}:
                assert body["status"] in ("pending", "alert")
            else:
                assert body["status"] in ("review", "done")
        ok = [x for x in db.reminder_notice_log.docs if x["ok"]]
        assert len(ok) == len(self.mb.messages), ("correos y bitácora no cuadran", len(ok), len(self.mb.messages))   # I3


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_BE78_random_sequences_keep_the_invariants(env, mailbox, seed):
    rnd = random.Random(seed)
    sim = Sim(env, mailbox, rnd)
    ops = [(sim.op_create, 3), (sim.op_mark, 5), (sim.op_review, 5), (sim.op_edit, 4), (sim.op_cancel, 1),
           (sim.op_send_now, 2), (sim.op_retry, 1), (sim.op_job, 4)]
    fns = [f for f, w in ops for _ in range(w)]
    with patch.object(reminders_controller, "_now", lambda: at(_iso(sim.day))):
        sim.op_create()
        for step in range(120):
            fn = rnd.choice(fns)
            try:
                fn()
                sim.check()
            except AssertionError as exc:
                raise AssertionError(f"semilla {seed}, paso {step}, {fn.__name__}, día {sim.day}: {exc}") from exc
