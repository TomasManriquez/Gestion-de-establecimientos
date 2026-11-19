"""Carga inicial del módulo reminders desde `backend/seed/reminders/` (ADR-022, punto 11).

Se ejecuta a mano con `scripts/load_reminders_data.py` (simulación por defecto, `--apply` para escribir). Es
idempotente e INSERTA SOLO LO QUE FALTA: busca cada elemento por su clave natural (sigla del instrumento, `slug`
del equipo, `legacy_id` del indicador, correo, fecha, `seed_key` del MdV) y nunca pisa lo que alguien ya editó. Un
indicador o un MdV desactivado o renombrado a mano no se vuelve a crear. Recibe la base como parámetro (no usa
`db_service`), así lo prueban los tests con la base simulada y lo usa el script con Motor.

La plataforma `recordatorios` también se inserta aquí: `PLATFORMS_SEED` solo siembra con la colección vacía
(ADR-009), así que no llegaría sola a una base que ya existe.
"""
import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from bson import ObjectId

from app.reminders.reminders_entity import (
    C_DIRECTORY, C_HOLIDAYS, C_INDICATORS, C_INSTRUMENTS, C_TEAMS, C_TEMPLATES, PLATFORM_ID, DirectoryKind,
)
from app.reminders.reminders_templates import DEFAULT_NOTICE, DEFAULT_REJECTION, TemplateData

SEED_DIR = Path(__file__).resolve().parents[2] / "seed" / "reminders"
PLATFORM_DOC = {"_id": PLATFORM_ID, "name": "Recordatorios", "base_url": "https://datos.slepllanquihue.gob.cl",
                "roles": ["admin", "editor", "viewer"], "status": "active"}


class SeedError(Exception):
    pass


@dataclass
class Plan:
    """Lo que falta cargar, por tipo. `ops` son las escrituras en orden; `counts` es lo que se imprime."""
    counts: Dict[str, int] = field(default_factory=dict)
    ops: List[tuple] = field(default_factory=list)       # (colección, "insert"|"push_mdv", datos)

    def add(self, label: str, op: tuple) -> None:
        self.counts[label] = self.counts.get(label, 0) + 1
        self.ops.append(op)

    @property
    def total(self) -> int:
        return len(self.ops)


def load_catalog(seed_dir: Path = SEED_DIR) -> dict:
    with open(seed_dir / "catalog_seed.json", encoding="utf-8") as f:
        return json.load(f)


def load_directory(seed_dir: Path = SEED_DIR) -> List[dict]:
    with open(seed_dir / "directory_seed.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))
    kinds = {k.value for k in DirectoryKind}
    out = []
    for r in rows:
        email, name, kind = r["correo"].strip().casefold(), r["nombre"].strip(), r["tipo"].strip()
        if not email or "@" not in email or kind not in kinds:
            raise SeedError(f"fila inválida en el directorio: {r}")
        out.append({"email": email, "name": name, "kind": kind})
    return out


def mdv_seed_key(indicator_legacy_id: int, mdv: dict, position: int) -> str:
    """Clave natural de un MdV del seed. Dos MdV (indicadores 60 y 71) no traen `legacy_id`: se usa la posición."""
    legacy = mdv.get("legacy_id")
    return f"{indicator_legacy_id}:{legacy}" if legacy is not None else f"{indicator_legacy_id}:n{position}"


def _template_doc(t: TemplateData, now: datetime) -> dict:
    return {"kind": t.kind, "name": t.name, "name_key": t.name.strip().casefold(), "subject": t.subject,
            "blocks": [{"type": b.type, "value": b.value} for b in t.blocks], "active": True, "default": True,
            "created_by": None, "created_at": now, "updated_at": now}


async def plan(db, *, seed_dir: Path = SEED_DIR, now: Optional[datetime] = None) -> Plan:
    """Compara los seeds con la base y arma lo que falta. No escribe nada."""
    now = now or datetime.utcnow()
    catalog, directory = load_catalog(seed_dir), load_directory(seed_dir)
    p = Plan()

    if await db.platforms.find_one({"_id": PLATFORM_ID}) is None:
        p.add("plataforma", ("platforms", "insert", dict(PLATFORM_DOC)))

    have = {d["abbr"] async for d in db[C_INSTRUMENTS].find({}, {"abbr": 1})}
    for i in catalog["instruments"]:
        if i["abbr"] not in have:
            p.add("instrumentos", (C_INSTRUMENTS, "insert", {
                "_id": ObjectId(), "abbr": i["abbr"], "name": i["name"], "legacy_id": i["legacy_id"], "active": True}))

    have = {d["slug"] async for d in db[C_TEAMS].find({}, {"slug": 1})}
    for t in catalog["teams"]:
        if t["slug"] not in have:
            p.add("equipos", (C_TEAMS, "insert", {"_id": ObjectId(), "slug": t["slug"], "name": t["name"], "active": True}))

    # El instrumento de cada indicador se resuelve por su `legacy_id`; los instrumentos que se acaban de planear
    # todavía no tienen `_id` en la base, así que se les asigna uno aquí y se reutiliza.
    inst_ids = {d["legacy_id"]: str(d["_id"]) async for d in db[C_INSTRUMENTS].find({}, {"legacy_id": 1})}
    for op in p.ops:
        if op[0] == C_INSTRUMENTS:
            inst_ids[op[2]["legacy_id"]] = str(op[2]["_id"])
    known_teams = {t["slug"] for t in catalog["teams"]}
    existing = {d["legacy_id"]: d async for d in db[C_INDICATORS].find({"legacy_id": {"$exists": True}})}
    for ind in catalog["indicators"]:
        legacy = ind["legacy_id"]
        if ind["instrument_legacy_id"] not in inst_ids:
            raise SeedError(f"indicador {legacy}: instrumento {ind['instrument_legacy_id']} inexistente")
        unknown = set(ind["team_slugs"]) - known_teams
        if unknown:
            raise SeedError(f"indicador {legacy}: equipos inexistentes {sorted(unknown)}")
        mdvs = [{"id": ObjectId().__str__(), "seed_key": mdv_seed_key(legacy, m, pos), "text": m["text"], "active": True}
                for pos, m in enumerate(ind["verification_means"])]
        if legacy not in existing:
            p.add("indicadores", (C_INDICATORS, "insert", {
                "_id": ObjectId(), "legacy_id": legacy, "instrument_id": inst_ids[ind["instrument_legacy_id"]],
                "team_slugs": list(ind["team_slugs"]), "name": ind["name"], "active": True, "mdvs": mdvs}))
            continue
        keys = {m.get("seed_key") for m in existing[legacy].get("mdvs", [])}
        for m in mdvs:
            if m["seed_key"] not in keys:
                p.add("medios de verificación", (C_INDICATORS, "push_mdv", {"legacy_id": legacy, "mdv": m}))

    have = {d["email"] async for d in db[C_DIRECTORY].find({}, {"email": 1})}
    for d in directory:
        if d["email"] not in have:
            have.add(d["email"])
            p.add("correos", (C_DIRECTORY, "insert", {"_id": ObjectId(), **d, "created_at": now}))

    have = {d["_id"] async for d in db[C_HOLIDAYS].find({}, {"_id": 1})}
    for day in catalog["holidays"]:
        if day not in have:
            p.add("feriados", (C_HOLIDAYS, "insert", {"_id": day, "name": ""}))

    for t in (DEFAULT_NOTICE, DEFAULT_REJECTION):
        if await db[C_TEMPLATES].find_one({"kind": t.kind}) is None:
            p.add("plantillas", (C_TEMPLATES, "insert", {"_id": ObjectId(), **_template_doc(t, now)}))
    return p


async def apply(db, p: Plan) -> int:
    """Ejecuta el plan. Cada escritura se identifica por su clave natural, así que repetirlo no duplica."""
    written = 0
    for collection, op, data in p.ops:
        if op == "insert":
            await db[collection].insert_one(data)
        elif op == "push_mdv":
            await db[collection].update_one({"legacy_id": data["legacy_id"]}, {"$push": {"mdvs": data["mdv"]}})
        written += 1
    return written
