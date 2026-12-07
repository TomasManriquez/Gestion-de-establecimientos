"""
mail_service.py — envío de correo (ADR-012). Infraestructura, no dominio.

Un único método público, `send(to, subject, html, text, cc=None)`. No hay endpoint que lo exponga: lo
invoca el código de dominio con el correo tomado del documento del usuario (alta, reenvío y
restablecimiento) o de un recordatorio ya guardado (ADR-022), para que la casilla del SLEP no sea
un relay abierto. `to` es una dirección o una lista; `cc`, una lista opcional.

Tres modos (`MAIL_MODE`):
  - `smtp`    : SMTP con contraseña de aplicación (ADR-017), el de producción. `smtplib` de la
                biblioteca estándar en un hilo (la llamada es bloqueante); TLS siempre.
  - `gmail`   : Gmail API (`users.messages.send`) con el refresh token de la casilla remitente.
                El access token se renueva con una petición a `oauth2.googleapis.com/token`.
  - `console` : escribe el mensaje, con su enlace, en el log. Solo desarrollo (la configuración
                rechaza este modo si PUBLIC_BASE_URL no es localhost).

Los errores son `MailError` con un `code` estable que se guarda en `users.invitation.last_error`.
Nunca llevan el cuerpo de la respuesta del servidor ni credenciales.
"""
import asyncio
import base64
import logging
import re
import smtplib
import ssl
import time
from email.message import EmailMessage
from typing import Iterable, List, Optional, Union

import httpx

from app.config import Settings, settings as default_settings

logger = logging.getLogger("mail")

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.send"
HTTP_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
SMTP_TIMEOUT_SECONDS = 20.0
SMTP_IMPLICIT_TLS_PORT = 465
TOKEN_SKEW_SECONDS = 60

# Una sola dirección: sin nombre visible ni separadores, para que un valor no pueda colar más destinatarios.
_ADDRESS_RE = re.compile(r'^[^@\s<>,;"]+@[^@\s<>,;"]+\.[^@\s<>,;"]+$')


class MailError(Exception):
    """Fallo de envío. `code` es estable y apto para mostrarse al admin; el mensaje, no."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _addresses(value: Union[str, Iterable[str], None]) -> List[str]:
    """Direcciones válidas, sin repetir (sin distinguir mayúsculas) y en el orden recibido."""
    items = [value] if isinstance(value, str) else list(value or [])
    out: List[str] = []
    for item in items:
        if not isinstance(item, str) or "\r" in item or "\n" in item or not _ADDRESS_RE.match(item.strip()):
            raise MailError("invalid_message")
        address = item.strip()
        if address.casefold() not in {a.casefold() for a in out}:
            out.append(address)
    return out


class MailService:
    def __init__(self, cfg: Optional[Settings] = None, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._cfg = cfg or default_settings
        self._transport = transport
        self._access_token: Optional[str] = None
        self._expires_at: float = 0.0
        self._lock = asyncio.Lock()

    async def send(self, to: Union[str, Iterable[str]], subject: str, html: str, text: str,
                   cc: Optional[Iterable[str]] = None) -> None:
        if "\r" in subject or "\n" in subject:
            raise MailError("invalid_message")
        recipients = _addresses(to)
        if not recipients:
            raise MailError("invalid_message")
        taken = {a.casefold() for a in recipients}
        copies = [a for a in _addresses(cc) if a.casefold() not in taken]   # quien ya va en Para no repite en CC
        if self._cfg.MAIL_MODE == "console":
            logger.info("[MAIL console] to=%s cc=%s subject=%s\n%s", ", ".join(recipients), ", ".join(copies),
                        subject, text)
            return
        smtp = self._cfg.MAIL_MODE == "smtp"
        message = EmailMessage()
        message["From"] = self._cfg.SMTP_SENDER_ADDRESS if smtp else self._cfg.GMAIL_SENDER_ADDRESS
        message["To"] = ", ".join(recipients)
        if copies:
            message["Cc"] = ", ".join(copies)
        message["Subject"] = subject
        message.set_content(text)
        message.add_alternative(html, subtype="html")
        if smtp:
            await self._send_smtp(message, len(recipients) + len(copies))
            return
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, transport=self._transport) as client:
                for attempt in (1, 2):
                    token = await self._token(client, force=attempt == 2)
                    response = await client.post(
                        SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {token}"}
                    )
                    if response.status_code == 401 and attempt == 1:
                        continue  # el access token pudo caducar o revocarse: renovar una vez
                    break
        except httpx.TimeoutException:
            logger.error("Gmail: tiempo de espera agotado al enviar a %d destinatarios", len(recipients) + len(copies))
            raise MailError("mail_timeout")
        except httpx.HTTPError as exc:
            logger.error("Gmail: error de red (%s)", type(exc).__name__)
            raise MailError("mail_send_failed")
        if response.status_code == 401:
            raise MailError("mail_auth_failed")
        if response.status_code >= 400:
            logger.error("Gmail rechazó el envío: HTTP %s", response.status_code)
            raise MailError("mail_send_failed")

    async def _send_smtp(self, message: EmailMessage, recipient_count: int) -> None:
        try:
            await asyncio.to_thread(self._smtp_deliver, message)
        except smtplib.SMTPAuthenticationError as exc:
            # Contraseña de aplicación revocada o cuenta con la verificación en dos pasos desactivada.
            logger.critical("SMTP: la autenticación fue rechazada (%s). Generar una contraseña de aplicación nueva "
                            "y actualizar SMTP_PASSWORD, o usar MAIL_MODE=gmail (07 §9).", type(exc).__name__)
            raise MailError("mail_auth_failed")
        except TimeoutError:
            logger.error("SMTP: tiempo de espera agotado al enviar a %d destinatarios", recipient_count)
            raise MailError("mail_timeout")
        except (smtplib.SMTPException, ssl.SSLError, OSError) as exc:
            # Solo el tipo de la excepción: sus argumentos pueden traer la respuesta del servidor.
            logger.error("SMTP: fallo de envío (%s)", type(exc).__name__)
            raise MailError("mail_send_failed")

    def _smtp_deliver(self, message: EmailMessage) -> None:
        """Una conexión por mensaje, con TLS verificado. Bloqueante: se ejecuta con `asyncio.to_thread`."""
        cfg = self._cfg
        context = ssl.create_default_context()
        implicit_tls = cfg.SMTP_PORT == SMTP_IMPLICIT_TLS_PORT
        if implicit_tls:
            client = smtplib.SMTP_SSL(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS, context=context)
        else:
            client = smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS)
        with client as session:
            if not implicit_tls:
                session.starttls(context=context)
            session.login(cfg.SMTP_USERNAME, cfg.SMTP_PASSWORD)
            refused = session.send_message(message)
            if refused:      # `send_message` solo lanza si TODOS los destinatarios fallan; los demás quedan aquí
                logger.warning("SMTP: el servidor rechazó %d de los destinatarios", len(refused))

    async def _token(self, client: httpx.AsyncClient, force: bool = False) -> str:
        async with self._lock:
            if not force and self._access_token and time.monotonic() < self._expires_at:
                return self._access_token
            response = await client.post(TOKEN_URL, data={
                "client_id": self._cfg.GOOGLE_CLIENT_ID,
                "client_secret": self._cfg.GOOGLE_CLIENT_SECRET,
                "refresh_token": self._cfg.GMAIL_REFRESH_TOKEN,
                "grant_type": "refresh_token",
            })
            if response.status_code != 200:
                # `invalid_grant`: el consentimiento se revocó (por ejemplo, cambió la clave de la casilla).
                error = ""
                try:
                    error = str(response.json().get("error", ""))
                except ValueError:
                    pass
                logger.critical("Gmail: no se pudo renovar el access token (HTTP %s, error=%s). "
                                "Repetir el consentimiento de la casilla remitente (07 §9).", response.status_code, error)
                self._access_token = None
                raise MailError("mail_auth_failed")
            payload = response.json()
            self._access_token = payload["access_token"]
            self._expires_at = time.monotonic() + max(int(payload.get("expires_in", 3600)) - TOKEN_SKEW_SECONDS, 0)
            return self._access_token


mail_service = MailService()
