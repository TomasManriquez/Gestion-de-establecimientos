"""BE75 — R43: quién entregó el archivo (ADR-022). Se registra al marcar, se expone en cada medio y no se puede suplantar."""
from tests.test_BE73_reminders_api import P, code, env  # noqa: F401  (fixture `env`)


def _item(env, rem_id, delivery_id, who="editor"):
    return next(i for i in env.c.get(f"{P}/{rem_id}", headers=env.h[who]).json()["items"] if i["delivery_id"] == delivery_id)


def test_BE75_by_default_the_person_who_marks_is_the_deliverer(env):
    rem = env.make()
    d = list(env.items(rem).values())
    assert _item(env, rem["id"], d[0])["delivered_by"] is None and _item(env, rem["id"], d[0])["delivered_at"] is None
    assert env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [d[0]]}, headers=env.h["ana"]).status_code == 200
    item = _item(env, rem["id"], d[0])
    assert item["delivered_by"] == "ana@slepllanquihue.cl" and item["delivered_at"]
    assert _item(env, rem["id"], d[1])["delivered_by"] is None


def test_BE75_another_recipient_can_be_declared_and_the_marker_stays_in_the_history(env):
    rem = env.make()
    one = list(env.items(rem).values())[0]
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [one], "delivered_by": " JEFA@slepllanquihue.cl "}, headers=env.h["ana"])
    assert r.status_code == 200
    assert _item(env, rem["id"], one)["delivered_by"] == "jefa@slepllanquihue.cl"
    doc = next(d for d in env.db.reminder_deliveries.docs if str(d["_id"]) == one)
    last = doc["history"][-1]
    assert last["by"] == "ana@slepllanquihue.cl" and last["delivered_by"] == "jefa@slepllanquihue.cl"


def test_BE75_deliverer_must_be_a_recipient_and_nothing_changes_when_it_is_not(env):
    rem = env.make()
    d = list(env.items(rem).values())
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": d[:2], "delivered_by": "otra@slepllanquihue.cl"}, headers=env.h["ana"])
    assert r.status_code == 422 and code(r) == "invalid_deliverer"
    assert env.c.get(f"{P}/{rem['id']}", headers=env.h["ana"]).json()["counts"] == {"pending": 3}
    r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [d[0]], "delivered_by": "no-es-correo"}, headers=env.h["ana"])
    assert r.status_code == 422 and code(r) == "invalid_deliverer"
    for n, blank in enumerate(("  ", None), start=0):                 # en blanco o ausente = quien marca
        r = env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [d[n]], "delivered_by": blank}, headers=env.h["ana"])
        assert r.status_code == 200 and _item(env, rem["id"], d[n])["delivered_by"] == "ana@slepllanquihue.cl"


def test_BE75_rejected_and_remarked_keeps_the_latest_deliverer(env):
    rem = env.make()
    one = list(env.items(rem).values())[0]
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [one]}, headers=env.h["ana"])
    assert env.c.post(f"{P}/{rem['id']}/reject", json={"delivery_ids": [one], "observation": "Falta la firma"}, headers=env.h["editor"]).status_code == 200
    assert _item(env, rem["id"], one)["status"] == "rejected" and _item(env, rem["id"], one)["delivered_by"] == "ana@slepllanquihue.cl"
    env.c.post(f"{P}/{rem['id']}/mark", json={"delivery_ids": [one], "delivered_by": "jefa@slepllanquihue.cl"}, headers=env.h["ana"])
    assert _item(env, rem["id"], one)["delivered_by"] == "jefa@slepllanquihue.cl"
    env.c.post(f"{P}/{rem['id']}/approve", json={"delivery_ids": [one]}, headers=env.h["editor"])
    env.c.post(f"{P}/{rem['id']}/reopen", json={"delivery_ids": [one]}, headers=env.h["editor"])      # reabrir no cambia quién entregó
    assert _item(env, rem["id"], one)["delivered_by"] == "jefa@slepllanquihue.cl"
