import logging
import smtplib
import ssl
from email.message import EmailMessage

from app.core.config import get_settings


class EmailService:
    def __init__(self):
        self.settings = get_settings()
        self.logger = logging.getLogger("email")

    def send_email(self, recipient: str, subject: str, body: str) -> None:
        settings = self.settings
        if not settings.SMTP_HOST or not settings.SMTP_FROM_EMAIL:
            self.logger.warning("email.skipped missing_smtp_config recipient=%s subject=%s", recipient, subject)
            return

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = settings.SMTP_FROM_EMAIL
        message["To"] = recipient
        message.set_content(body)

        try:
            if settings.SMTP_USE_TLS:
                context = ssl.create_default_context()
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                    server.starttls(context=context)
                    if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                        server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                    server.send_message(message)
            else:
                with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
                    if settings.SMTP_USERNAME and settings.SMTP_PASSWORD:
                        server.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
                    server.send_message(message)
            self.logger.info("email.sent recipient=%s subject=%s", recipient, subject)
        except Exception:
            self.logger.exception("email.failed recipient=%s subject=%s", recipient, subject)
