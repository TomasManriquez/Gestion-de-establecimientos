"""Job diario de recordatorios (ADR-022, punto 9). Lo dispara el cron del HOST; no hay scheduler dentro del proceso.

    docker compose exec -T backend python scripts/run_reminders_job.py

Envía a cada recordatorio el aviso que toca hoy (primer aviso, segundo, ventana final o vencido; máximo uno por
día y solo en días hábiles). Es idempotente: correrlo dos veces el mismo día no duplica correos, porque cada
recordatorio reserva su correo del día antes de enviar. Un recordatorio que falla no frena a los demás.

Imprime un resumen JSON. Código de salida 0 si todo salió bien (aunque no haya nada que enviar) y 1 si algún
recordatorio falló, para que el cron lo registre. Usa la misma configuración que la app (MONGODB_URL,
DATABASE_NAME, MAIL_MODE, PUBLIC_BASE_URL…). Ejemplo de crontab del host (lunes a viernes, 07:30 hora de Chile;
el propio job decide si hoy es día hábil, así que también es seguro correrlo todos los días):

    30 7 * * 1-5  cd /ruta/al/repo && docker compose -f docker-compose.prod.yml exec -T backend python scripts/run_reminders_job.py >> /var/log/reminders-job.log 2>&1
"""
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from app.config import settings  # noqa: E402
from app.database.database_service import db_service  # noqa: E402
from app.reminders import reminders_service  # noqa: E402


async def main() -> int:
    client = AsyncIOMotorClient(settings.MONGODB_URL)
    db_service.client, db_service.db = client, client[settings.DATABASE_NAME]
    try:
        summary = await reminders_service.run_daily(datetime.now(timezone.utc))
    finally:
        client.close()
    print(json.dumps(summary, ensure_ascii=False))
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
