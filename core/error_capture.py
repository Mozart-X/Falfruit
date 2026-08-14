"""
Error capture: writes every ERROR log record to the ErrorLog table (with
dedup by fingerprint) and emails the recipients configured in Site Settings.

Runs on every ERROR emitted through Python's logging (Django 500s, view
exceptions, background threads, `logger.exception(...)` anywhere in the code
base). The JavaScript endpoint /api/error-report/ writes to the same table
via the record_client_error() helper, so all errors land in one place.

Design notes:
  * emit() catches every exception — a broken log handler must NOT ever
    crash the request that raised the original error.
  * Same-fingerprint errors bump `count` and `last_seen` instead of piling
    up new rows.
  * Emails are throttled per-fingerprint: at most one every 30 minutes.
  * SMTP config lives in Site Settings (same as order notifications), so
    the client can change it in admin without touching .env.
"""
import hashlib
import logging
import re
import traceback
from datetime import timedelta

from django.utils import timezone

_MAX_MSG = 500
_MAX_TB  = 8000
_MAX_URL = 500
_MAX_UA  = 400
_NOTIFY_COOLDOWN = timedelta(minutes=30)


def _fingerprint(source, message, tb_or_stack):
    """Group similar errors so the admin list doesn't drown in duplicates."""
    first_frame = ""
    if tb_or_stack:
        for line in tb_or_stack.splitlines():
            m = re.search(r'File "([^"]+)", line (\d+)', line)
            if m:
                first_frame = f"{m.group(1).rsplit('/', 1)[-1]}:{m.group(2)}"
                break
        if not first_frame:
            first_frame = tb_or_stack.splitlines()[0][:120] if tb_or_stack else ""
    key = f"{source}|{(message or '')[:200]}|{first_frame}"
    return hashlib.sha256(key.encode("utf-8", "ignore")).hexdigest()[:16]


def _extract_request_info(record):
    """Pull URL / IP / user / user agent from the LogRecord if present."""
    req = getattr(record, "request", None)
    if req is None:
        return {}
    try:
        from core.views import _get_client_ip
        ip = _get_client_ip(req)
    except Exception:
        ip = None
    info = {
        "url":        (req.build_absolute_uri())[:_MAX_URL] if hasattr(req, "build_absolute_uri") else "",
        "user_agent": (req.META.get("HTTP_USER_AGENT") or "")[:_MAX_UA],
        "ip_address": ip if ip and ip != "unknown" else None,
    }
    user = getattr(req, "user", None)
    if user and getattr(user, "is_authenticated", False):
        info["user_id"] = user.pk
    return info


def _record_error(*, level, source, message, tb_text, url="", user_agent="", ip=None, user_id=None):
    """Insert or bump an ErrorLog row and, if configured, send an email."""
    from core.models import ErrorLog, SiteSettings

    fp = _fingerprint(source, message, tb_text)
    now = timezone.now()

    obj, created = ErrorLog.objects.get_or_create(
        fingerprint=fp,
        defaults={
            "level":       level,
            "source":      source,
            "message":     (message or "")[:_MAX_MSG],
            "traceback":   (tb_text or "")[:_MAX_TB],
            "url":         (url or "")[:_MAX_URL],
            "user_agent":  (user_agent or "")[:_MAX_UA],
            "ip_address":  ip,
            "user_id":     user_id,
            "last_seen":   now,
        },
    )
    if not created:
        # Bump usage counters. Also refresh the message/traceback so a resurfacing
        # error after code changes shows its current form, not the stale first one.
        ErrorLog.objects.filter(pk=obj.pk).update(
            count=obj.count + 1,
            last_seen=now,
            resolved=False,      # a previously-resolved error came back
            message=(message or obj.message)[:_MAX_MSG],
            traceback=(tb_text or obj.traceback)[:_MAX_TB],
        )
        obj.refresh_from_db()

    # Throttle emails per-fingerprint so a burst of the same error doesn't spam.
    try:
        settings = SiteSettings.load()
    except Exception:
        return obj
    if not settings.enable_error_notifications:
        return obj
    if obj.notified_at and (now - obj.notified_at) < _NOTIFY_COOLDOWN:
        return obj

    recipients = [
        e.strip() for e in (settings.error_notification_emails or "").split(",") if e.strip()
    ]
    if not (recipients and settings.smtp_email and settings.smtp_password):
        return obj

    # Send email in a background thread so a slow SMTP handshake (Gmail is
    # typically 2-5s) never delays the request that raised the original error.
    ErrorLog.objects.filter(pk=obj.pk).update(notified_at=now)
    import threading
    def _worker(pk, s, rcpts):
        from django.db import connection
        try:
            _send_error_email(s, rcpts, ErrorLog.objects.get(pk=pk))
        except Exception:
            # Never let a mail failure propagate — we'd be logging while logging.
            # Roll back the notified_at stamp so the next occurrence retries.
            try:
                ErrorLog.objects.filter(pk=pk).update(notified_at=None)
            except Exception:
                pass
        finally:
            connection.close()
    threading.Thread(target=_worker, args=(obj.pk, settings, recipients), daemon=True).start()
    return obj


def _send_error_email(settings, recipients, err):
    from django.core.mail import EmailMessage
    from django.core.mail.backends.smtp import EmailBackend

    backend = EmailBackend(
        host="smtp.gmail.com", port=587,
        username=settings.smtp_email, password=settings.smtp_password,
        use_tls=True, fail_silently=False,
    )
    subject = f"[Falfruit {err.level}] {err.message[:100]}"
    body_lines = [
        f"Level:      {err.level}",
        f"Source:     {err.get_source_display()}",
        f"Seen:       {err.count}x  (first {err.first_seen:%Y-%m-%d %H:%M}, last {err.last_seen:%Y-%m-%d %H:%M})",
        f"URL:        {err.url or '—'}",
        f"IP:         {err.ip_address or '—'}",
        f"User agent: {err.user_agent or '—'}",
        "",
        "Message:",
        err.message,
    ]
    if err.traceback:
        body_lines += ["", "Traceback / stack:", err.traceback]
    body_lines += [
        "",
        "----",
        "View / resolve in admin: (open godpanel -> ENGAGE -> Error Logs)",
    ]
    EmailMessage(
        subject=subject, body="\n".join(body_lines),
        from_email=f"Falfruit <{settings.smtp_email}>",
        to=recipients, connection=backend,
    ).send()


class DBErrorHandler(logging.Handler):
    """Log handler that persists ERROR records into the ErrorLog table."""

    def emit(self, record):
        try:
            # Skip our own noise — record_client_error() logs through this handler
            # only via server-side raises; never recurse.
            if record.name == "core.error_capture":
                return

            message = record.getMessage()
            tb_text = ""
            if record.exc_info:
                tb_text = "".join(traceback.format_exception(*record.exc_info))
            elif record.stack_info:
                tb_text = record.stack_info

            info = _extract_request_info(record)
            _record_error(
                level=record.levelname if record.levelname in ("ERROR", "WARNING", "INFO") else "ERROR",
                source="server",
                message=message,
                tb_text=tb_text,
                url=info.get("url", ""),
                user_agent=info.get("user_agent", ""),
                ip=info.get("ip_address"),
                user_id=info.get("user_id"),
            )
        except Exception:
            # Absolutely swallow everything — the request that logged this
            # error must not fail again because of the log handler.
            pass


def record_client_error(*, message, stack, url, user_agent, ip, user_id=None):
    """Called from the /api/error-report/ view for browser-side errors."""
    _record_error(
        level="ERROR", source="client",
        message=message, tb_text=stack,
        url=url, user_agent=user_agent, ip=ip, user_id=user_id,
    )
