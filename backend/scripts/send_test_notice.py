"""Envía UN correo de prueba con la plantilla de aviso (o de rechazo) a una dirección, para ver cómo llega.

    python scripts/send_test_notice.py persona@slepllanquihue.cl             # aviso
    python scripts/send_test_notice.py persona@slepllanquihue.cl --rechazo   # rechazo

No toca la base de datos ni crea ningún recordatorio: arma datos de ejemplo, usa las plantillas predeterminadas del
código y lo envía con `mail_service` y la configuración del entorno (MAIL_MODE, SMTP_* o GMAIL_*). Con
`MAIL_MODE=console` solo lo escribe en el log. Sirve para comprobar la casilla remitente antes del primer aviso real.
El enlace del botón apunta a `PUBLIC_BASE_URL` + `/recordatorios/ejemplo`, que no existe.
"""
import asyncio
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.mail.mail_service import MailError, mail_service  # noqa: E402
from app.reminders.reminders_entity import DeliveryStatus  # noqa: E402
from app.reminders.reminders_rules import business_days_left  # noqa: E402
from app.reminders.reminders_templates import DEFAULT_NOTICE, DEFAULT_REJECTION, RenderContext, RenderItem, render  # noqa: E402


async def main(to: str, rejection: bool) -> int:
    today, due = date.today(), date.today().replace(day=28)
    items = (RenderItem("Informe de avance", DeliveryStatus.REJECTED if rejection else DeliveryStatus.PENDING),
             RenderItem("Informe de cumplimiento", DeliveryStatus.PENDING if not rejection else DeliveryStatus.REJECTED))
    ctx = RenderContext(
        instrument="CDC", indicator="Porcentaje de funcionarios que ingresan al servicio y que reciben Inducción de manera oportuna",
        due=due, days_left=business_days_left(today, due, set()), items=items,
        note="Mensaje de prueba: este correo no corresponde a un recordatorio real.",
        drive_url="https://drive.google.com/drive/folders/ejemplo", deliver_url=f"{settings.PUBLIC_BASE_URL.rstrip('/')}/recordatorios/ejemplo")
    subject, html, text = render(DEFAULT_REJECTION if rejection else DEFAULT_NOTICE, ctx)
    try:
        await mail_service.send(to=to, subject=f"[PRUEBA] {subject}", html=html, text=text)
    except MailError as exc:
        print(f"No se pudo enviar: {exc.code}")
        return 1
    print(f"Enviado a {to} (modo {settings.MAIL_MODE}).")
    return 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__)
        sys.exit(2)
    sys.exit(asyncio.run(main(args[0], "--rechazo" in sys.argv[1:])))
