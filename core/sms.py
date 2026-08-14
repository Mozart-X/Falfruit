"""
SMS gateway dispatch.

Placeholder implementation: the real Aakash / Sparrow / other Nepali gateway
credentials aren't wired yet. The "log_only" provider writes the pending
message into the ErrorLog table (level=INFO, source=server) so it shows up
in admin — you can copy the OTP from there and finish the flow, no SMS
credit needed. Swap to sparrow/generic in Site Settings when ready.

send_sms() always returns True unless something structurally wrong is
detected (no recipient / SMS disabled / daily quota hit). It never raises —
callers should treat False as "OTP delivered via email instead" or similar.
"""
import logging
import re
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger(__name__)

_DAILY_KEY = "sms_daily_sent"


def _rendered(template, code):
    return template.replace("{code}", code)


def _parse_extra(text):
    out = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            k = k.strip()
            if k:
                out[k] = v.strip()
    return out


def _quota_ok(limit):
    """Rolling 24h cap. Uses cache so it survives across requests."""
    from django.core.cache import cache
    sent = cache.get(_DAILY_KEY, 0)
    return sent < limit


def _bump_quota():
    from django.core.cache import cache
    # 24h TTL keeps the count rolling; not exact but plenty for a safety cap.
    sent = cache.get(_DAILY_KEY, 0)
    cache.set(_DAILY_KEY, sent + 1, 86400)


def _sanitized_number(to):
    return re.sub(r"\D", "", to or "")


def send_sms(to, message):
    """Best-effort dispatch. Returns True on success, False on skip / failure."""
    from .models import SmsSettings

    to = _sanitized_number(to)
    if not to:
        return False

    cfg = SmsSettings.load()
    if not cfg.enabled:
        return False
    if not _quota_ok(cfg.daily_send_limit):
        logger.warning("SMS daily quota reached — skipping send to %s", to[:4] + "***")
        return False

    provider = cfg.provider

    # ── log-only placeholder ─────────────────────────────────────────────────
    if provider == "log_only" or not cfg.api_token:
        # Log at INFO so it lands in ErrorLog — you can read the OTP from admin
        # without wiring a real gateway.
        logger.info(
            "SMS placeholder (provider=%s) -> %s: %s",
            provider, "***" + to[-4:], message,
        )
        _bump_quota()
        return True

    # ── real gateways ─────────────────────────────────────────────────────────
    try:
        import requests
    except ImportError:
        logger.error("SMS provider %s configured but `requests` isn't installed", provider)
        return False

    if provider == "sparrow":
        payload = {
            "token": cfg.api_token,
            "from":  cfg.sender_id or "Demo",
            "to":    to,
            "text":  message,
        }
        url = cfg.api_url or "https://api.sparrowsms.com/v2/sms/"
        method = "POST"
    else:  # generic
        payload = {
            cfg.token_param:   cfg.api_token,
            cfg.sender_param:  cfg.sender_id,
            cfg.to_param:      to,
            cfg.message_param: message,
            **_parse_extra(cfg.extra_params),
        }
        url = cfg.api_url
        method = cfg.http_method

    if not url:
        return False

    try:
        if method == "GET":
            r = requests.get(url, params=payload, timeout=10)
        else:
            r = requests.post(url, data=payload, timeout=10)
        ok = 200 <= r.status_code < 300
        if not ok:
            logger.warning("SMS gateway HTTP %s: %s", r.status_code, r.text[:200])
        else:
            _bump_quota()
        return ok
    except Exception as e:
        logger.warning("SMS gateway error (%s): %s", provider, e)
        return False


# ── OTP helpers ──────────────────────────────────────────────────────────────

def create_and_send_otp(user, channel, destination):
    """
    Create an Otp row and dispatch via SMS or Email. Returns the Otp instance
    so tests can inspect the code; the visible code is never returned to the
    user's browser directly.
    """
    import secrets
    from .models import Otp, SmsSettings, SiteSettings

    code = f"{secrets.randbelow(1_000_000):06d}"
    otp = Otp.objects.create(
        user=user,
        channel=channel,
        destination=destination,
        code=code,
        expires_at=timezone.now() + timedelta(minutes=10),
    )

    if channel == "sms":
        cfg = SmsSettings.load()
        msg = _rendered(cfg.message_template, code)
        send_sms(destination, msg)
        return otp

    # email — reuse the existing order-notification SMTP creds
    site = SiteSettings.load()
    if not (site.smtp_email and site.smtp_password):
        # Fall through: OTP is created but not delivered; the caller shows a
        # neutral "check your inbox" and support can read the code from admin.
        return otp
    try:
        from django.core.mail import EmailMessage
        from django.core.mail.backends.smtp import EmailBackend
        backend = EmailBackend(
            host="smtp.gmail.com", port=587,
            username=site.smtp_email, password=site.smtp_password,
            use_tls=True, fail_silently=False,
        )
        EmailMessage(
            subject=f"Your Falfruit password reset code: {code}",
            body=f"Your Falfruit password reset code is:\n\n    {code}\n\n"
                 "It expires in 10 minutes. If you didn't request a reset, "
                 "ignore this email.",
            from_email=f"Falfruit <{site.smtp_email}>",
            to=[destination],
            connection=backend,
        ).send()
    except Exception as e:
        logger.warning("OTP email send failed: %s", e)
    return otp
