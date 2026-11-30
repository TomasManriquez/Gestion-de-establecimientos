"""Plantillas de correo del módulo reminders (ADR-022, punto 12). Presentación pura: no envían nada.

Una plantilla es una lista ordenada de bloques, no HTML libre: así un error de redacción no rompe el formato
ni abre una inyección. Todo texto, el de la plantilla y el de los datos, pasa por `html.escape`.
Cada regla lleva el identificador de `REGLAS.md` (R##).
"""
import re
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Dict, List, Sequence, Tuple

from app.reminders.reminders_entity import TEMPLATE_VARIABLES, BlockType, DeliveryStatus, TemplateKind
from app.reminders.reminders_rules import ReminderError, plazo_text

NAME_MAX = 60
SUBJECT_MAX = 150
BLOCKS_MAX = 20
TEXT_MAX = 1000
BUTTON_MAX = 40
FOOTER = "Correo automático del SLEP Llanquihue. No responder."

_VAR_RE = re.compile(r"\{([^{}]*)\}")
_MONTHS = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
           "noviembre", "diciembre")


@dataclass(frozen=True)
class Block:
    type: str
    value: str = ""


@dataclass(frozen=True)
class TemplateData:
    kind: str
    name: str
    subject: str
    blocks: Tuple[Block, ...]
    active: bool = True
    default: bool = False


# ------------------------------------------------------------------ validación (R25-R28)

def _unknown_variables(text: str) -> List[str]:
    return [v for v in _VAR_RE.findall(text) if v not in TEMPLATE_VARIABLES]


def validate_template(t: TemplateData) -> Tuple[str, ...]:
    """R25-R27. Lanza el primer error; devuelve las advertencias (hoy solo `no_note_block`)."""
    if t.kind not in {k.value for k in TemplateKind}:
        raise ReminderError("template_kind_invalid")
    if not t.name.strip() or len(t.name) > NAME_MAX:
        raise ReminderError("template_name_invalid")
    if not t.subject.strip() or len(t.subject) > SUBJECT_MAX or "\r" in t.subject or "\n" in t.subject:
        raise ReminderError("template_subject_invalid")
    if not t.blocks or len(t.blocks) > BLOCKS_MAX:
        raise ReminderError("template_blocks_invalid")
    types = {b.value for b in BlockType}
    texts = [t.subject]
    for b in t.blocks:
        if b.type not in types:
            raise ReminderError("template_block_invalid", b.type)
        if b.type == BlockType.TEXT.value:
            if not b.value.strip() or len(b.value) > TEXT_MAX:
                raise ReminderError("template_text_invalid")
            texts.append(b.value)
        if b.type == BlockType.BUTTON.value and (not b.value.strip() or len(b.value) > BUTTON_MAX):
            raise ReminderError("template_button_invalid")
    for text in texts:
        unknown = _unknown_variables(text)
        if unknown:
            raise ReminderError("unknown_variable", unknown[0])
    present = {b.type for b in t.blocks}
    # R26 (propuesta): sin la lista o sin el botón, el correo no sirve para entregar.
    if BlockType.MDVS.value not in present:
        raise ReminderError("template_missing_mdvs")
    if BlockType.BUTTON.value not in present:
        raise ReminderError("template_missing_button")
    # R27: se puede guardar, pero el comentario adicional o la observación no llegarían al correo.
    return () if BlockType.NOTE.value in present else ("no_note_block",)


def check_defaults(templates: Sequence[TemplateData]) -> None:
    """R28. Por tipo hay exactamente una predeterminada, y está activa (no se puede desactivar la predeterminada:
    primero se elige otra)."""
    for kind in TemplateKind:
        of_kind = [t for t in templates if t.kind == kind.value]
        if not of_kind:
            continue
        defaults = [t for t in of_kind if t.default]
        if not defaults:
            raise ReminderError("default_missing", kind.value)
        if len(defaults) > 1:
            raise ReminderError("default_duplicated", kind.value)
        if not defaults[0].active:
            raise ReminderError("default_inactive", kind.value)


# ------------------------------------------------------------------ renderizado (R29-R30)

@dataclass(frozen=True)
class RenderItem:
    text: str
    status: DeliveryStatus
    observation: str = ""


@dataclass(frozen=True)
class RenderContext:
    instrument: str
    indicator: str
    due: date
    days_left: int          # R30: se calcula en cada envío con business_days_left(hoy, ...)
    items: Tuple[RenderItem, ...]
    note: str
    drive_url: str
    deliver_url: str


def long_date(d: date) -> str:
    return f"{d.day} de {_MONTHS[d.month - 1]} de {d.year}"


def variables(ctx: RenderContext) -> Dict[str, str]:
    """R30. Valores de las variables para este envío."""
    return {
        "instrumento": ctx.instrument,
        "indicador": ctx.indicator,
        "vencimiento": long_date(ctx.due),
        "dias_habiles": str(ctx.days_left),
        "plazo": plazo_text(ctx.days_left),
    }


def fill(text: str, values: Dict[str, str]) -> str:
    return _VAR_RE.sub(lambda m: values.get(m.group(1), m.group(0)), text)


def render(t: TemplateData, ctx: RenderContext) -> Tuple[str, str, str]:
    """R29. Devuelve (asunto, html, texto). Todo dato y todo texto de la plantilla se escapa; el bloque `nota` se
    omite si no hay comentario; los MdV rechazados llevan su observación; el asunto es de una sola línea."""
    values = variables(ctx)
    subject = " ".join(fill(t.subject, values).split())
    html: List[str] = []
    text: List[str] = []
    for b in t.blocks:
        if b.type == BlockType.TEXT.value:
            s = fill(b.value, values)
            html.append(f'<p style="margin:0 0 12px">{escape(s)}</p>')
            text.append(s)
        elif b.type == BlockType.MDVS.value:
            lis, lines = [], []
            for it in ctx.items:
                obs = ""
                if it.status == DeliveryStatus.REJECTED and it.observation:
                    obs = (f'<div style="margin-top:4px;padding:6px 10px;background:#fde4ea;color:#7f1230;'
                           f'border-radius:6px;font-size:13px">{escape(it.observation)}</div>')
                lis.append(f'<li style="margin:0 0 6px">{escape(it.text)}{obs}</li>')
                lines.append(f"- {it.text}" + (f" (observación: {it.observation})" if obs else ""))
            html.append(f'<ul style="margin:0 0 12px;padding-left:20px">{"".join(lis)}</ul>')
            text.append("\n".join(lines))
        elif b.type == BlockType.NOTE.value:
            if ctx.note.strip():
                html.append(f'<div style="margin:0 0 12px;padding:10px 14px;background:#eaf3fa;border-radius:8px;'
                            f'white-space:pre-line">{escape(ctx.note.strip())}</div>')
                text.append(ctx.note.strip())
        elif b.type == BlockType.BUTTON.value:
            html.append(f'<p style="margin:0 0 12px"><a href="{escape(ctx.deliver_url)}" style="display:inline-block;'
                        f'padding:12px 22px;background:#0872b8;color:#fff;font-weight:bold;text-decoration:none;'
                        f'border-radius:8px">{escape(b.value)}</a></p>')
            text.append(f"{b.value}: {ctx.deliver_url}")
        elif b.type == BlockType.FOLDER.value:
            html.append(f'<p style="margin:0 0 12px"><a href="{escape(ctx.drive_url)}">Carpeta de Drive</a></p>')
            text.append(f"Carpeta de Drive: {ctx.drive_url}")
    html.append(f'<p style="margin:16px 0 0;font-size:11px;color:#5b6f82">{escape(FOOTER)}</p>')
    text.append(FOOTER)
    body = ('<div style="font-family:Calibri,Arial,sans-serif;color:#17324d;font-size:15px;max-width:600px">'
            + "".join(html) + "</div>")
    return subject, body, "\n\n".join(text) + "\n"


def render_review_notice(*, instrument: str, indicator: str, deliverer: str, items: Sequence[str], url: str) -> Tuple[str, str, str]:
    """R45. Correo fijo (no es una plantilla editable) para quienes revisan: quién entregó, qué y el enlace al
    seguimiento. Todo dato se escapa; el asunto es de una sola línea."""
    subject = " ".join(f"Entrega por revisar: {indicator}".split())
    lis = "".join(f'<li style="margin:0 0 6px">{escape(t)}</li>' for t in items)
    html = ('<div style="font-family:Calibri,Arial,sans-serif;color:#17324d;font-size:15px;max-width:600px">'
            f'<p style="margin:0 0 12px"><b>{escape(deliverer)}</b> entregó medios de verificación de '
            f'<b>{escape(instrument)}</b> · {escape(indicator)}. Quedan por revisar:</p>'
            f'<ul style="margin:0 0 12px;padding-left:20px">{lis}</ul>'
            f'<p style="margin:0 0 12px"><a href="{escape(url)}" style="display:inline-block;padding:12px 22px;'
            'background:#0872b8;color:#fff;font-weight:bold;text-decoration:none;border-radius:8px">Revisar entregas</a></p>'
            f'<p style="margin:16px 0 0;font-size:11px;color:#5b6f82">{escape(FOOTER)}</p></div>')
    text = (f"{deliverer} entregó medios de verificación de {instrument} · {indicator}. Quedan por revisar:\n"
            + "\n".join(f"- {t}" for t in items) + f"\n\nRevisar entregas: {url}\n\n{FOOTER}\n")
    return subject, html, text


# ------------------------------------------------------------------ predeterminadas (se siembran en S2)

DEFAULT_NOTICE = TemplateData(
    kind=TemplateKind.NOTICE.value, name="Estándar", subject="{instrumento} - {indicador}", default=True,
    blocks=(
        Block("texto", "Estimados(as):"),
        Block("texto", "Plazo: {vencimiento} ({plazo}). Siguen pendientes estos medios de verificación:"),
        Block("medios"),
        Block("nota"),
        Block("boton", "Entregar"),
        Block("carpeta"),
        Block("texto", "Para marcar la entrega debes iniciar sesión con tu cuenta institucional."),
    ))

DEFAULT_REJECTION = TemplateData(
    kind=TemplateKind.REJECTION.value, name="Estándar", subject="Entrega rechazada: {indicador}", default=True,
    blocks=(
        Block("texto", "Estimados(as):"),
        Block("texto", "Se rechazó la entrega de estos medios de verificación:"),
        Block("medios"),
        Block("nota"),
        Block("boton", "Corregir y entregar"),
        Block("texto", "Seguirán llegando recordatorios hasta que se apruebe."),
    ))
