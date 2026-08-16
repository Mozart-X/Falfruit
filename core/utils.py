import logging
from django.conf import settings

logger = logging.getLogger(__name__)


def send_order_notification(order):
    """
    Send an email notification to configured recipients when a new order is placed.
    Uses SMTP credentials stored in SiteSettings (Django admin).
    Silently returns if notifications are disabled or credentials missing.
    """
    from .models import SiteSettings

    site = SiteSettings.load()
    if not site.enable_order_notifications:
        return
    if not site.notification_emails.strip():
        return

    recipients = [
        e.strip() for e in site.notification_emails.split(",") if e.strip()
    ]
    if not recipients:
        return

    smtp_email = site.smtp_email
    smtp_password = site.smtp_password
    if not smtp_email or not smtp_password:
        logger.warning("Order notification skipped — SMTP credentials not configured in Site Settings")
        return

    subject = f"New Order #{order.order_code} - Rs. {order.total_price}"

    # Resolve the real admin change URL (the admin is mounted at /godpanel/, not
    # /admin/). Use reverse() so this never drifts if the mount path changes.
    from django.urls import reverse
    try:
        admin_path = reverse("admin:core_order_change", args=[order.pk])
    except Exception:
        admin_path = f"/godpanel/core/order/{order.pk}/change/"
    admin_url = f"{settings.SITE_URL.rstrip('/')}{admin_path}"

    body_lines = [
        "New order received!",
        "",
        f"Order Code : {order.order_code}",
        f"Customer   : {order.customer_name}",
        f"Phone      : {order.customer_phone}",
        f"Total      : Rs. {order.total_price}",
    ]

    if order.discount_amount:
        body_lines.append(f"Discount   : Rs. {order.discount_amount}")
    if order.promo_code:
        body_lines.append(f"Promo Code : {order.promo_code}")

    # Delivery address on its own labelled line. It used to reach the email
    # only because it happened to be embedded inside items_summary, which
    # printed it BETWEEN the "Items:" header and the actual items.
    if getattr(order, "delivery_address", ""):
        body_lines.append(f"Deliver to : {order.delivery_address}")

    # items_summary carries a leading "Location: ..." line, because the Excel
    # export, the order-page receipt and a test all parse it from there. In the
    # EMAIL that address is already on its own "Deliver to" line above, so
    # printing the raw summary repeated it AND wedged it between the "Items:"
    # header and the actual items. Strip just that line for the email.
    summary = order.items_summary or ""
    summary = "\n".join(
        ln for ln in summary.split("\n")
        if not ln.strip().startswith("Location:")
    ).strip()

    body_lines += [
        "",
        "Items:",
        summary,
        "",
        f"View in admin: {admin_url}",
    ]

    body = "\n".join(body_lines)

    try:
        from django.core.mail import EmailMessage
        from django.core.mail.backends.smtp import EmailBackend

        backend = EmailBackend(
            host="smtp.gmail.com",
            port=587,
            username=smtp_email,
            password=smtp_password,
            use_tls=True,
            fail_silently=False,
        )

        email = EmailMessage(
            subject=subject,
            body=body,
            from_email=f"Falfruit <{smtp_email}>",
            to=recipients,
            connection=backend,
        )
        email.send()
        logger.info("Order notification sent for %s to %s", order.order_code, recipients)
    except Exception:
        logger.exception("Failed to send order notification for %s", order.order_code)
