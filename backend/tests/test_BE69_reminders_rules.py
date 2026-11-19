"""BE69 — Reglas de negocio puras del módulo reminders (ADR-022, `app/reminders/REGLAS.md` R01-R24).

Sin base de datos ni HTTP: cada test nombra la regla que verifica.
"""
from datetime import date, datetime, timezone

import pytest

from app.reminders.reminders_entity import Action, DeliveryStatus as S, NoticeType as N, ReminderStatus as RS
from app.reminders.reminders_rules import (
    RECIPIENT, REVIEWER, TRANSITIONS, IndicatorView, MdvView, ReminderDraft, ReminderError, TemplateRef,
    business_days_left, can, can_mark, can_view_reminder, check_dates, check_drive_url, check_manual_send,
    check_mdv_selection, check_note, check_reminder_not_cancelled, check_reopen, check_teams, check_template_choice,
    check_transition, derive_status, final_window, holds_mdv, is_business_day, is_recipient, normalize_recipients,
    notice_for, offerable_indicators, plan_mdv_changes, plazo_text, today_in_santiago, validate_new_reminder,
    validate_observation,
)

HOL = {date(2026, 12, 8), date(2026, 12, 25)}          # Inmaculada Concepción (martes) y Navidad (viernes)
TODAY = date(2026, 11, 19)                              # jueves
FIRST, SECOND, DUE = date(2026, 11, 23), date(2026, 12, 3), date(2026, 12, 18)   # lunes, jueves, viernes
DOMAINS = ["slepllanquihue.cl"]


def err(fn, *a, **kw):
    with pytest.raises(ReminderError) as e:
        fn(*a, **kw)
    return e.value.code


# ============================================================ R01-R04 accesos

EXPECTED = {   # escrito a mano a propósito: si alguien cambia PERMISSIONS, este test lo nota
    "admin": set(Action),
    "editor": {Action.VIEW_PANEL, Action.MANAGE_REMINDERS, Action.REVIEW_DELIVERIES, Action.MANAGE_GROUPS,
               Action.USE_TEMPLATES},
    "viewer": {Action.VIEW_PANEL},
}


@pytest.mark.parametrize("role", ["admin", "editor", "viewer"])
@pytest.mark.parametrize("action", list(Action))
def test_BE69_R01_permission_matrix(role, action):
    assert can(role, action) == (action in EXPECTED[role])


@pytest.mark.parametrize("role", [None, "", "superadmin", "ADMIN"])
def test_BE69_R01_no_role_or_unknown_role_allows_nothing(role):
    assert not any(can(role, a) for a in Action)


def test_BE69_R01_only_admin_edits_templates_editor_only_chooses():
    assert can("admin", Action.MANAGE_TEMPLATES) and not can("editor", Action.MANAGE_TEMPLATES)
    assert can("editor", Action.USE_TEMPLATES) and not can("viewer", Action.USE_TEMPLATES)


def test_BE69_R02_recipient_is_in_to_or_cc_case_insensitive():
    assert is_recipient(" Ana.Perez@SLEPllanquihue.cl ", ["ana.perez@slepllanquihue.cl"], [])
    assert is_recipient("jefa@slepllanquihue.cl", ["a@slepllanquihue.cl"], ["JEFA@slepllanquihue.cl"])
    assert not is_recipient("otra@slepllanquihue.cl", ["a@slepllanquihue.cl"], [])
    assert not is_recipient("", [""], [])


def test_BE69_R03_view_needs_a_role_or_being_recipient():
    to, cc = ["a@slepllanquihue.cl"], []
    assert can_view_reminder("viewer", "x@slepllanquihue.cl", to, cc)         # viewer ve todo el panel
    assert can_view_reminder(None, "a@slepllanquihue.cl", to, cc)             # destinatario sin concesión
    assert not can_view_reminder(None, "x@slepllanquihue.cl", to, cc)         # ni rol ni destinatario


def test_BE69_R04_only_recipients_mark_role_does_not_matter():
    to = ["a@slepllanquihue.cl"]
    assert can_mark("a@slepllanquihue.cl", to, [])
    assert not can_mark("editor@slepllanquihue.cl", to, [])                   # ser editor no basta


# ============================================================ R05-R09 entregas

@pytest.mark.parametrize("pair,actor", list(TRANSITIONS.items()))
def test_BE69_R06_allowed_transitions(pair, actor):
    check_transition(*pair, actor)


@pytest.mark.parametrize("current,target", [
    (S.PENDING, S.APPROVED), (S.PENDING, S.REJECTED), (S.REJECTED, S.APPROVED), (S.UNDER_REVIEW, S.PENDING),
    (S.APPROVED, S.REJECTED), (S.APPROVED, S.PENDING), (S.CANCELLED, S.PENDING), (S.UNDER_REVIEW, S.CANCELLED),
    (S.REJECTED, S.CANCELLED), (S.APPROVED, S.APPROVED),
])
def test_BE69_R06_invalid_transitions(current, target):
    assert err(check_transition, current, target, REVIEWER) == "invalid_transition"


def test_BE69_R06_wrong_actor_is_forbidden():
    assert err(check_transition, S.PENDING, S.UNDER_REVIEW, REVIEWER) == "forbidden_transition"   # el editor no marca
    assert err(check_transition, S.UNDER_REVIEW, S.APPROVED, RECIPIENT) == "forbidden_transition" # el destinatario no aprueba
    assert err(check_transition, S.APPROVED, S.UNDER_REVIEW, RECIPIENT) == "forbidden_transition"


def test_BE69_R06_reopen_approved_goes_back_to_review():
    assert TRANSITIONS[(S.APPROVED, S.UNDER_REVIEW)] == REVIEWER


def test_BE69_R06_cancelled_reminder_admits_nothing():
    check_reminder_not_cancelled(False)
    assert err(check_reminder_not_cancelled, True) == "reminder_cancelled"


@pytest.mark.parametrize("text,code", [(None, "observation_required"), ("   ", "observation_required"),
                                       ("abcd", "observation_required"), ("x" * 301, "observation_too_long")])
def test_BE69_R07_observation_bounds(text, code):
    assert err(validate_observation, text) == code


def test_BE69_R07_observation_is_trimmed():
    assert validate_observation("  Falta la firma  ") == "Falta la firma"


@pytest.mark.parametrize("status,holds", [(S.PENDING, True), (S.UNDER_REVIEW, True), (S.REJECTED, True),
                                          (S.APPROVED, False), (S.CANCELLED, False)])
def test_BE69_R08_which_deliveries_hold_the_mdv(status, holds):
    assert holds_mdv(status, reminder_cancelled=False) is holds
    assert holds_mdv(status, reminder_cancelled=True) is False


def test_BE69_R09_reopen_fails_if_mdv_taken_elsewhere():
    check_reopen(held_elsewhere=False)
    assert err(check_reopen, held_elsewhere=True) == "mdv_taken"


# ============================================================ R10-R15 calendario y estado

def test_BE69_R10_today_is_santiago_date():
    # 02:30 UTC del 20/11 son las 23:30 del 19/11 en Santiago (UTC-3 en noviembre)
    assert today_in_santiago(datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)) == date(2026, 11, 19)
    with pytest.raises(ValueError):
        today_in_santiago(datetime(2026, 11, 20, 2, 30))


def test_BE69_R11_business_days():
    assert is_business_day(date(2026, 11, 19), HOL)
    assert not is_business_day(date(2026, 11, 21), HOL)        # sábado
    assert not is_business_day(date(2026, 12, 8), HOL)         # feriado


@pytest.mark.parametrize("today,due,expected", [
    (date(2026, 11, 12), date(2026, 11, 18), 4),                # 13, 16, 17, 18
    (date(2026, 11, 18), date(2026, 11, 18), 0),                # vence hoy
    (date(2026, 11, 12), date(2026, 11, 10), -2),               # venció: 11 y 12
    (date(2026, 12, 4), date(2026, 12, 9), 2),                  # 7 y 9; el 8 es feriado
])
def test_BE69_R12_business_days_left(today, due, expected):
    assert business_days_left(today, due, HOL) == expected


@pytest.mark.parametrize("n,text", [(4, "quedan 4 días hábiles"), (1, "queda 1 día hábil"), (0, "vence hoy"),
                                    (-1, "venció hace 1 día hábil"), (-3, "venció hace 3 días hábiles")])
def test_BE69_R12_plazo_text(n, text):
    assert plazo_text(n) == text


def test_BE69_R13_final_window_ends_on_due_and_skips_holidays():
    assert final_window(DUE, HOL) == tuple(date(2026, 12, d) for d in (14, 15, 16, 17, 18))
    assert final_window(date(2026, 12, 10), HOL) == tuple(date(2026, 12, d) for d in (3, 4, 7, 9, 10))


def _notice(today, **kw):
    args = dict(first=FIRST, second=SECOND, due=DUE, holidays=HOL, last_notice_on=None, has_open=True,
                cancelled=False)
    args.update(kw)
    return notice_for(today, **args)


@pytest.mark.parametrize("today,expected", [
    (date(2026, 11, 20), None),               # antes del primer aviso
    (date(2026, 11, 23), N.FIRST),
    (date(2026, 11, 24), None),
    (date(2026, 12, 3), N.SECOND),
    (date(2026, 12, 11), None),               # viernes antes de la ventana
    (date(2026, 12, 14), N.FINAL),
    (date(2026, 12, 18), N.FINAL),            # la fecha límite también avisa
    (date(2026, 12, 19), None),               # sábado
    (date(2026, 12, 21), N.OVERDUE),          # vencido: sigue avisando
    (date(2026, 12, 25), None),               # feriado
    (date(2027, 1, 4), N.OVERDUE),
])
def test_BE69_R13_notice_calendar(today, expected):
    assert _notice(today) == expected


def test_BE69_R13_second_notice_inside_final_window_is_urgent():
    # límite 18/12: la ventana final es 14-18/12; un segundo aviso el 15/12 sale como urgente (FINAL)
    assert notice_for(date(2026, 12, 15), first=FIRST, second=date(2026, 12, 15), due=DUE, holidays=HOL,
                      last_notice_on=None, has_open=True, cancelled=False) == N.FINAL
    # fuera de la ventana sigue siendo SECOND
    assert _notice(date(2026, 12, 3)) == N.SECOND


def test_BE69_R13_one_notice_per_day_and_only_with_open_items():
    assert _notice(date(2026, 12, 14), last_notice_on=date(2026, 12, 14)) is None
    assert _notice(date(2026, 12, 14), last_notice_on=date(2026, 12, 11)) == N.FINAL
    assert _notice(date(2026, 12, 14), has_open=False) is None        # todo en revisión o aprobado
    assert _notice(date(2026, 12, 14), cancelled=True) is None


def test_BE69_R14_manual_send_between_first_and_second_does_not_replace_the_second():
    # «enviar ahora» el 27/11 deja last_notice_on = 27/11; el segundo aviso sale igual el 3/12
    assert _notice(date(2026, 12, 3), last_notice_on=date(2026, 11, 27)) == N.SECOND


def test_BE69_R14_manual_send_counts_as_the_days_notice():
    assert check_manual_send(has_open=True, cancelled=False) == N.MANUAL
    assert err(check_manual_send, has_open=False, cancelled=False) == "nothing_to_send"
    assert err(check_manual_send, has_open=True, cancelled=True) == "reminder_cancelled"
    # el service guarda last_notice_on = hoy tras «enviar ahora»: el programado de ese día ya no sale
    assert _notice(date(2026, 11, 23), last_notice_on=date(2026, 11, 23)) is None


@pytest.mark.parametrize("statuses,cancelled,days,expected", [
    ([S.PENDING, S.APPROVED], False, 10, RS.PENDING),
    ([S.PENDING], False, 5, RS.ALERT),
    ([S.REJECTED, S.UNDER_REVIEW], False, -2, RS.ALERT),          # vencido con algo abierto
    ([S.UNDER_REVIEW, S.APPROVED], False, 2, RS.REVIEW),          # nada abierto: no es alerta
    ([S.APPROVED, S.APPROVED, S.CANCELLED], False, -9, RS.DONE),  # las canceladas no cuentan
    ([S.PENDING], True, 10, RS.CANCELLED),
    ([S.CANCELLED], False, 10, RS.CANCELLED),
])
def test_BE69_R15_derived_status(statuses, cancelled, days, expected):
    assert derive_status(statuses, cancelled=cancelled, days_left=days) == expected


# ============================================================ R16-R24 formulario

IND_A = IndicatorView("i1", "Inducción oportuna", ("gestion-de-personas",), (
    MdvView("m1", "Listado de funcionarios"), MdvView("m2", "Informe de inducciones"),
    MdvView("m3", "Informe antiguo", active=False)))
IND_B = IndicatorView("i2", "Conciliaciones", ("daf",), (MdvView("m4", "Informe de conciliación"),))
IND_EMPTY = IndicatorView("i84", "Sin medios", ("daf",), ())
IND_OFF = IndicatorView("i9", "Desactivado", ("daf",), (MdvView("m9", "x"),), active=False)


def test_BE69_R16_team_first_filters_indicators():
    got = offerable_indicators([IND_A, IND_B, IND_EMPTY, IND_OFF], ["daf"])
    assert [i.id for i in got] == ["i2"]                       # sin MdV y desactivado no aparecen
    assert [i.id for i in offerable_indicators([IND_A, IND_B], ["daf", "gestion-de-personas"])] == ["i1", "i2"]


def test_BE69_R16_teams_must_include_the_indicator():
    assert check_teams(["gestion-de-personas", "gestion-de-personas", "daf"], IND_A) == ("gestion-de-personas", "daf")
    assert err(check_teams, [], IND_A) == "team_required"
    assert err(check_teams, ["daf"], IND_A) == "indicator_not_in_teams"
    assert err(check_teams, ["daf"], IND_EMPTY) == "indicator_not_offerable"


@pytest.mark.parametrize("mdvs,held,code", [
    ([], set(), "mdv_required"),
    (["m1", "m1"], set(), "mdv_duplicated"),
    (["m3"], set(), "mdv_not_in_indicator"),                   # inactivo
    (["m4"], set(), "mdv_not_in_indicator"),                   # de otro indicador
    (["m1", "m2"], {"m2"}, "mdv_taken"),                       # ya está en otro recordatorio activo
])
def test_BE69_R17_mdv_selection_errors(mdvs, held, code):
    assert err(check_mdv_selection, IND_A, mdvs, held) == code


def test_BE69_R17_mdv_selection_ok():
    assert check_mdv_selection(IND_A, ["m2", "m1"], {"m4"}) == ("m2", "m1")


@pytest.mark.parametrize("first,second,due,code", [
    (TODAY, SECOND, DUE, "first_not_after_today"),             # tampoco hoy (aunque sea «enviar ahora»)
    (date(2026, 11, 18), SECOND, DUE, "first_not_after_today"),
    (FIRST, FIRST, DUE, "second_not_after_first"),
    (FIRST, SECOND, date(2026, 12, 2), "due_before_second"),
    (date(2026, 11, 21), SECOND, DUE, "first_not_business_day"),     # sábado
    (FIRST, date(2026, 12, 8), DUE, "second_not_business_day"),      # feriado
    (FIRST, SECOND, date(2026, 12, 25), "due_not_business_day"),
])
def test_BE69_R18_date_errors(first, second, due, code):
    assert err(check_dates, first, second, due, today=TODAY, holidays=HOL) == code


def test_BE69_R18_dates_ok_and_unchanged_past_dates_allowed_on_edit():
    check_dates(FIRST, SECOND, DUE, today=TODAY, holidays=HOL)
    check_dates(date(2026, 11, 2), SECOND, DUE, today=TODAY, holidays=HOL, first_unchanged=True)
    check_dates(FIRST, SECOND, SECOND, today=TODAY, holidays=HOL)            # límite el mismo día del segundo


def test_BE69_R19_recipients_normalized():
    r = normalize_recipients(["Ana@SLEPllanquihue.cl", "ana@slepllanquihue.cl", "b@slepllanquihue.cl"],
                             ["B@slepllanquihue.cl", "jefa@slepllanquihue.cl"],
                             allowed_domains=DOMAINS, group_emails=set())
    assert r.to == ("ana@slepllanquihue.cl", "b@slepllanquihue.cl")
    assert r.cc == ("jefa@slepllanquihue.cl",)                   # el CC no repite un Para
    assert r.warnings == ()


def test_BE69_R19_recipients_warnings_do_not_block():
    r = normalize_recipients(["a@slepllanquihue.cl", "x@proveedor.cl"], ["convenios@slepllanquihue.cl"],
                             allowed_domains=DOMAINS, group_emails={"Convenios@slepllanquihue.cl"})
    assert r.warnings == (("external_domain", "x@proveedor.cl"), ("group_alias", "convenios@slepllanquihue.cl"))


@pytest.mark.parametrize("to,cc,code", [
    ([], ["a@slepllanquihue.cl"], "recipients_required"),
    (["no-es-correo"], [], "invalid_email"),
    (["a@slepllanquihue.cl"], ["b@x"], "invalid_email"),
    ([f"p{i}@slepllanquihue.cl" for i in range(51)], [], "too_many_recipients"),
])
def test_BE69_R19_recipient_errors(to, cc, code):
    assert err(normalize_recipients, to, cc, allowed_domains=DOMAINS, group_emails=set()) == code


@pytest.mark.parametrize("url", ["http://drive.google.com/drive/folders/x", "https://listado.mercadolibre.cl/x",
                                 "https://drive.google.com/", "", None])
def test_BE69_R20_drive_url_errors(url):
    assert err(check_drive_url, url) == "invalid_drive_url"


def test_BE69_R20_drive_url_ok():
    assert check_drive_url(" https://drive.google.com/drive/folders/abc ") == "https://drive.google.com/drive/folders/abc"


def test_BE69_R21_note_optional_and_bounded():
    assert check_note(None) == "" and check_note("  hola ") == "hola"
    assert err(check_note, "x" * 301) == "note_too_long"


def test_BE69_R22_template_choice():
    check_template_choice(TemplateRef("t1", "aviso", True), "aviso")
    assert err(check_template_choice, None, "aviso") == "template_not_found"
    assert err(check_template_choice, TemplateRef("t2", "rechazo", True), "aviso") == "template_not_found"
    assert err(check_template_choice, TemplateRef("t3", "aviso", False), "aviso") == "template_inactive"


def test_BE69_R23_edit_mdvs_add_free_remove_only_pending():
    current = {"m1": S.PENDING, "m2": S.UNDER_REVIEW}
    plan = plan_mdv_changes(current, ["m2"], IND_A, held_elsewhere=set())
    assert plan.add == () and plan.cancel == ("m1",)
    ind = IndicatorView("i1", "x", ("t",), IND_A.mdvs + (MdvView("m5", "Nuevo"),))
    assert plan_mdv_changes(current, ["m1", "m2", "m5"], ind, held_elsewhere=set()).add == ("m5",)
    assert err(plan_mdv_changes, current, ["m1"], IND_A, set()) == "mdv_not_removable"       # m2 en revisión
    assert err(plan_mdv_changes, current, [], IND_A, set()) == "mdv_required"
    assert err(plan_mdv_changes, current, ["m1", "m2", "m5"], ind, {"m5"}) == "mdv_taken"
    # una entrega cancelada antes no cuenta como viva: volver a pedir ese MdV la agrega de nuevo
    assert plan_mdv_changes({"m1": S.CANCELLED, "m2": S.PENDING}, ["m1", "m2"], IND_A, set()).add == ("m1",)


def _draft(**kw):
    base = dict(teams=("gestion-de-personas",), indicator_id="i1", mdv_ids=("m1", "m2"),
                to=("a@slepllanquihue.cl",), cc=(), first=FIRST, second=SECOND, due=DUE,
                drive_url="https://drive.google.com/drive/folders/abc", template_id="t1", note=" Incluir anexo ")
    base.update(kw)
    return ReminderDraft(**base)


def _validate(draft, **kw):
    args = dict(today=TODAY, holidays=HOL, indicator=IND_A, held_mdvs=set(), template=TemplateRef("t1", "aviso", True),
                allowed_domains=DOMAINS, group_emails=set())
    args.update(kw)
    return validate_new_reminder(draft, **args)


def test_BE69_R24_new_reminder_copies_catalog_text():
    clean = _validate(_draft())
    assert clean.indicator_name == "Inducción oportuna"
    assert [(m.id, m.text) for m in clean.mdvs] == [("m1", "Listado de funcionarios"), ("m2", "Informe de inducciones")]
    assert clean.note == "Incluir anexo" and clean.recipients.to == ("a@slepllanquihue.cl",)


@pytest.mark.parametrize("draft_kw,val_kw,code", [
    ({"indicator_id": "i2"}, {}, "indicator_not_found"),
    ({"teams": ("daf",)}, {}, "indicator_not_in_teams"),
    ({"mdv_ids": ()}, {}, "mdv_required"),
    ({}, {"held_mdvs": {"m1"}}, "mdv_taken"),
    ({"to": ()}, {}, "recipients_required"),
    ({"first": TODAY}, {}, "first_not_after_today"),
    ({"drive_url": "https://otro.cl/x"}, {}, "invalid_drive_url"),
    ({}, {"template": TemplateRef("t1", "aviso", False)}, "template_inactive"),
    ({"note": "x" * 301}, {}, "note_too_long"),
])
def test_BE69_R24_new_reminder_errors(draft_kw, val_kw, code):
    assert err(_validate, _draft(**draft_kw), **val_kw) == code
