"""Contrato de datos del módulo reminders (ADR-022).

Solo enum, constantes y tipos: sin db_service, sin fastapi y sin lógica (`01-arquitectura.md`, capas).
Las reglas viven en `reminders_rules.py` y la presentación del correo en `reminders_templates.py`.
Los modelos de entrada y salida de la API se agregan con el controller (segmento S3).
"""
from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

PLATFORM_ID = "recordatorios"
TIMEZONE = "America/Santiago"

# Colecciones del módulo (ADR-022, punto 1). Todas con prefijo para no chocar con nombres genéricos.
C_REMINDERS = "reminders"
C_DELIVERIES = "reminder_deliveries"
C_NOTICE_LOG = "reminder_notice_log"
C_HOLIDAYS = "reminder_holidays"
C_INSTRUMENTS = "reminder_instruments"
C_TEAMS = "reminder_teams"
C_INDICATORS = "reminder_indicators"
C_DIRECTORY = "reminder_directory"
C_GROUPS = "reminder_groups"
C_TEMPLATES = "reminder_templates"
COLLECTIONS = (C_REMINDERS, C_DELIVERIES, C_NOTICE_LOG, C_HOLIDAYS, C_INSTRUMENTS, C_TEAMS, C_INDICATORS,
               C_DIRECTORY, C_GROUPS, C_TEMPLATES)

# Límites de texto y de calendario. Si cambian, cambian también el formulario y `REGLAS.md`.
NOTE_MAX = 300                 # comentario adicional del aviso
OBSERVATION_MIN = 5            # observación al rechazar
OBSERVATION_MAX = 300
FINAL_WINDOW_DAYS = 5          # días hábiles con aviso diario, terminando en la fecha límite
ALERT_DAYS = 5                 # «en alerta»: abierto y a 5 días hábiles o menos (o vencido)
# ⚠️ NO VERIFICADO: tope real de destinatarios de SMTP o Gmail por mensaje; 50 es un límite propio y prudente.
MAX_RECIPIENTS = 50


class Role(str, Enum):
    """Roles de la plataforma `recordatorios`. Se conceden solo desde Usuarios (ADR-022, punto 5)."""
    ADMIN = "admin"
    EDITOR = "editor"
    VIEWER = "viewer"


class Action(str, Enum):
    """Acciones que dependen del rol. Marcar una entrega no está aquí: depende de ser destinatario."""
    VIEW_PANEL = "view_panel"                  # panel, gráficos, todos los recordatorios (solo lectura)
    MANAGE_REMINDERS = "manage_reminders"      # crear, editar, cancelar, «enviar ahora», buscar en el directorio
    REVIEW_DELIVERIES = "review_deliveries"    # aprobar, rechazar, reabrir
    MANAGE_GROUPS = "manage_groups"            # grupos de acceso rápido
    USE_TEMPLATES = "use_templates"            # listar las plantillas activas para elegir una
    MANAGE_TEMPLATES = "manage_templates"      # crear, editar, activar, marcar predeterminada
    MANAGE_CATALOG = "manage_catalog"          # renombrar y activar indicadores y MdV
    MANAGE_HOLIDAYS = "manage_holidays"
    MANAGE_DIRECTORY = "manage_directory"


class DeliveryStatus(str, Enum):
    """Estado de la entrega de un MdV dentro de un recordatorio (uno por par recordatorio-MdV)."""
    PENDING = "pending"            # aún no se entrega
    UNDER_REVIEW = "under_review"  # un destinatario la marcó como entregada
    APPROVED = "approved"          # el editor la aprobó (puede reabrirse)
    REJECTED = "rejected"          # devuelta con observación: vuelve a los avisos
    CANCELLED = "cancelled"        # se quitó del recordatorio (solo si estaba pendiente)


class ReminderStatus(str, Enum):
    """Estado DERIVADO del recordatorio. Nunca se guarda."""
    ALERT = "alert"        # hay MdV abiertos y quedan 5 días hábiles o menos, o ya venció
    PENDING = "pending"    # hay MdV abiertos y aún hay plazo
    REVIEW = "review"      # nada abierto, pero hay MdV por revisar
    DONE = "done"          # todo aprobado
    CANCELLED = "cancelled"


class NoticeType(str, Enum):
    FIRST = "first"
    SECOND = "second"
    FINAL = "final"        # ventana final, un correo por día hábil
    OVERDUE = "overdue"    # pasada la fecha límite, un correo por día hábil
    MANUAL = "manual"      # «enviar ahora»; cuenta como el correo del día
    REVIEW = "review"      # aviso a quienes revisan: alguien entregó (R45); no cuenta como correo del día


class DirectoryKind(str, Enum):
    PERSON = "persona"     # inicia sesión y se sugiere en el autocompletado
    GROUP = "grupo"        # alias de grupo: recibe correo, no inicia sesión, no se sugiere


class TemplateKind(str, Enum):
    NOTICE = "aviso"
    REJECTION = "rechazo"


class BlockType(str, Enum):
    TEXT = "texto"
    MDVS = "medios"
    NOTE = "nota"          # comentario adicional (aviso) u observación (rechazo)
    BUTTON = "boton"
    FOLDER = "carpeta"


# Variables que admite una plantilla. Es una lista cerrada: una desconocida no se guarda.
# Un correo va a todos los destinatarios a la vez: no hay variable con el nombre de una persona ni de un equipo;
# el saludo es genérico («Estimados(as):»).
TEMPLATE_VARIABLES = ("instrumento", "indicador", "vencimiento", "dias_habiles", "plazo")


# ---------------------------------------------------------------------------------------- cuerpos de la API

def _iso(v: str) -> str:
    try:
        date.fromisoformat(v)
    except (TypeError, ValueError):
        raise ValueError("debe ser una fecha ISO válida (AAAA-MM-DD)")
    return v


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ReminderCreate(_Body):
    teams: List[str] = Field(..., max_length=20)
    indicator_id: str = Field(..., max_length=40)
    mdv_ids: List[str] = Field(..., max_length=40)
    to: List[str] = Field(..., max_length=60)
    cc: List[str] = Field(default_factory=list, max_length=60)
    first_on: str
    second_on: str
    due_on: str
    drive_url: str = Field(..., max_length=500)
    template_id: str = Field(..., max_length=40)
    note: str = Field(default="", max_length=1000)         # el límite real (300) lo aplica R21 con su código
    send_now: bool = False                                  # «crear y enviar ahora»

    _dates = field_validator("first_on", "second_on", "due_on")(lambda cls, v: _iso(v))


class ReminderUpdate(_Body):
    """Todo opcional. El indicador no se puede cambiar (R23)."""
    mdv_ids: Optional[List[str]] = Field(None, max_length=40)
    to: Optional[List[str]] = Field(None, max_length=60)
    cc: Optional[List[str]] = Field(None, max_length=60)
    first_on: Optional[str] = None
    second_on: Optional[str] = None
    due_on: Optional[str] = None
    drive_url: Optional[str] = Field(None, max_length=500)
    template_id: Optional[str] = Field(None, max_length=40)
    note: Optional[str] = Field(None, max_length=1000)

    _dates = field_validator("first_on", "second_on", "due_on")(lambda cls, v: v if v is None else _iso(v))


class DeliveryIds(_Body):
    delivery_ids: List[str] = Field(..., min_length=1, max_length=40)


class MarkBody(DeliveryIds):
    """R43: quién entregó el archivo. Si falta, es quien marca; si viene, debe ser destinatario (lo valida la regla)."""
    delivered_by: Optional[str] = Field(None, max_length=254)


class RejectBody(DeliveryIds):
    observation: str = Field(..., max_length=1000)          # el rango real (5-300) lo aplica R07 con su código
    template_id: Optional[str] = Field(None, max_length=40)


class CatalogPatch(_Body):
    name: Optional[str] = Field(None, min_length=1, max_length=300)
    active: Optional[bool] = None


class GroupBody(_Body):
    name: str = Field(..., min_length=1, max_length=60)
    emails: List[str] = Field(..., min_length=1, max_length=60)


class BlockBody(_Body):
    type: str = Field(..., max_length=20)
    value: str = Field(default="", max_length=1000)


class TemplateBody(_Body):
    kind: str = Field(..., max_length=20)
    name: str = Field(..., max_length=100)
    subject: str = Field(..., max_length=300)
    blocks: List[BlockBody] = Field(..., max_length=40)
    active: bool = True
    default: bool = False


class HolidayBody(_Body):
    date: str
    name: str = Field(default="", max_length=100)

    _date = field_validator("date")(lambda cls, v: _iso(v))
