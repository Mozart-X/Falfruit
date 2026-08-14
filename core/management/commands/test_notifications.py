"""
Verify the error-notification pipeline works end-to-end.

Sends a real test email through mail_admins() using the configured Gmail
SMTP credentials, so a success means:
  * ADMIN_EMAILS is populated in .env
  * SMTP_EMAIL / SMTP_PASSWORD are correct (Gmail accepted the login)
  * Outbound port 587 to smtp.gmail.com is open
  * The Django logging pipe reaches your inbox

Failure prints a specific reason (missing setting, bad password, blocked
port) so you know exactly what to fix.

Usage:  python manage.py test_notifications
"""
from django.conf import settings
from django.core.mail import mail_admins
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Send a test alert to ADMINS and report exactly what worked or failed."

    def handle(self, *args, **opts):
        issues = []
        if not settings.ADMINS:
            issues.append("ADMIN_EMAILS is empty in .env — no one to notify.")
        if not settings.EMAIL_HOST_USER:
            issues.append("SMTP_EMAIL is empty in .env — Gmail can't authenticate.")
        if not settings.EMAIL_HOST_PASSWORD:
            issues.append("SMTP_PASSWORD is empty in .env — needs the 16-char Gmail App Password.")
        if issues:
            raise CommandError("\n  - ".join(["Cannot send test:"] + issues))

        recipients = ", ".join(email for _, email in settings.ADMINS)
        self.stdout.write(f"Sending test alert to: {recipients}")
        self.stdout.write(f"Via SMTP user:        {settings.EMAIL_HOST_USER}")

        try:
            mail_admins(
                subject="Falfruit — error notification test",
                message=(
                    "If you got this, error alerts are working.\n\n"
                    "When a real 500 hits the site, an email like this will "
                    "arrive with the full traceback and request info attached.\n\n"
                    "You can safely archive/delete this test."
                ),
            )
        except Exception as e:
            raise CommandError(
                f"SMTP send failed: {type(e).__name__}: {e}\n"
                "Common causes:\n"
                "  * Wrong app password (must be the 16-char one, no spaces)\n"
                "  * 2FA not enabled on the Google account (app passwords require it)\n"
                "  * Outbound 587 blocked by the network / firewall\n"
                "  * Gmail account has 'Less secure app access' turned off "
                "(app passwords should work regardless)"
            )

        self.stdout.write(self.style.SUCCESS(
            "Sent. Check the inbox (and Spam) within a minute."
        ))
