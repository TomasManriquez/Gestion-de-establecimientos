"""Carga el catálogo, el directorio, los feriados, las plantillas y la plataforma del módulo reminders (ADR-022).

    python scripts/load_reminders_data.py            # solo cuenta lo que falta (no escribe nada)
    python scripts/load_reminders_data.py --apply    # carga lo que falta

Es idempotente e inserta SOLO lo que falta: no pisa nombres, activaciones ni plantillas editadas a mano. Lee
los seeds de `backend/seed/reminders/` y usa MONGODB_URL y DATABASE_NAME del entorno (mismos nombres que la app).
Para cargar feriados de otro año, agregarlos a `catalog_seed.json` (`holidays`) y volver a correrlo.
Hacer un respaldo antes (`scripts/backup-mongo.sh`). En el contenedor:

    docker compose exec backend python scripts/load_reminders_data.py --apply

NO crea las colecciones ni los índices: eso lo hace la app al arrancar (`ensure_indexes`). Correr la app una vez
antes de `--apply` (o reiniciarla), para que los índices únicos existan cuando se escriba.
"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from app.reminders import reminders_seed  # noqa: E402


async def main(apply: bool) -> int:
    client = AsyncIOMotorClient(os.environ.get("MONGODB_URL", "mongodb://localhost:27017"))
    db = client[os.environ.get("DATABASE_NAME", "slep_llanquihue")]
    try:
        plan = await reminders_seed.plan(db)
    except reminders_seed.SeedError as exc:
        print(f"Seed inválido: {exc}")
        return 1
    if not plan.total:
        print("No falta nada: la base ya tiene todo lo que cargan los seeds.")
        return 0
    for label, n in plan.counts.items():
        print(f"  Falta cargar: {n} {label}")
    if not apply:
        print("Modo simulación: no se escribió nada. Use --apply para cargar.")
        return 0
    written = await reminders_seed.apply(db, plan)
    print(f"Escrituras realizadas: {written}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main("--apply" in sys.argv[1:])))
