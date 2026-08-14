"""
Verify the end-to-end error-notification pipeline.

Reads the SMTP credentials + recipient list from Site Settings (same place
the client edits them in admin), records a fake error into the ErrorLog
table, and — if error notifications are enabled — sends the alert email.

Success prints exactly which channels worked so you know both halves of
the pipeline are healthy:
  * ErrorLog row was written  -> the DB path works
  * Email was sent            -> Gmail credentials are correct

Usage:  python manage.py test_notifications
"""
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Record a test error and (if enabled) email the notification recipients."

    def handle(self, *args, **opts):
        from core.error_capture import record_client_error
        from core.models import ErrorLog, SiteSettings

        s = SiteSettings.load()

        issues = []
        if not s.enable_error_notifications:
            issues.append('"Enable error notifications" is OFF in Site Settings — '
                          'the DB row will be written but no email will be sent.')
        if not (s.error_notification_emails or "").strip():
            issues.append('"Error notification emails" is empty in Site Settings.')
        if not s.smtp_email:
            issues.append('"Gmail Address" is empty in Site Settings.')
        if not s.smtp_password:
            issues.append('"Gmail App Password" is empty in Site Settings.')

        before = ErrorLog.objects.count()
        record_client_error(
            message="Falfruit test notification — you can safely resolve this row.",
            stack="test_notifications command invoked manually",
            url="https://falfruitnepal.com/(diagnostic)",
            user_agent="manage.py test_notifications",
            ip=None,
        )
        after = ErrorLog.objects.count()
        row = ErrorLog.objects.order_by("-last_seen").first()

        if after > before:
            self.stdout.write(self.style.SUCCESS(
                f"[OK] Error stored in DB (row #{row.pk}, fingerprint {row.fingerprint})."))
        else:
            self.stdout.write(self.style.WARNING(
                "[OK] Existing test row was reused and its count bumped — DB path works."))

        for w in issues:
            self.stdout.write(self.style.WARNING(f"[!!] {w}"))

        if row.notified_at:
            self.stdout.write(self.style.SUCCESS(
                f"[OK] Email dispatched to: {s.error_notification_emails.strip()}"))
            self.stdout.write("     Check the inbox (and Spam) within a minute.")
        elif not issues:
            raise CommandError(
                "Everything looked configured but no email was sent. "
                "Most likely: wrong 16-char Gmail App Password, or outbound port 587 blocked."
            )
        else:
            self.stdout.write(
                "\nEmail was NOT sent. Fix the [!!] items above and re-run.")
