"""Price alerts by email, through the user's own mail account."""

from __future__ import annotations

import asyncio
import smtplib
import ssl
from email.message import EmailMessage

from .config import Settings


class MailError(Exception):
    """Safe to show to the user."""


def configured(settings: Settings) -> bool:
    return bool(settings.smtp_host and settings.email_to)


async def send(settings: Settings, subject: str, text: str) -> None:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.email_from or settings.smtp_user or settings.email_to
    message["To"] = settings.email_to
    message.set_content(text)
    try:
        await asyncio.to_thread(_deliver, settings, message)
    except smtplib.SMTPAuthenticationError:
        raise MailError("The mail server refused the user or password. Gmail needs an app password.") from None
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"The email could not be sent ({type(e).__name__}). Check SMTP_HOST and SMTP_PORT.") from None


def _deliver(settings: Settings, message: EmailMessage) -> None:
    # The password only ever travels encrypted: port 465 starts with TLS, any other port must upgrade to it.
    tls = ssl.create_default_context()
    if settings.smtp_port == 465:
        server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20, context=tls)
    else:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20)
    with server:
        if settings.smtp_port != 465:
            server.starttls(context=tls)
        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_password)
        server.send_message(message)
