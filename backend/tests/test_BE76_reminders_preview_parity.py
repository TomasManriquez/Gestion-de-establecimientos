"""BE76 — la vista previa del frontend (`previewEmail`) y el render del backend deben coincidir en asunto y bloques de
texto, medios y comentario. Los mismos casos (`fixtures/reminders_preview_parity.json`) los verifica `test_FE30_*`."""
import json
from datetime import date
from pathlib import Path

import pytest

from app.reminders.reminders_entity import DeliveryStatus
from app.reminders.reminders_templates import FOOTER, Block, RenderContext, RenderItem, TemplateData, render

CASES = json.loads((Path(__file__).parent / "fixtures" / "reminders_preview_parity.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_BE76_backend_render_matches_the_shared_cases(case):
    t = case["template"]
    template = TemplateData(kind="rechazo", name="t", subject=t["subject"], blocks=tuple(Block(b["type"], b.get("value", "")) for b in t["blocks"]))
    r = case["reminder"]
    ctx = RenderContext(instrument=r["instrument"], indicator=r["indicator_name"], due=date.fromisoformat(r["due_on"]), days_left=r["days_left"],
                        items=tuple(RenderItem(text, DeliveryStatus.UNDER_REVIEW) for text in case["items"]), note=case["note"],
                        drive_url="https://drive.google.com/x", deliver_url="https://x/recordatorios/1")
    subject, _html, text = render(template, ctx)
    parts = text.rstrip("\n").split("\n\n")
    assert parts.pop() == FOOTER
    assert subject == case["expected"]["subject"]
    assert parts == case["expected"]["blocks"]
