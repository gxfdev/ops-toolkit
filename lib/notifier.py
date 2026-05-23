import smtplib
import subprocess
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from .logger import setup_logger

logger = setup_logger("notifier")


class Notifier:
    def __init__(self, config):
        self.email_config = config.get("email", {})
        self.webhook_config = config.get("webhook", {})
        self.enabled = config.get("enabled", False)

    def send_email(self, subject, body, html=False):
        if not self.enabled or not self.email_config:
            logger.debug("Email notification disabled or not configured")
            return False

        smtp_host = self.email_config.get("smtp_host", "")
        smtp_port = self.email_config.get("smtp_port", 465)
        smtp_user = self.email_config.get("smtp_user", "")
        smtp_pass = self.email_config.get("smtp_pass", "")
        sender = self.email_config.get("sender", smtp_user)
        receivers = self.email_config.get("receivers", [])
        use_tls = self.email_config.get("use_tls", True)

        if not all([smtp_host, smtp_user, smtp_pass, sender, receivers]):
            logger.warning("Email configuration incomplete, skipping notification")
            return False

        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = sender
            msg["To"] = ", ".join(receivers)

            content_type = "html" if html else "plain"
            msg.attach(MIMEText(body, content_type, "utf-8"))

            if use_tls:
                server = smtplib.SMTP_SSL(smtp_host, smtp_port, timeout=30)
            else:
                server = smtplib.SMTP(smtp_host, smtp_port, timeout=30)
                server.starttls()

            server.login(smtp_user, smtp_pass)
            server.sendmail(sender, receivers, msg.as_string())
            server.quit()
            logger.info("Email notification sent successfully to %s", receivers)
            return True
        except Exception as e:
            logger.error("Failed to send email notification: %s", e)
            return False

    def send_webhook(self, message):
        if not self.enabled or not self.webhook_config:
            logger.debug("Webhook notification disabled or not configured")
            return False

        url = self.webhook_config.get("url", "")
        if not url:
            logger.warning("Webhook URL not configured, skipping notification")
            return False

        try:
            import json

            payload = json.dumps(
                {
                    "msgtype": "text",
                    "text": {"content": message},
                }
            )
            cmd = [
                "curl", "-s", "-X", "POST", url,
                "-H", "Content-Type: application/json",
                "-d", payload,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if result.returncode == 0:
                logger.info("Webhook notification sent successfully")
                return True
            else:
                logger.error("Webhook notification failed: %s", result.stderr)
                return False
        except Exception as e:
            logger.error("Failed to send webhook notification: %s", e)
            return False

    def notify(self, subject, body, html=False):
        results = []
        if self.email_config:
            results.append(self.send_email(subject, body, html=html))
        if self.webhook_config:
            results.append(self.send_webhook(subject + "\n" + body))
        return any(results) if results else False
