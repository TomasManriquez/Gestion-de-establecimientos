"""Reglas de negocio PURAS del módulo reminders (ADR-022, puntos 2 a 8 y 13).

Sin MongoDB, sin correo, sin FastAPI y sin reloj: todo lo que depende del mundo (hoy, feriados, catálogo,
qué MdV están ocupados) entra por parámetro, así que se prueban sin mocks. Es una excepción deliberada a las
tres capas, registrada en ADR-022 punto 10. Cada regla lleva el identificador de `REGLAS.md` (R##).

Los errores son `ReminderError` con un `code` estable; el controller los traduce a HTTP.
"""
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from app.reminders.reminders_entity import (
    ALERT_DAYS, FINAL_WINDOW_DAYS, MAX_RECIPIENTS, NOTE_MAX, OBSERVATION_MAX, OBSERVATION_MIN, TIMEZONE,
    Action, DeliveryStatus, NoticeType, ReminderStatus, Role,
)

S = DeliveryStatus


class ReminderError(Exception):
    """Regla de negocio incumplida. `code` es estable y lo traduce el controller; el mensaje no se muestra."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


# ===================================================================== accesos (R01-R04)

# R01. Matriz de la plataforma `recordatorios`. Sin rol no hay ninguna acción de esta tabla.
PERMISSIONS: Dict[Action, FrozenSet[Role]] = {
    Action.VIEW_PANEL: frozenset({Role.ADMIN, Role.EDITOR, Role.VIEWER}),
    Action.MANAGE_REMINDERS: frozenset({Role.ADMIN, Role.EDITOR}),
    Action.REVIEW_DELIVERIES: frozenset({Role.ADMIN, Role.EDITOR}),
    Action.MANAGE_GROUPS: frozenset({Role.ADMIN, Role.EDITOR}),
    Action.USE_TEMPLATES: frozenset({Role.ADMIN, Role.EDITOR}),
    Action.MANAGE_TEMPLATES: frozenset({Role.ADMIN}),
    Action.MANAGE_CATALOG: frozenset({Role.ADMIN}),
    Action.MANAGE_HOLIDAYS: frozenset({Role.ADMIN}),
    Action.MANAGE_DIRECTORY: frozenset({Role.ADMIN}),
}


def can(role: Optional[str], action: Action) -> bool:
    """R01. ¿El rol de la plataforma permite la acción? Un rol desconocido o ausente no permite nada."""
    try:
        return Role(role) in PERMISSIONS[action]
    except ValueError:
        return False


def _norm(email: str) -> str:
    return (email or "").strip().casefold()


def is_recipient(email: str, to: Iterable[str], cc: Iterable[str]) -> bool:
    """R02. Destinatario = su correo está en `to` o en `cc` del recordatorio, sin distinguir mayúsculas."""
    e = _norm(email)
    return bool(e) and any(_norm(x) == e for x in list(to) + list(cc))


def can_view_reminder(role: Optional[str], email: str, to: Iterable[str], cc: Iterable[str]) -> bool:
    """R03. Ve el detalle quien tiene rol en la plataforma (cualquiera) o es destinatario sin rol."""
    return can(role, Action.VIEW_PANEL) or is_recipient(email, to, cc)


def resolve_deliverer(marker: str, declared: Optional[str], to: Iterable[str], cc: Iterable[str]) -> str:
    """R43. Quién entregó el archivo: por defecto quien marca; si se indica otra persona debe ser destinataria del
    recordatorio. Quien marca queda siempre registrado aparte (`history.by`), así que lo declarado no suplanta la sesión."""
    who = _norm(declared) if declared and declared.strip() else _norm(marker)
    if not is_recipient(who, to, cc):
        raise ReminderError("invalid_deliverer")
    return who


def can_mark(email: str, to: Iterable[str], cc: Iterable[str]) -> bool:
    """R04. Marca una entrega solo un destinatario; el rol no la da ni la quita."""
    return is_recipient(email, to, cc)


# ===================================================================== entregas (R05-R09)

OPEN_STATUSES = frozenset({S.PENDING, S.REJECTED})                     # R05: entran en los avisos
HOLDING_STATUSES = frozenset({S.PENDING, S.UNDER_REVIEW, S.REJECTED})  # R08: ocupan el MdV

RECIPIENT = "recipient"
REVIEWER = "reviewer"

# R06. Transiciones permitidas y quién las hace. Todo lo demás es inválido.
TRANSITIONS: Dict[Tuple[DeliveryStatus, DeliveryStatus], str] = {
    (S.PENDING, S.UNDER_REVIEW): RECIPIENT,     # marcar entregado
    (S.REJECTED, S.UNDER_REVIEW): RECIPIENT,    # volver a entregar tras un rechazo
    (S.UNDER_REVIEW, S.APPROVED): REVIEWER,     # aprobar
    (S.UNDER_REVIEW, S.REJECTED): REVIEWER,     # rechazar (con observación, R07)
    (S.APPROVED, S.UNDER_REVIEW): REVIEWER,     # reabrir, en cualquier caso (decisión del 2026-11-19)
    (S.PENDING, S.CANCELLED): REVIEWER,         # quitar el MdV del recordatorio (solo si está pendiente)
}


def check_transition(current: DeliveryStatus, target: DeliveryStatus, actor: str) -> None:
    """R06. Lanza `invalid_transition` si el paso no existe y `forbidden_transition` si lo intenta otro actor."""
    expected = TRANSITIONS.get((current, target))
    if expected is None:
        raise ReminderError("invalid_transition", f"{current.value} -> {target.value}")
    if expected != actor:
        raise ReminderError("forbidden_transition", f"{current.value} -> {target.value} es de {expected}")


def validate_observation(text: Optional[str]) -> str:
    """R07. Rechazar exige una observación de 5 a 300 caracteres (sin contar espacios de los extremos)."""
    t = (text or "").strip()
    if len(t) < OBSERVATION_MIN:
        raise ReminderError("observation_required")
    if len(t) > OBSERVATION_MAX:
        raise ReminderError("observation_too_long")
    return t


def holds_mdv(status: DeliveryStatus, reminder_cancelled: bool) -> bool:
    """R08. Una entrega ocupa su MdV mientras está abierta o en revisión y el recordatorio no está cancelado.
    Una aprobada lo libera (el MdV puede pedirse en otro período); reabrirla vuelve a ocuparlo."""
    return not reminder_cancelled and status in HOLDING_STATUSES


def check_reopen(held_elsewhere: bool) -> None:
    """R09. Reabrir un aprobado vuelve a ocupar el MdV: no se puede si otro recordatorio activo ya lo tiene."""
    if held_elsewhere:
        raise ReminderError("mdv_taken")


def check_reminder_not_cancelled(cancelled: bool) -> None:
    """R06. Un recordatorio cancelado no admite marcas, revisiones ni ediciones."""
    if cancelled:
        raise ReminderError("reminder_cancelled")


# ===================================================================== calendario (R10-R14)

def today_in_santiago(now: datetime) -> date:
    """R10. «Hoy» es la fecha en America/Santiago del instante recibido (con zona horaria)."""
    if now.tzinfo is None:
        raise ValueError("now debe traer zona horaria")
    return now.astimezone(ZoneInfo(TIMEZONE)).date()


def is_business_day(d: date, holidays: Set[date]) -> bool:
    """R11. Día hábil: lunes a viernes y no feriado (los feriados los mantiene `admin`)."""
    return d.weekday() < 5 and d not in holidays


def business_days_left(today: date, due: date, holidays: Set[date]) -> int:
    """R12. Días hábiles después de hoy hasta la fecha límite inclusive. Negativo si ya venció: cuántos días
    hábiles pasaron desde la fecha límite (sin contarla) hasta hoy inclusive. 0 = vence hoy."""
    if due >= today:
        a, b, sign = today, due, 1
    else:
        a, b, sign = due, today, -1
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if is_business_day(d, holidays):
            n += 1
    return sign * n


def plazo_text(days_left: int) -> str:
    """R12. Texto de la variable `{plazo}`."""
    if days_left > 1:
        return f"quedan {days_left} días hábiles"
    if days_left == 1:
        return "queda 1 día hábil"
    if days_left == 0:
        return "vence hoy"
    if days_left == -1:
        return "venció hace 1 día hábil"
    return f"venció hace {-days_left} días hábiles"


def final_window(due: date, holidays: Set[date]) -> Tuple[date, ...]:
    """R13. Los últimos 5 días hábiles que terminan en la fecha límite (inclusive), del más antiguo al último."""
    out: List[date] = []
    d = due
    while len(out) < FINAL_WINDOW_DAYS:
        if is_business_day(d, holidays):
            out.append(d)
        d -= timedelta(days=1)
    return tuple(reversed(out))


def notice_for(today: date, *, first: date, second: date, due: date, holidays: Set[date],
               last_notice_on: Optional[date], has_open: bool, cancelled: bool, first_sent: bool = False) -> Optional[NoticeType]:
    """R13. Aviso automático que toca hoy, o `None`. Máximo uno por día y por recordatorio; nunca en días no
    hábiles; nunca si está cancelado o no queda nada abierto (lo en revisión no se recuerda). Después de la
    fecha límite sigue uno por día hábil, como vencido, hasta cumplir o cancelar. Si el segundo aviso cae dentro
    de la ventana final, sale como aviso urgente (`FINAL`). El segundo aviso es de su fecha: un «enviar ahora»
    anterior no lo reemplaza (R14). En cambio, un «enviar ahora» hecho antes de la primera fecha **sí es** el primer
    aviso (`first_sent`, R44): ese día no sale otro."""
    if cancelled or not has_open or last_notice_on == today or not is_business_day(today, holidays):
        return None
    if today < first:
        return None
    if today == first:
        return None if first_sent else NoticeType.FIRST
    in_window = today in final_window(due, holidays)
    if today == second:
        return NoticeType.FINAL if in_window else NoticeType.SECOND
    if today > due:
        return NoticeType.OVERDUE
    if in_window:
        return NoticeType.FINAL
    return None


def check_manual_send(*, has_open: bool, cancelled: bool) -> NoticeType:
    """R14. «Enviar ahora» se permite cualquier día y aunque ya haya salido un aviso hoy (es la excepción), pero
    cuenta como el correo del día: después, `notice_for` devuelve `None` hasta mañana. **No reemplaza al segundo
    aviso**: si se envía entre el primero y el segundo, el segundo sale igual en su fecha (salvo que se envíe ese mismo
    día: un correo por día). Si se envía **antes de la
    primera fecha**, es el primer aviso (R44)."""
    check_reminder_not_cancelled(cancelled)
    if not has_open:
        raise ReminderError("nothing_to_send")
    return NoticeType.MANUAL


def derive_status(statuses: Iterable[DeliveryStatus], *, cancelled: bool, days_left: int) -> ReminderStatus:
    """R15. Estado del recordatorio, derivado de sus entregas. Las canceladas no cuentan."""
    if cancelled:
        return ReminderStatus.CANCELLED
    live = [s for s in statuses if s != S.CANCELLED]
    if not live:
        return ReminderStatus.CANCELLED
    if any(s in OPEN_STATUSES for s in live):
        return ReminderStatus.ALERT if days_left <= ALERT_DAYS else ReminderStatus.PENDING
    if any(s == S.UNDER_REVIEW for s in live):
        return ReminderStatus.REVIEW
    return ReminderStatus.DONE


# ===================================================================== formulario (R16-R24)

_ADDRESS_RE = re.compile(r'^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$')


@dataclass(frozen=True)
class MdvView:
    id: str
    text: str
    active: bool = True


@dataclass(frozen=True)
class IndicatorView:
    id: str
    name: str
    team_slugs: Tuple[str, ...]
    mdvs: Tuple[MdvView, ...]
    active: bool = True
    instrument: str = ""             # sigla del instrumento (se copia al recordatorio)

    def offerable_mdvs(self) -> Tuple[MdvView, ...]:
        return tuple(m for m in self.mdvs if m.active)


@dataclass(frozen=True)
class TemplateRef:
    id: str
    kind: str
    active: bool


@dataclass(frozen=True)
class Recipients:
    to: Tuple[str, ...]
    cc: Tuple[str, ...]
    warnings: Tuple[Tuple[str, str], ...] = ()      # (código, correo): external_domain, group_alias


def offerable_indicators(indicators: Sequence[IndicatorView], teams: Sequence[str]) -> List[IndicatorView]:
    """R16. El formulario parte por el equipo: ofrece los indicadores activos de alguno de los equipos elegidos
    que tengan al menos un MdV activo (los 84-89 sin MdV no aparecen hasta que se les cargue uno)."""
    wanted = set(teams)
    return [i for i in indicators if i.active and wanted.intersection(i.team_slugs) and i.offerable_mdvs()]


def check_mdv_selection(indicator: IndicatorView, mdv_ids: Sequence[str], held: Set[str]) -> Tuple[str, ...]:
    """R17. Al menos un MdV, sin repetir, todos activos y del indicador, y ninguno ocupado (R08)."""
    if not mdv_ids:
        raise ReminderError("mdv_required")
    if len(set(mdv_ids)) != len(mdv_ids):
        raise ReminderError("mdv_duplicated")
    valid = {m.id for m in indicator.offerable_mdvs()}
    for m in mdv_ids:
        if m not in valid:
            raise ReminderError("mdv_not_in_indicator", m)
        if m in held:
            raise ReminderError("mdv_taken", m)
    return tuple(mdv_ids)


def check_dates(first: date, second: date, due: date, *, today: date, holidays: Set[date],
                first_unchanged: bool = False, second_unchanged: bool = False) -> None:
    """R18. Primer aviso posterior a hoy (también con «crear y enviar ahora»), segundo posterior al primero,
    fecha límite no anterior al segundo; las tres en día hábil. Al editar, una fecha que no cambió puede haber
    quedado en el pasado."""
    for name, d, unchanged in (("first", first, first_unchanged), ("second", second, second_unchanged)):
        if not unchanged and d <= today:
            raise ReminderError(f"{name}_not_after_today")
    if second <= first:
        raise ReminderError("second_not_after_first")
    if due < second:
        raise ReminderError("due_before_second")
    for name, d in (("first", first), ("second", second), ("due", due)):
        if not is_business_day(d, holidays):
            raise ReminderError(f"{name}_not_business_day")


def normalize_recipients(to: Sequence[str], cc: Sequence[str], *, allowed_domains: Sequence[str],
                         group_emails: Set[str]) -> Recipients:
    """R19. Correos válidos, sin repetir (sin distinguir mayúsculas), un CC no repite un Para, al menos un Para
    y como máximo 50 en total. Advierte (no bloquea) un correo de otro dominio, que recibe pero no puede
    marcar, y un alias de grupo, que no inicia sesión."""
    domains = {d.casefold() for d in allowed_domains}
    groups = {_norm(g) for g in group_emails}
    seen: Set[str] = set()

    def clean(values: Sequence[str]) -> List[str]:
        out = []
        for raw in values:
            e = _norm(raw)
            if not _ADDRESS_RE.match(e):
                raise ReminderError("invalid_email", raw)
            if e not in seen:
                seen.add(e)
                out.append(e)
        return out

    to_c = clean(to)
    cc_c = clean(cc)
    if not to_c:
        raise ReminderError("recipients_required")
    if len(to_c) + len(cc_c) > MAX_RECIPIENTS:
        raise ReminderError("too_many_recipients")
    warnings: List[Tuple[str, str]] = []
    for e in to_c + cc_c:
        if e.rpartition("@")[2] not in domains:
            warnings.append(("external_domain", e))
        elif e in groups:
            warnings.append(("group_alias", e))
    return Recipients(tuple(to_c), tuple(cc_c), tuple(warnings))


def check_drive_url(url: Optional[str]) -> str:
    """R20. Carpeta obligatoria: enlace https de drive.google.com."""
    u = (url or "").strip()
    parsed = urlparse(u)
    if parsed.scheme != "https" or parsed.hostname != "drive.google.com" or len(parsed.path) <= 1:
        raise ReminderError("invalid_drive_url")
    return u


def check_note(note: Optional[str]) -> str:
    """R21. Comentario adicional opcional, de 300 caracteres como máximo."""
    n = (note or "").strip()
    if len(n) > NOTE_MAX:
        raise ReminderError("note_too_long")
    return n


def check_template_choice(template: Optional[TemplateRef], kind: str) -> None:
    """R22. Se elige una plantilla activa del tipo que corresponde (aviso al crear, rechazo al rechazar)."""
    if template is None or template.kind != kind:
        raise ReminderError("template_not_found")
    if not template.active:
        raise ReminderError("template_inactive")


def check_teams(teams: Sequence[str], indicator: IndicatorView) -> Tuple[str, ...]:
    """R16. Al menos un equipo, y el indicador debe ser de alguno de ellos."""
    if not teams:
        raise ReminderError("team_required")
    if not set(teams).intersection(indicator.team_slugs):
        raise ReminderError("indicator_not_in_teams")
    if not indicator.active or not indicator.offerable_mdvs():
        raise ReminderError("indicator_not_offerable")
    return tuple(dict.fromkeys(teams))


@dataclass(frozen=True)
class MdvPlan:
    add: Tuple[str, ...] = ()
    cancel: Tuple[str, ...] = ()


def plan_mdv_changes(current: Dict[str, DeliveryStatus], wanted: Sequence[str], indicator: IndicatorView,
                     held_elsewhere: Set[str]) -> MdvPlan:
    """R23. Al editar: se puede agregar un MdV activo y libre del mismo indicador y quitar uno solo si está
    pendiente (pasa a cancelado). No se puede dejar el recordatorio sin MdV. El indicador no cambia."""
    live = {m for m, st in current.items() if st != S.CANCELLED}
    wanted_set = set(wanted)
    if not wanted_set:
        raise ReminderError("mdv_required")
    valid = {m.id for m in indicator.offerable_mdvs()}
    add = []
    for m in wanted:
        if m in live:
            continue
        if m not in valid:
            raise ReminderError("mdv_not_in_indicator", m)
        if m in held_elsewhere:
            raise ReminderError("mdv_taken", m)
        add.append(m)
    cancel = []
    for m in sorted(live - wanted_set):
        if current[m] != S.PENDING:
            raise ReminderError("mdv_not_removable", m)
        cancel.append(m)
    return MdvPlan(tuple(add), tuple(cancel))


@dataclass(frozen=True)
class ReminderDraft:
    teams: Tuple[str, ...]
    indicator_id: str
    mdv_ids: Tuple[str, ...]
    to: Tuple[str, ...]
    cc: Tuple[str, ...]
    first: date
    second: date
    due: date
    drive_url: str
    template_id: str
    note: str = ""


@dataclass(frozen=True)
class CleanReminder:
    """Lo que el service guarda: incluye la copia del texto del catálogo (R24)."""
    teams: Tuple[str, ...]
    indicator_id: str
    indicator_name: str
    mdvs: Tuple[MdvView, ...]
    recipients: Recipients
    first: date
    second: date
    due: date
    drive_url: str
    template_id: str
    note: str
    warnings: Tuple[Tuple[str, str], ...] = field(default=())
    instrument: str = ""


def validate_new_reminder(draft: ReminderDraft, *, today: date, holidays: Set[date], indicator: Optional[IndicatorView],
                          held_mdvs: Set[str], template: Optional[TemplateRef], allowed_domains: Sequence[str],
                          group_emails: Set[str]) -> CleanReminder:
    """R16-R22 y R24 juntas, en el orden del formulario. Devuelve el recordatorio limpio o lanza el primer error."""
    if indicator is None or indicator.id != draft.indicator_id:
        raise ReminderError("indicator_not_found")
    teams = check_teams(draft.teams, indicator)
    mdv_ids = check_mdv_selection(indicator, draft.mdv_ids, held_mdvs)
    recipients = normalize_recipients(draft.to, draft.cc, allowed_domains=allowed_domains, group_emails=group_emails)
    check_dates(draft.first, draft.second, draft.due, today=today, holidays=holidays)
    drive = check_drive_url(draft.drive_url)
    check_template_choice(template, "aviso")
    note = check_note(draft.note)
    by_id = {m.id: m for m in indicator.mdvs}
    return CleanReminder(
        teams=teams, indicator_id=indicator.id, indicator_name=indicator.name,
        mdvs=tuple(MdvView(m, by_id[m].text) for m in mdv_ids),     # R24: copia del texto vigente
        recipients=recipients, first=draft.first, second=draft.second, due=draft.due,
        drive_url=drive, template_id=draft.template_id, note=note, warnings=recipients.warnings,
        instrument=indicator.instrument)
