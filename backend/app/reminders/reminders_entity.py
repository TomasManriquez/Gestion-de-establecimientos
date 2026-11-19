"""Contrato de datos del módulo reminders (ADR-022).

Solo enum, constantes y tipos: sin db_service, sin fastapi y sin lógica (`01-arquitectura.md`, capas).
Las reglas viven en `reminders_rules.py` y la presentación del correo en `reminders_templates.py`.
Los modelos de entrada y salida de la API se agregan con el controller (segmento S3).
"""
from enum import Enum

PLATFORM_ID = "recordatorios"
TIMEZONE = "America/Santiago"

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
