import json
import logging
import re
from django.shortcuts import render
from django.http import JsonResponse
from django.core.cache import cache
from django.views.decorators.http import require_POST
from .models import (
    Category, Product, HowStep, Testimonial, Order, FeedbackSubmission, PricingExtra,
    AboutPage, AboutImage, DeliveryInfo, FAQItem, PolicyPage, PasswordResetRequest,
    HOME_CACHE_KEY,
)

logger = logging.getLogger(__name__)


def _clean_phone(val):
    return re.sub(r'\D', '', val or '')


def _is_jibberish(text):
    t = text.strip()
    if len(t) < 15:
        return True
    words = t.split()
    if len(words) < 3:
        return True
    if re.search(r'(.)\1{4,}', t):
        return True
    if re.search(r'qwert|asdfg|zxcvb|jkl;|uiop|ghjkl', t, re.I):
        return True
    if len(set(t.lower().replace(' ', ''))) < 5:
        return True
    return False


def home(request):
    _KEY = HOME_CACHE_KEY
    ctx  = cache.get(_KEY)
    if ctx is None:
        ctx = {
            "categories":     list(Category.objects.all()),
            "products":       list(Product.objects.select_related("category").filter(is_active=True)),
            "steps":          list(HowStep.objects.all()),
            "testimonials":   list(Testimonial.objects.filter(is_active=True)),
            "pricing_extras_json": json.dumps(list(PricingExtra.objects.filter(is_active=True).values("id", "name", "price"))),
        }
        cache.set(_KEY, ctx, 300)  # 5-minute cache — admin edits show within 5 min
    return render(request, "core/index.html", ctx)


def products_api(request):
    """
    JSON API for frontend category filter — no page reload needed.
    /api/products/?category=tropical
    Rate-limited: 60 requests per minute per IP.
    """
    ip = (
        request.META.get("HTTP_X_FORWARDED_FOR", "")
        .split(",")[0]
        .strip()
        or request.META.get("REMOTE_ADDR", "unknown")
    )
    rate_key = f"rl_products_{ip}"
    hits = cache.get(rate_key, 0)
    if hits >= 60:
        return JsonResponse({"error": "Too many requests. Please slow down."}, status=429)
    cache.set(rate_key, hits + 1, 60)

    cat_slug = request.GET.get("category", "")
    qs = Product.objects.select_related("category").filter(is_active=True)
    if cat_slug and cat_slug != "all":
        qs = qs.filter(category__slug=cat_slug)

    data = [
        {
            "id":             p.id,
            "name":           p.name,
            "category":       p.category.name if p.category else None,
            "category_slug":  p.category.slug if p.category else "all",
            "emoji":          p.emoji,
            "image_url":      p.image.url if p.image else None,
            "price":          p.price,
            "price_main":     p.price_main,
            "price_unit":     p.price_unit,
            "desc":           p.description,
            "badge":          p.badge,
            "is_available":   p.is_available,
        }
        for p in qs
    ]
    resp = JsonResponse({"products": data})
    resp["Cache-Control"] = "public, max-age=60"
    return resp


def _get_client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "unknown")


def _rate_check(key, limit, window):
    """Returns True if request is allowed, False if rate limit hit."""
    hits = cache.get(key, 0)
    if hits >= limit:
        return False
    cache.set(key, hits + 1, window)
    return True


@require_POST
def order_api(request):
    """
    Saves a customer order to the DB before opening WhatsApp.
    POST body: { name, phone, address, items: [...], total }
    Rate-limited: 10 orders per hour per IP.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_order_{ip}", 10, 3600):
        return JsonResponse({"error": "Too many requests. Please try again later."}, status=429)

    try:
        data    = json.loads(request.body)
        name    = data.get("name", "").strip()
        phone   = data.get("phone", "").strip()
        address = data.get("address", "").strip()
        items   = data.get("items", [])
        extras  = data.get("extras", [])
        total   = data.get("total", 0)

        if not name or not phone or not address or not items:
            return JsonResponse({"error": "All fields are required."}, status=400)
        if len(_clean_phone(phone)) != 10:
            return JsonResponse({"error": "Phone number must be exactly 10 digits."}, status=400)

        items_lines = "\n".join(
            f"• {item.get('name','?')} ({item.get('qty','?')} {item.get('price_unit','')}) — {item.get('price_main','')}"
            for item in items
        )
        extras_lines = ""
        if extras:
            extras_lines = "\n\nAdd-ons:\n" + "\n".join(
                f"• {e.get('name','?')} — Rs. {e.get('price','?')}"
                for e in extras
            )

        order = Order.objects.create(
            customer_name=name[:100],
            customer_phone=phone[:20],
            items_summary=f"Location: {address}\n\n{items_lines}{extras_lines}",
            total_price=total,
            status="pending",
        )
        return JsonResponse({"success": True, "order_code": order.order_code})

    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)
    except Exception:
        logger.exception("order_api: unexpected error saving order for IP %s", _get_client_ip(request))
        # Still return success so the customer isn't blocked from WhatsApp
        return JsonResponse({"success": True})


@require_POST
def feedback_api(request):
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_feedback_{ip}", 5, 3600):
        return JsonResponse({"error": "Too many submissions. Please try again later."}, status=429)

    try:
        data    = json.loads(request.body)
        name    = (data.get("name") or "").strip()
        phone   = (data.get("phone") or "").strip()
        stars   = int(data.get("stars") or 5)
        message = (data.get("message") or "").strip()

        if not name or not phone or not message:
            return JsonResponse({"error": "Name, phone and message are required."}, status=400)
        if len(_clean_phone(phone)) != 10:
            return JsonResponse({"error": "Phone number must be exactly 10 digits."}, status=400)
        if stars not in range(1, 6):
            return JsonResponse({"error": "Invalid star rating."}, status=400)
        if _is_jibberish(message):
            return JsonResponse({"error": "Please write a genuine review (at least 3 meaningful words)."}, status=400)

        FeedbackSubmission.objects.create(
            name=name, phone=phone, stars=stars, message=message
        )
        return JsonResponse({"success": True})
    except (json.JSONDecodeError, ValueError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)


def about(request):
    about_page = AboutPage.load()
    about_images = list(about_page.images.order_by("order"))
    # Pull a few active products as freshness credibility examples
    sample_products = list(
        Product.objects.filter(is_active=True, badge="fresh").select_related("category")[:4]
    )
    if not sample_products:
        sample_products = list(
            Product.objects.filter(is_active=True).select_related("category")[:4]
        )
    return render(request, "core/about.html", {
        "about": about_page,
        "about_images": about_images,
        "sample_products": sample_products,
    })


def info(request):
    delivery = DeliveryInfo.load()
    faqs     = list(FAQItem.objects.filter(is_active=True))
    policy   = PolicyPage.load()
    return render(request, "core/info.html", {
        "delivery": delivery,
        "faqs":     faqs,
        "policy":   policy,
    })


@require_POST
def password_reset_api(request):
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_pwreset_{ip}", 3, 3600):
        return JsonResponse({"error": "Too many requests. Please try again later."}, status=429)
    try:
        data  = json.loads(request.body)
        name  = (data.get("name") or "").strip()
        phone = (data.get("phone") or "").strip()
        if not name or not phone:
            return JsonResponse({"error": "Name and phone number are required."}, status=400)
        if len(_clean_phone(phone)) < 7:
            return JsonResponse({"error": "Please enter a valid phone number."}, status=400)
        PasswordResetRequest.objects.create(name=name[:100], phone=phone[:20])
        return JsonResponse({"success": True})
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)


def robots_txt(request):
    ctx = {
        "scheme": request.scheme,
        "host":   request.get_host(),
    }
    return render(request, "robots.txt", ctx, content_type="text/plain")


def sitemap_xml(request):
    ctx = {
        "scheme": request.scheme,
        "host":   request.get_host(),
    }
    return render(request, "sitemap.xml", ctx, content_type="application/xml")


def health_check(request):
    """Lightweight liveness probe — used by uptime monitors and load balancers."""
    try:
        from django.db import connection
        connection.ensure_connection()
        db_ok = True
    except Exception:
        db_ok = False
    status = 200 if db_ok else 503
    return JsonResponse({"status": "ok" if db_ok else "degraded", "db": db_ok}, status=status)
