"""BE73 — API del módulo reminders (ADR-022, S3): accesos, visibilidad y flujos.

Con la base simulada y el reloj fijado en el viernes 20/11/2026 (hora de Santiago: 09:00).
"""
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.reminders import reminders_controller, reminders_seed
from tests.conftest import _user, bearer_for, prepare_org, run

P = "/api/v1/reminders"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
FIRST, SECOND, DUE = "2026-11-23", "2026-12-03", "2026-12-18"
DRIVE = "https://drive.google.com/drive/folders/abc"

REM_ADMIN = _user("6600000000000000000000d1", "rem.admin@slepllanquihue.cl", "Rem", "Admin", [("recordatorios", "admin")])
REM_EDITOR = _user("6600000000000000000000d2", "rem.editor@slepllanquihue.cl", "Rem", "Editor", [("recordatorios", "editor")])
REM_VIEWER = _user("6600000000000000000000d3", "rem.viewer@slepllanquihue.cl", "Rem", "Viewer", [("recordatorios", "viewer")])
RECIPIENT = _user("6600000000000000000000d4", "ana@slepllanquihue.cl", "Ana", "Destinataria", [("datos", "viewer")])
RECIPIENT_CC = _user("6600000000000000000000d5", "jefa@slepllanquihue.cl", "Jefa", "Copia", [])
STRANGER = _user("6600000000000000000000d6", "otra@slepllanquihue.cl", "Otra", "Persona", [("datos", "editor")])
# Es destinataria a la vez que editora: puede marcar y aprobar lo que ella misma marcó (decisión del 2026-11-19)
BOTH = _user("6600000000000000000000d7", "doble@slepllanquihue.cl", "Doble", "Rol", [("recordatorios", "editor")])
USERS = (REM_ADMIN, REM_EDITOR, REM_VIEWER, RECIPIENT, RECIPIENT_CC, STRANGER, BOTH)


class Env:
    def __init__(self, client, db):
        self.c, self.db = client, db
        self.h = {k: bearer_for(u) for k, u in (("admin", REM_ADMIN), ("editor", REM_EDITOR), ("viewer", REM_VIEWER),
                                                ("ana", RECIPIENT), ("jefa", RECIPIENT_CC), ("other", STRANGER), ("both", BOTH))}
        ind = next(i for i in db.reminder_indicators.docs if i["legacy_id"] == 2)       # Inducción: 4 MdV, equipo gestion-de-personas
        self.ind, self.team = str(ind["_id"]), "gestion-de-personas"
        self.mdvs = [m["id"] for m in ind["mdvs"]]
        self.template = str(next(t for t in db.reminder_templates.docs if t["kind"] == "aviso")["_id"])
        self.reject_template = str(next(t for t in db.reminder_templates.docs if t["kind"] == "rechazo")["_id"])
        self.other_ind = next(i for i in db.reminder_indicators.docs if i["legacy_id"] == 3)   # otro indicador del mismo equipo

    def body(self, **kw):
        base = {"teams": [self.team], "indicator_id": self.ind, "mdv_ids": self.mdvs[:3], "to": ["ana@slepllanquihue.cl"],
                "cc": ["jefa@slepllanquihue.cl"], "first_on": FIRST, "second_on": SECOND, "due_on": DUE, "drive_url": DRIVE,
                "template_id": self.template, "note": ""}
        base.update(kw)
        return base

    def create(self, who="editor", **kw):
        return self.c.post(P, json=self.body(**kw), headers=self.h[who])

    def make(self, **kw):
        r = self.create(**kw)
        assert r.status_code == 201, r.text
        return r.json()["reminder"]

    def items(self, rem):
        return {i["mdv_id"]: i["delivery_id"] for i in rem["items"]}


@pytest.fixture
def env(fake_db):
    prepare_org(fake_db, *USERS)
    run(reminders_seed.apply(fake_db, run(reminders_seed.plan(fake_db, now=datetime(2026, 11, 19)))))
    from app.main import app
    with patch.object(reminders_controller, "_now", lambda: NOW):
        yield Env(TestClient(app, raise_server_exceptions=True), fake_db)


def code(r):
    return r.json()["detail"]["code"]


# ============================================================ contexto y matriz de accesos

def test_BE73_context_reports_role_and_actions(env):
    viewer = env.c.get(f"{P}/context", headers=env.h["viewer"]).json()
    assert viewer["role"] == "viewer" and viewer["actions"] == ["view_panel"] and "slepllanquihue.cl" in viewer["email_domains"]
    assert "manage_templates" in env.c.get(f"{P}/context", headers=env.h["admin"]).json()["actions"]
    assert "manage_templates" not in env.c.get(f"{P}/context", headers=env.h["editor"]).json()["actions"]
    assert env.c.get(f"{P}/context", headers=env.h["ana"]).json() == {"role": None, "actions": [], "email_domains": []}      # sin concesión
    assert env.c.get(f"{P}/context").status_code == 401


# (método, ruta, quién puede entrar con su rol). `_` = cualquier sesión (la regla la aplica el correo).
RBAC = [
    ("GET", f"{P}", {"admin", "editor", "viewer"}),
    ("GET", f"{P}/catalog/summary", {"admin", "editor", "viewer"}),
    ("GET", f"{P}/holidays", {"admin", "editor", "viewer"}),
    ("GET", f"{P}/catalog/indicators?teams=daf", {"admin", "editor"}),
    ("GET", f"{P}/directory?q=a", {"admin", "editor"}),
    ("GET", f"{P}/groups", {"admin", "editor"}),
    ("GET", f"{P}/templates", {"admin", "editor"}),
    ("POST", f"{P}", {"admin", "editor"}),
    ("PATCH", f"{P}/6600000000000000000000ff", {"admin", "editor"}),
    ("POST", f"{P}/6600000000000000000000ff/cancel", {"admin", "editor"}),
    ("POST", f"{P}/6600000000000000000000ff/approve", {"admin", "editor"}),
    ("POST", f"{P}/6600000000000000000000ff/reopen", {"admin", "editor"}),
    ("POST", f"{P}/6600000000000000000000ff/reject", {"admin", "editor"}),
    ("POST", f"{P}/groups", {"admin", "editor"}),
    ("DELETE", f"{P}/groups/6600000000000000000000ff", {"admin", "editor"}),
    ("GET", f"{P}/6600000000000000000000ff/notices", {"admin"}),
    ("POST", f"{P}/templates", {"admin"}),
    ("PUT", f"{P}/templates/6600000000000000000000ff", {"admin"}),
    ("PATCH", f"{P}/indicators/6600000000000000000000ff", {"admin"}),
    ("PATCH", f"{P}/indicators/6600000000000000000000ff/mdvs/x", {"admin"}),
    ("POST", f"{P}/holidays", {"admin"}),
    ("DELETE", f"{P}/holidays/2026-01-01", {"admin"}),
]


@pytest.mark.parametrize("method,path,roles", RBAC)
def test_BE73_role_matrix_for_every_role_route(env, method, path, roles):
    """Con rol permitido la respuesta nunca es 401/403; sin él (o sin concesión) es 403; sin sesión, 401."""
    for who, role in (("admin", "admin"), ("editor", "editor"), ("viewer", "viewer"), ("ana", None), ("other", None)):
        r = env.c.request(method, path, json={}, headers=env.h[who])
        assert (r.status_code not in (401, 403)) == (role in roles), f"{method} {path} como {who}: {r.status_code}"
    assert env.c.request(method, path, json={}).status_code == 401


def test_BE73_any_session_routes_do_not_need_a_role(env):
    for who in ("ana", "other", "viewer"):
        assert env.c.get(f"{P}/mine", headers=env.h[who]).status_code == 200
    assert env.c.get(f"{P}/mine").status_code == 401


# ============================================================ crear

def test_BE73_create_returns_reminder_with_pending_items_and_copied_text(env):
    rem = env.make(note=" Incluir el anexo ")
    assert rem["status"] == "pending" and rem["days_left"] == 19 and rem["instrument"] == "CDC"
    assert [i["status"] for i in rem["items"]] == ["pending"] * 3 and rem["note"] == "Incluir el anexo"
    assert rem["teams"] == [{"slug": "gestion-de-personas", "name": "Gestión de personas"}]
    assert rem["indicator_name"].startswith("Porcentaje de funcionarios que ingresan")


def test_BE73_create_warns_without_blocking_for_other_domain_and_group_alias(env):
    r = env.create(to=["ana@slepllanquihue.cl", "x@proveedor.cl"], cc=["convenios@slepllanquihue.cl"])
    assert r.status_code == 201
    assert {(w["code"], w["email"]) for w in r.json()["warnings"]} == {("external_domain", "x@proveedor.cl"),
                                                                       ("group_alias", "convenios@slepllanquihue.cl")}


def test_BE73_create_remembers_new_domain_emails_in_the_directory_but_not_external_ones(env):
    env.make(to=["nueva.persona@slepllanquihue.cl", "ext@proveedor.cl"], cc=[])
    emails = {d["email"] for d in env.db.reminder_directory.docs}
    assert "nueva.persona@slepllanquihue.cl" in emails and "ext@proveedor.cl" not in emails


@pytest.mark.parametrize("kw,status,err", [
    ({"first_on": "2026-11-20"}, 422, "first_not_after_today"),                     # hoy no
    ({"first_on": "2026-11-21"}, 422, "first_not_business_day"),                    # sábado
    ({"second_on": "2026-12-08"}, 422, "second_not_business_day"),                  # feriado
    ({"due_on": "2026-12-02"}, 422, "due_before_second"),
    ({"mdv_ids": []}, 422, "mdv_required"),
    ({"to": []}, 422, "recipients_required"),
    ({"to": ["no-es-correo"]}, 422, "invalid_email"),
    ({"drive_url": "https://otro.cl/x"}, 422, "invalid_drive_url"),
    ({"note": "x" * 301}, 422, "note_too_long"),
    ({"teams": ["daf"]}, 422, "indicator_not_in_teams"),
    ({"teams": []}, 422, "team_required"),
    ({"indicator_id": "6600000000000000000000ff"}, 404, "indicator_not_found"),
])
def test_BE73_create_validation_errors_carry_a_stable_code(env, kw, status, err):
    r = env.create(**kw)
    assert r.status_code == status and code(r) == err


def test_BE73_create_rejects_wrong_kind_or_unknown_template_and_bad_payload(env):
    assert code(env.create(template_id=env.reject_template)) == "template_not_found"
    assert code(env.create(template_id="6600000000000000000000ff")) == "template_not_found"
    assert env.c.post(P, json={**env.body(), "extra": 1}, headers=env.h["editor"]).status_code == 422
    assert env.c.post(P, json=env.body(first_on="23/11/2026"), headers=env.h["editor"]).status_code == 422
    assert env.create("viewer").status_code == 403 and env.create("ana").status_code == 403


def test_BE73_R08_mdv_in_an_active_reminder_cannot_be_requested_again(env):
    env.make(mdv_ids=env.mdvs[:2])
    r = env.create(mdv_ids=[env.mdvs[1], env.mdvs[2]])
    assert r.status_code == 409 and code(r) == "mdv_taken"
    assert len(env.db.reminders.docs) == 1


def test_BE73_catalog_flags_covered_mdvs_for_the_form(env):
    env.make(mdv_ids=env.mdvs[:1])
    rows = env.c.get(f"{P}/catalog/indicators", params={"teams": ["gestion-de-personas"]}, headers=env.h["editor"]).json()
    row = next(r for r in rows if r["id"] == env.ind)
    assert [(m["id"] == env.mdvs[0], m["held"]) for m in row["mdvs"]][0] == (True, True)
    assert [m["held"] for m in row["mdvs"]] == [True, False, False, False]
    assert row["instrument"] == "CDC" and len(rows) == 14
    assert env.c.get(f"{P}/catalog/indicators", headers=env.h["editor"]).json() == []


# ============================================================ visibilidad

def test_BE73_recipient_sees_only_own_reminders_and_no_panel(env):
    rem = env.make()
    other = env.make(mdv_ids=[env.mdvs[3]], to=["otra.persona@slepllanquihue.cl"], cc=[])
    mine = env.c.get(f"{P}/mine", headers=env.h["ana"]).json()
    assert [r["id"] for r in mine] == [rem["id"]]
    assert [r["id"] for r in env.c.get(f"{P}/mine", headers=env.h["jefa"]).json()] == [rem["id"]]     # el CC también
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).status_code == 200
    assert env.c.get(f"{P}/{other['id']}", headers=env.h["ana"]).status_code == 404                  # no revela que existe
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["other"]).status_code == 404
    assert env.c.get(f"{P}", headers=env.h["ana"]).status_code == 403                                # sin panel


def test_BE73_viewer_sees_all_in_read_only_and_cannot_write(env):
    rem = env.make()
    assert [r["id"] for r in env.c.get(P, headers=env.h["viewer"]).json()] == [rem["id"]]
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["viewer"]).status_code == 200
    items = list(env.items(rem).values())
    for path, body in (("mark", {"delivery_ids": items[:1]}), ("approve", {"delivery_ids": items[:1]}),
                       ("cancel", None)):
        assert env.c.post(f"{P}/{rem['id']}/{path}", json=body, headers=env.h["viewer"]).status_code == 403


def test_BE73_list_filters_and_escapes_the_search_text(env):
    env.make()
    assert len(env.c.get(P, params={"team": "gestion-de-personas"}, headers=env.h["editor"]).json()) == 1
    assert env.c.get(P, params={"team": "daf"}, headers=env.h["editor"]).json() == []
    assert env.c.get(P, params={"instrument": "CDC", "status": "pending"}, headers=env.h["editor"]).json()
    assert env.c.get(P, params={"status": "done"}, headers=env.h["editor"]).json() == []
    assert len(env.c.get(P, params={"q": "inducción"}, headers=env.h["editor"]).json()) == 1
    assert env.c.get(P, params={"q": ".*"}, headers=env.h["editor"]).json() == []                    # D5: sin regex libre


# ============================================================ entregas

def test_BE73_recipient_marks_and_non_recipient_cannot(env):
    rem = env.make()
    d = env.items(rem)
    one = list(d.values())[0]
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [one]}, headers=env.h["ana"])
    assert r.status_code == 200 and r.json()["done"] == [one] and r.json()["failed"] == []
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()["counts"] == {"under_review": 1, "pending": 2}
    for who in ("other", "editor", "viewer"):                                                        # ser editor no basta
        r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [list(d.values())[1]]}, headers=env.h[who])
        assert r.status_code == 403 and code(r) == "not_recipient"


def test_BE73_mark_partial_batch_reports_failures_and_total_failure_is_an_error(env):
    rem = env.make()
    a, b, _ = env.items(rem).values()
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [a]}, headers=env.h["ana"])
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [a, b]}, headers=env.h["ana"])
    assert r.status_code == 200 and r.json()["done"] == [b] and r.json()["failed"] == [{"delivery_id": a, "code": "invalid_transition"}]
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [a]}, headers=env.h["ana"])
    assert r.status_code == 409 and code(r) == "invalid_transition"
    assert env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": []}, headers=env.h["ana"]).status_code == 422
    other = env.make(mdv_ids=[env.mdvs[3]], to=["ana@slepllanquihue.cl"], cc=[])                     # entrega de otro recordatorio
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": list(env.items(other).values())}, headers=env.h["ana"])
    assert r.status_code == 404 and code(r) == "not_found"


def _marked(env, n=3):
    rem = env.make(mdv_ids=env.mdvs[:n])
    ids = list(env.items(rem).values())
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids}, headers=env.h["ana"])
    return rem, ids


def test_BE73_editor_approves_rejects_with_comment_and_recipient_sees_it(env):
    rem, ids = _marked(env)
    assert env.c.post(f"{P}/{rem['id']}/approve", json={"delivery_ids": [ids[0]]}, headers=env.h["editor"]).json()["done"] == [ids[0]]
    bad = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": [ids[1]], "observation": "  "}, headers=env.h["editor"])
    assert bad.status_code == 422 and code(bad) == "observation_required"
    ok = env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": [ids[1], ids[2]], "observation": " Falta la firma "},
                    headers=env.h["editor"])
    assert ok.status_code == 200 and ok.json()["done"] == [ids[1], ids[2]]
    view = env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()
    assert [(i["status"], i["observation"]) for i in view["items"]] == [("approved", ""), ("rejected", "Falta la firma"),
                                                                        ("rejected", "Falta la firma")]
    assert view["status"] == "pending"                                                               # un rechazado reabre la tarea
    again = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [ids[1]]}, headers=env.h["ana"])
    assert again.status_code == 200                                                                  # corregir y volver a entregar


def test_BE73_review_requires_review_state_and_reopen_works_unless_mdv_is_taken(env):
    rem, ids = _marked(env, 1)
    assert code(env.c.post(f"{P}/{rem['id']}/reopen", json={"delivery_ids": ids}, headers=env.h["editor"])) == "invalid_transition"
    env.c.post(f"{P}/{rem['id']}/approve", json={"delivery_ids": ids}, headers=env.h["editor"])
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()["status"] == "done"
    other = env.make(mdv_ids=[env.mdvs[0]])                                                          # aprobar libera el MdV
    r = env.c.post(f"{P}/{rem['id']}/reopen", json={"delivery_ids": ids}, headers=env.h["editor"])
    assert r.status_code == 409 and code(r) == "mdv_taken"                                           # R09
    env.c.post(f"{P}/{other['id']}/cancel", headers=env.h["editor"])
    assert env.c.post(f"{P}/{rem['id']}/reopen", json={"delivery_ids": ids}, headers=env.h["editor"]).status_code == 200
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()["status"] == "review"


def test_BE73_editor_who_is_also_recipient_can_mark_and_approve_own(env):
    rem = env.make(to=["doble@slepllanquihue.cl"], cc=[])
    ids = list(env.items(rem).values())
    assert env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": ids[:1]}, headers=env.h["both"]).status_code == 200
    assert env.c.post(f"{P}/{rem['id']}/approve", json={"delivery_ids": ids[:1]}, headers=env.h["both"]).status_code == 200


# ============================================================ editar y cancelar

def test_BE73_R23_edit_recipients_dates_and_mdvs(env):
    rem = env.make(mdv_ids=env.mdvs[:2])
    a, b = env.items(rem).values()
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [a]}, headers=env.h["ana"])
    r = env.c.patch(f"{P}/{rem['id']}", json={"to": ["ana@slepllanquihue.cl", "nuevo@slepllanquihue.cl"], "cc": [],
                                              "due_on": "2026-12-22", "note": "ok"}, headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["reminder"]["due_on"] == "2026-12-22" and r.json()["reminder"]["cc"] == []
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"mdv_ids": [env.mdvs[1]]}, headers=env.h["editor"])) == "mdv_not_removable"   # `a` ya está en revisión
    ok = env.c.patch(f"{P}/{rem['id']}", json={"mdv_ids": [env.mdvs[0], env.mdvs[2]]}, headers=env.h["editor"])
    assert ok.status_code == 200
    view = {i["mdv_id"]: i["status"] for i in ok.json()["reminder"]["items"]}
    assert view == {env.mdvs[0]: "under_review", env.mdvs[1]: "cancelled", env.mdvs[2]: "pending"}
    assert run(_held(env, [env.mdvs[1]])) == set()                                                   # quitar lo libera
    back = env.c.patch(f"{P}/{rem['id']}", json={"mdv_ids": [env.mdvs[0], env.mdvs[1], env.mdvs[2]]}, headers=env.h["editor"])
    assert {i["mdv_id"]: i["status"] for i in back.json()["reminder"]["items"]}[env.mdvs[1]] == "pending"   # reactiva la cancelada


async def _held(env, ids):
    from app.reminders.reminders_service import held_mdvs
    return await held_mdvs(ids)


def test_BE73_edit_validations(env):
    rem = env.make()
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"first_on": "2026-11-20"}, headers=env.h["editor"])) == "first_not_after_today"
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"drive_url": "http://x.cl"}, headers=env.h["editor"])) == "invalid_drive_url"
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"mdv_ids": []}, headers=env.h["editor"])) == "mdv_required"
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"template_id": env.reject_template}, headers=env.h["editor"])) == "template_not_found"
    assert env.c.patch(f"{P}/{rem['id']}", json={"indicator_id": env.ind}, headers=env.h["editor"]).status_code == 422   # no cambia el indicador
    assert env.c.patch(f"{P}/6600000000000000000000ff", json={"note": "x"}, headers=env.h["editor"]).status_code == 404


def test_BE73_cancel_frees_the_mdvs_and_blocks_further_changes(env):
    rem = env.make()
    ids = list(env.items(rem).values())
    r = env.c.post(f"{P}/{rem['id']}/cancel", headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["cancelled"] is True
    assert env.make(mdv_ids=env.mdvs[:3])["status"] == "pending"                                     # los MdV quedaron libres
    for path, body in (("mark", {"delivery_ids": ids[:1]}), ("approve", {"delivery_ids": ids[:1]}), ("cancel", None)):
        res = env.c.post(f"{P}/{rem['id']}/{path}", json=body, headers=env.h["editor"] if path != "mark" else env.h["ana"])
        assert res.status_code == 409 and code(res) == "reminder_cancelled"
    assert code(env.c.patch(f"{P}/{rem['id']}", json={"note": "x"}, headers=env.h["editor"])) == "reminder_cancelled"
    assert env.c.get(f"{P}/mine", headers=env.h["ana"]).json()[0]["id"] != rem["id"]                 # el cancelado ya no aparece


# ============================================================ directorio y grupos

def test_BE73_directory_suggests_only_people_and_escapes_the_text(env):
    env.db.reminder_directory.docs.extend([
        {"email": "qwerty.perez@slepllanquihue.cl", "name": "Qwerty Pérez", "kind": "persona"},
        {"email": "convenios@slepllanquihue.cl", "name": "Convenios", "kind": "grupo"}])
    got = env.c.get(f"{P}/directory", params={"q": "qwerty"}, headers=env.h["editor"]).json()
    assert got == [{"email": "qwerty.perez@slepllanquihue.cl", "name": "Qwerty Pérez"}]
    assert env.c.get(f"{P}/directory", params={"q": "convenios"}, headers=env.h["editor"]).json() == []   # los alias no se sugieren
    assert env.c.get(f"{P}/directory", params={"q": ".*"}, headers=env.h["editor"]).json() == []
    assert env.c.get(f"{P}/directory", params={"q": ""}, headers=env.h["editor"]).status_code == 422
    assert len(env.c.get(f"{P}/directory", params={"q": "a"}, headers=env.h["editor"]).json()) <= 8


def test_BE73_groups_are_shared_and_removing_an_email_is_separate(env):
    g = env.c.post(f"{P}/groups", json={"name": "Jefaturas", "emails": ["A@slepllanquihue.cl", "b@slepllanquihue.cl", "a@slepllanquihue.cl"]},
                   headers=env.h["editor"])
    assert g.status_code == 201 and g.json()["emails"] == ["a@slepllanquihue.cl", "b@slepllanquihue.cl"]
    assert env.c.post(f"{P}/groups", json={"name": " jefaturas ", "emails": ["c@slepllanquihue.cl"]}, headers=env.h["admin"]).status_code == 409
    assert [x["name"] for x in env.c.get(f"{P}/groups", headers=env.h["admin"]).json()] == ["Jefaturas"]     # compartido entre editores
    rem = env.make(to=["a@slepllanquihue.cl"])
    gid = g.json()["id"]
    r = env.c.delete(f"{P}/groups/{gid}/emails/a@slepllanquihue.cl", headers=env.h["editor"])
    assert r.status_code == 200 and r.json()["emails"] == ["b@slepllanquihue.cl"]
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["editor"]).json()["to"] == ["a@slepllanquihue.cl"]  # el recordatorio no cambia
    assert code(env.c.delete(f"{P}/groups/{gid}/emails/b@slepllanquihue.cl", headers=env.h["editor"])) == "group_not_empty"
    assert env.c.delete(f"{P}/groups/{gid}", headers=env.h["editor"]).status_code == 204
    assert env.c.post(f"{P}/groups", json={"name": "X", "emails": ["no-es"]}, headers=env.h["editor"]).status_code == 422


# ============================================================ plantillas

def _tpl(**kw):
    base = {"kind": "aviso", "name": "Formal", "subject": "{instrumento} - {indicador}", "active": True, "default": False,
            "blocks": [{"type": "texto", "value": "Estimados(as):"}, {"type": "medios"}, {"type": "nota"},
                       {"type": "boton", "value": "Entregar"}]}
    base.update(kw)
    return base


def test_BE73_only_admin_writes_templates_and_editor_sees_active_ones(env):
    assert env.c.post(f"{P}/templates", json=_tpl(), headers=env.h["editor"]).status_code == 403
    r = env.c.post(f"{P}/templates", json=_tpl(), headers=env.h["admin"])
    assert r.status_code == 201 and r.json()["warnings"] == [] and r.json()["template"]["default"] is False
    inactive = env.c.post(f"{P}/templates", json=_tpl(name="Borrador", active=False), headers=env.h["admin"]).json()["template"]
    names = lambda who: sorted(t["name"] for t in env.c.get(f"{P}/templates", params={"kind": "aviso"}, headers=env.h[who]).json())
    assert names("editor") == ["Estándar", "Formal"] and names("admin") == ["Borrador", "Estándar", "Formal"]
    assert code(env.create(template_id=inactive["id"])) == "template_inactive"                         # inactiva: no se elige


def test_BE73_template_without_note_block_saves_with_a_warning_and_bad_ones_do_not(env):
    no_note = _tpl(name="Sin nota", blocks=[{"type": "medios"}, {"type": "boton", "value": "Ir"}])
    r = env.c.post(f"{P}/templates", json=no_note, headers=env.h["admin"])
    assert r.status_code == 201 and r.json()["warnings"] == ["no_note_block"]
    for name, kw, err in (("v", {"subject": "Hola {destinatario}"}, "unknown_variable"),
                          ("m", {"blocks": [{"type": "boton", "value": "Ir"}]}, "template_missing_mdvs"),
                          ("b", {"blocks": [{"type": "medios"}]}, "template_missing_button"),
                          ("k", {"kind": "otro"}, "template_kind_invalid")):
        res = env.c.post(f"{P}/templates", json=_tpl(name=name, **kw), headers=env.h["admin"])
        assert res.status_code == 422 and code(res) == err
    assert code(env.c.post(f"{P}/templates", json=_tpl(name=" estándar "), headers=env.h["admin"])) == "name_taken"


def test_BE73_one_default_per_kind_and_it_cannot_be_deactivated(env):
    new = env.c.post(f"{P}/templates", json=_tpl(default=True), headers=env.h["admin"]).json()["template"]
    defaults = [t for t in env.db.reminder_templates.docs if t["kind"] == "aviso" and t["default"]]
    assert [str(t["_id"]) for t in defaults] == [new["id"]]                                          # la anterior dejó de serlo
    res = env.c.put(f"{P}/templates/{new['id']}", json=_tpl(default=True, active=False), headers=env.h["admin"])
    assert res.status_code == 409 and code(res) == "default_inactive"
    res = env.c.put(f"{P}/templates/{new['id']}", json=_tpl(default=False), headers=env.h["admin"])
    assert res.status_code == 409 and code(res) == "default_required"
    res = env.c.put(f"{P}/templates/{new['id']}", json=_tpl(kind="rechazo", default=True), headers=env.h["admin"])
    assert res.status_code == 422 and code(res) == "template_kind_locked"
    edited = env.c.put(f"{P}/templates/{new['id']}", json=_tpl(default=True, subject="Nuevo {indicador}"), headers=env.h["admin"])
    assert edited.status_code == 200 and edited.json()["template"]["subject"] == "Nuevo {indicador}"
    assert env.c.put(f"{P}/templates/6600000000000000000000ff", json=_tpl(), headers=env.h["admin"]).status_code == 404


# ============================================================ catálogo y feriados

def test_BE73_admin_renames_and_deactivates_indicators_and_mdvs(env):
    assert env.c.patch(f"{P}/indicators/{env.ind}", json={"name": "x"}, headers=env.h["editor"]).status_code == 403
    r = env.c.patch(f"{P}/indicators/{env.ind}/mdvs/{env.mdvs[0]}", json={"name": "  Informe renombrado "}, headers=env.h["admin"])
    assert r.status_code == 200 and r.json()["mdvs"][0]["text"] == "Informe renombrado" and r.json()["mdvs"][0]["id"] == env.mdvs[0]
    env.c.patch(f"{P}/indicators/{env.ind}/mdvs/{env.mdvs[1]}", json={"active": False}, headers=env.h["admin"])
    rows = env.c.get(f"{P}/catalog/indicators", params={"teams": [env.team]}, headers=env.h["editor"]).json()
    mdvs = next(x for x in rows if x["id"] == env.ind)["mdvs"]
    assert [m["id"] for m in mdvs] == [env.mdvs[0], env.mdvs[2], env.mdvs[3]]                        # el desactivado no se ofrece
    assert code(env.create(mdv_ids=[env.mdvs[1]])) == "mdv_not_in_indicator"
    rem = env.make(mdv_ids=[env.mdvs[0]])
    env.c.patch(f"{P}/indicators/{env.ind}/mdvs/{env.mdvs[0]}", json={"name": "Otro nombre"}, headers=env.h["admin"])
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["admin"]).json()["items"][0]["text"] == "Informe renombrado"   # R24: copia
    env.c.patch(f"{P}/indicators/{env.ind}", json={"active": False}, headers=env.h["admin"])
    assert all(x["id"] != env.ind for x in env.c.get(f"{P}/catalog/indicators", params={"teams": [env.team]}, headers=env.h["editor"]).json())
    assert code(env.create(mdv_ids=[env.mdvs[2]])) == "indicator_not_offerable"
    assert code(env.c.patch(f"{P}/indicators/{env.ind}", json={}, headers=env.h["admin"])) == "nothing_to_update"
    assert env.c.patch(f"{P}/indicators/6600000000000000000000ff", json={"name": "x"}, headers=env.h["admin"]).status_code == 404
    assert env.c.patch(f"{P}/indicators/{env.ind}/mdvs/no-existe", json={"name": "x"}, headers=env.h["admin"]).status_code == 404


def test_BE73_catalog_summary_counts_indicators_per_team(env):
    s = env.c.get(f"{P}/catalog/summary", headers=env.h["viewer"]).json()
    by = {t["slug"]: t["indicators"] for t in s["teams"]}
    assert by["gestion-de-personas"] == 14 and by["pycg"] == 40 and by["uatp"] == 30
    assert {i["abbr"] for i in s["instruments"]} >= {"CDC", "PMG 2026"}


def test_BE73_holidays_are_maintained_by_admin_and_change_the_calendar(env):
    assert len(env.c.get(f"{P}/holidays", headers=env.h["viewer"]).json()) == 9
    assert env.c.post(f"{P}/holidays", json={"date": "2026-11-23", "name": "Feriado de prueba"}, headers=env.h["admin"]).status_code == 201
    assert env.c.post(f"{P}/holidays", json={"date": "2026-11-23"}, headers=env.h["admin"]).status_code == 409
    assert code(env.create()) == "first_not_business_day"                                            # el 23/11 ahora es feriado
    assert env.c.delete(f"{P}/holidays/2026-11-23", headers=env.h["admin"]).status_code == 204
    assert env.create().status_code == 201
    assert env.c.delete(f"{P}/holidays/2026-11-23", headers=env.h["admin"]).status_code == 404
    assert env.c.post(f"{P}/holidays", json={"date": "23-11-2026"}, headers=env.h["admin"]).status_code == 422
