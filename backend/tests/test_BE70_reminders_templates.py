"""BE70 — Plantillas de correo del módulo reminders (ADR-022 punto 12, `app/reminders/REGLAS.md` R25-R30)."""
from dataclasses import replace
from datetime import date

import pytest

from app.reminders.reminders_entity import DeliveryStatus as S
from app.reminders.reminders_rules import ReminderError
from app.reminders.reminders_templates import (
    DEFAULT_NOTICE, DEFAULT_REJECTION, Block, RenderContext, RenderItem, TemplateData, check_defaults, render,
    validate_template,
)


def err(fn, *a, **kw):
    with pytest.raises(ReminderError) as e:
        fn(*a, **kw)
    return e.value.code


def tpl(**kw):
    base = dict(kind="aviso", name="Prueba", subject="{instrumento} - {indicador}",
                blocks=(Block("texto", "Estimados(as):"), Block("medios"), Block("nota"), Block("boton", "Entregar")))
    base.update(kw)
    return TemplateData(**base)


# ============================================================ R25-R28 validación

def test_BE70_defaults_are_valid_and_have_note_block():
    assert validate_template(DEFAULT_NOTICE) == ()
    assert validate_template(DEFAULT_REJECTION) == ()


@pytest.mark.parametrize("kw,code", [
    ({"kind": "otro"}, "template_kind_invalid"),
    ({"name": "  "}, "template_name_invalid"),
    ({"name": "x" * 61}, "template_name_invalid"),
    ({"subject": "Linea 1\nLinea 2"}, "template_subject_invalid"),
    ({"subject": ""}, "template_subject_invalid"),
    ({"blocks": ()}, "template_blocks_invalid"),
    ({"blocks": (Block("imagen"),)}, "template_block_invalid"),
    ({"blocks": (Block("texto", ""), Block("medios"), Block("boton", "Ir"))}, "template_text_invalid"),
    ({"blocks": (Block("medios"), Block("boton", " "))}, "template_button_invalid"),
])
def test_BE70_R25_structure_errors(kw, code):
    assert err(validate_template, tpl(**kw)) == code


@pytest.mark.parametrize("kw", [
    {"subject": "Hola {destinatario}"},                                   # no existe: el correo es compartido
    {"subject": "Equipo {equipos}"},                                      # tampoco: el saludo es genérico
    {"blocks": (Block("texto", "Vence {fecha}"), Block("medios"), Block("boton", "Ir"))},
])
def test_BE70_R25_unknown_variable_is_rejected(kw):
    assert err(validate_template, tpl(**kw)) == "unknown_variable"


def test_BE70_R26_mdvs_and_button_are_required():
    assert err(validate_template, tpl(blocks=(Block("texto", "x"), Block("boton", "Ir")))) == "template_missing_mdvs"
    assert err(validate_template, tpl(blocks=(Block("medios"), Block("nota")))) == "template_missing_button"


def test_BE70_R27_missing_note_block_saves_with_warning():
    assert validate_template(tpl(blocks=(Block("medios"), Block("boton", "Entregar")))) == ("no_note_block",)


def test_BE70_R28_one_active_default_per_kind():
    a, b = tpl(name="A", default=True), tpl(name="B")
    r = tpl(kind="rechazo", name="R", default=True)
    check_defaults([a, b, r])
    assert err(check_defaults, [replace(a, default=False), b]) == "default_missing"
    assert err(check_defaults, [a, replace(b, default=True)]) == "default_duplicated"
    assert err(check_defaults, [replace(a, active=False), b]) == "default_inactive"


# ============================================================ R29-R30 renderizado

def ctx(**kw):
    base = dict(instrument="CDC", indicator="Inducción <b>oportuna</b>",
                due=date(2026, 12, 18), days_left=4,
                items=(RenderItem("Informe de avance", S.PENDING),
                       RenderItem("Informe <script>x</script>", S.REJECTED, observation="Falta <firma>")),
                note="Incluir <anexo> 2", drive_url="https://drive.google.com/drive/folders/a\"b",
                deliver_url="https://datos.slepllanquihue.gob.cl/recordatorios/r1")
    base.update(kw)
    return RenderContext(**base)


def test_BE70_R29_render_escapes_every_value():
    subject, html, text = render(tpl(blocks=(Block("texto", "Hola <i>{indicador}</i>"),) + tpl().blocks[1:]), ctx())
    assert subject == "CDC - Inducción <b>oportuna</b>"                  # el asunto es texto plano, no HTML
    for raw in ("<script>", "<b>oportuna", "<firma>", "<anexo>", "<i>"):
        assert raw not in html
    assert "&lt;script&gt;" in html and "Falta &lt;firma&gt;" in html and "Incluir &lt;anexo&gt; 2" in html
    assert "Hola &lt;i&gt;Inducción &lt;b&gt;oportuna&lt;/b&gt;&lt;/i&gt;" in html          # la etiqueta de la plantilla se escapa
    _, html2, _ = render(tpl(blocks=DEFAULT_NOTICE.blocks), ctx())
    assert 'href="https://drive.google.com/drive/folders/a&quot;b"' in html2     # la comilla no rompe el atributo


def test_BE70_R29_rejected_item_shows_observation_and_links_are_present():
    t = tpl(blocks=DEFAULT_NOTICE.blocks)
    _, html, text = render(t, ctx())
    assert "Falta &lt;firma&gt;" in html and "(observación: Falta <firma>)" in text
    assert 'href="https://datos.slepllanquihue.gob.cl/recordatorios/r1"' in html
    assert "Entregar: https://datos.slepllanquihue.gob.cl/recordatorios/r1" in text
    assert "Carpeta de Drive" in html and "Carpeta de Drive: https://drive.google.com" in text


def test_BE70_R29_note_block_is_skipped_when_there_is_no_comment():
    _, html, text = render(tpl(), ctx(note="   "))
    assert "#eaf3fa" not in html and "Incluir" not in text


def test_BE70_R29_subject_is_single_line_even_with_line_breaks_in_data():
    subject, _, _ = render(tpl(), ctx(indicator="Uno\r\nDos"))
    assert "\n" not in subject and "\r" not in subject and subject == "CDC - Uno Dos"


def test_BE70_R30_business_days_change_between_sends():
    t = tpl(blocks=(Block("texto", "{plazo} ({dias_habiles})"), Block("medios"), Block("boton", "Ir")))
    assert "quedan 4 días hábiles (4)" in render(t, ctx(days_left=4))[2]
    assert "vence hoy (0)" in render(t, ctx(days_left=0))[2]
    assert "venció hace 2 días hábiles (-2)" in render(t, ctx(days_left=-2))[2]


def test_BE70_R30_due_date_in_spanish():
    t = tpl(blocks=(Block("texto", "Vence el {vencimiento}"), Block("medios"), Block("boton", "Ir")))
    assert "Vence el 18 de diciembre de 2026" in render(t, ctx())[2]
