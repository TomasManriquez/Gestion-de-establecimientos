import logging
from motor.motor_asyncio import AsyncIOMotorClient
from app.config import settings
from app.database import seed_service

# Setup logging
logger = logging.getLogger("database")
logging.basicConfig(level=logging.INFO)

class DatabaseService:
    def __init__(self):
        self.client = None
        self.db = None
    #initialize the database connection
    async def connect(self):
        try:
            self.client = AsyncIOMotorClient(settings.MONGODB_URL)
            self.db = self.client[settings.DATABASE_NAME]
            logger.info(f"Connected to MongoDB at {settings.MONGODB_URL}")
            # Run auto-seed
            await self.seed_if_empty()
            await self.ensure_indexes()
        except Exception as e:
            logger.error(f"Error connecting to MongoDB: {e}")
            raise e

    async def close(self):
        if self.client:
            self.client.close()
            logger.info("Closed MongoDB connection")

    async def seed_if_empty(self):
        """Delega en app.database.seed_service — ver ese módulo para el detalle
        de la descomposición de establishments.json en las tres colecciones."""
        await seed_service.seed_if_empty(self.db)

    async def ensure_indexes(self):
        """BE-01: Crea índices optimizados en todas las colecciones.
        Idempotente: usar create_index() con motor/pymongo es seguro si el índice ya existe."""
        logger.info("Ensuring MongoDB indexes...")

        # Establishments
        await self.db.establishments.create_index("rbd", unique=True, background=True)
        await self.db.establishments.create_index([("comuna", 1), ("area_type", 1)], background=True)
        await self.db.establishments.create_index("name", background=True)
        await self.db.establishments.create_index("general_info.category", background=True)

        # Counterparts
        await self.db.counterparts.create_index("rbd", background=True)
        await self.db.counterparts.create_index([("rbd", 1), ("role", 1)], background=True)

        # Metrics
        await self.db.metrics.create_index([("rbd", 1), ("year", -1)], unique=True, background=True)
        await self.db.metrics.create_index("year", background=True)

        # Users (US-17). `email` es único PARCIAL: el admin legado no tiene correo y dos
        # documentos sin el campo chocarían en un índice único normal.
        await self.db.users.create_index("email", unique=True, background=True,
                                         partialFilterExpression={"email": {"$type": "string"}})
        await self.db.users.create_index("auth_providers.subject", unique=True, background=True,
                                         partialFilterExpression={"auth_providers.subject": {"$type": "string"}})
        await self.db.users.create_index("username", background=True,
                                         partialFilterExpression={"username": {"$type": "string"}})
        await self.db.users.create_index("unit_id", background=True)
        await self.db.users.create_index("rbd", background=True)
        await self.db.users.create_index("positions", background=True)      # multikey
        await self.db.users.create_index("access.platform_id", background=True)
        await self.db.users.create_index("status", background=True)
        await self.db.users.create_index("last_activity_at", background=True)

        # Units (US-08)
        await self.db.units.create_index("code", unique=True, background=True)
        await self.db.units.create_index([("parent_id", 1), ("name", 1)], unique=True, background=True)
        await self.db.units.create_index("ancestors", background=True)      # multikey: subárbol sin recursión
        await self.db.units.create_index("level", background=True)

        # auth_tokens (propiedad de `auth`): un documento por (usuario, propósito), búsqueda por hash,
        # y TTL que borra los vencidos (ADR-012)
        await self.db.auth_tokens.create_index([("user_id", 1), ("purpose", 1)], unique=True, background=True)
        await self.db.auth_tokens.create_index("token_hash", unique=True, background=True)
        await self.db.auth_tokens.create_index("expires_at", expireAfterSeconds=0, background=True)

        # subrogations (propiedad de `units`): por unidad (superposición y listado) y por subrogante («acting»)
        await self.db.subrogations.create_index([("unit_id", 1), ("cancelled_at", 1), ("starts_at", -1)], background=True)
        await self.db.subrogations.create_index("subrogate_user_id", background=True)

        # rate_limits (ADR-014): una clave por contador y TTL que cierra la ventana sola
        await self.db.rate_limits.create_index("key", unique=True, background=True)
        await self.db.rate_limits.create_index("expires_at", expireAfterSeconds=0, background=True)

        # resource_grants (propiedad de `access`, ADR-021): una concesión por (tipo, recurso, sujeto)
        await self.db.resource_grants.create_index(
            [("resource_type", 1), ("resource_id", 1), ("subject_type", 1), ("subject_id", 1)], unique=True, background=True)
        await self.db.resource_grants.create_index([("subject_type", 1), ("subject_id", 1), ("resource_type", 1)], background=True)
        # vault_credentials (propiedad de `vault`, ADR-021): las credenciales de un establecimiento
        await self.db.vault_credentials.create_index([("rbd", 1)], background=True)
        # portal_topics y portal_resources (propiedad de `portal`, ADR-021): hijos de un tema y recursos por tema
        await self.db.portal_topics.create_index([("parent_id", 1)], background=True)
        await self.db.portal_resources.create_index([("topic_id", 1)], background=True)

        # reminders (propiedad de `reminders`, ADR-022). Las garantías de concurrencia viven en estos índices:
        #  - una entrega por (recordatorio, MdV) y UN SOLO recordatorio activo por MdV: el índice único parcial
        #    sobre `mdv_id` solo cuenta las entregas con `holds: true` (abiertas o en revisión);
        #  - una plantilla predeterminada por tipo y un nombre por tipo.
        await self.db.reminders.create_index([("cancelled_at", 1), ("due_on", 1)], background=True)
        await self.db.reminders.create_index("created_by", background=True)
        await self.db.reminder_deliveries.create_index([("reminder_id", 1), ("mdv_id", 1)], unique=True, background=True)
        await self.db.reminder_deliveries.create_index("mdv_id", unique=True, background=True,
                                                       partialFilterExpression={"holds": True})
        await self.db.reminder_notice_log.create_index([("reminder_id", 1), ("at", -1)], background=True)
        await self.db.reminder_instruments.create_index("abbr", unique=True, background=True)
        await self.db.reminder_teams.create_index("slug", unique=True, background=True)
        await self.db.reminder_indicators.create_index("legacy_id", unique=True, background=True,
                                                       partialFilterExpression={"legacy_id": {"$exists": True}})
        await self.db.reminder_indicators.create_index("team_slugs", background=True)      # multikey
        await self.db.reminder_indicators.create_index("mdvs.id", background=True)         # multikey
        await self.db.reminder_directory.create_index("email", unique=True, background=True)
        await self.db.reminder_directory.create_index("kind", background=True)
        await self.db.reminder_groups.create_index("name_key", unique=True, background=True)
        await self.db.reminder_templates.create_index([("kind", 1), ("name_key", 1)], unique=True, background=True)
        await self.db.reminder_templates.create_index("kind", unique=True, background=True,
                                                      partialFilterExpression={"default": True})

        # audit_log (solo de agregado): la consulta habitual es "lo más reciente" y por objeto/actor/lote
        await self.db.audit_log.create_index([("at", -1)], background=True)
        await self.db.audit_log.create_index([("target_type", 1), ("target_id", 1), ("at", -1)], background=True)
        await self.db.audit_log.create_index([("actor_id", 1), ("at", -1)], background=True)
        await self.db.audit_log.create_index("bulk_id", background=True, sparse=True)

        logger.info("MongoDB indexes ensured.")

db_service = DatabaseService()
