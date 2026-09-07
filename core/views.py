import json
import logging
import re
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.core.cache import cache
from django.views.decorators.http import require_POST
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db import models as django_models, IntegrityError
from .models import (
    Category, Product, HowStep, Testimonial, Order, OrderItem, FeedbackSubmission, PricingExtra,
    AboutPage, DeliveryInfo, ContactPage, FAQItem, PolicyPage,
    UserProfile, SavedAddress, DeliveryZone,
    VacancyPage, VacancyListing,
    PromoCode, ContactMessage, Branch,
    HOME_CACHE_KEY,
)

logger = logging.getLogger(__name__)


def _clean_phone(val):
    return re.sub(r'\D', '', val or '')


def _normalize_phone(val):
    """
    Strip non-digits then remove common country-code prefixes so we
    always store the 10-digit local number.
    Handles: +977XXXXXXXXXX, 977XXXXXXXXXX, 0XXXXXXXXX, 00977XXXXXXXXXX
    """
    digits = re.sub(r'\D', '', val or '')
    if digits.startswith('00977') and len(digits) == 15:
        digits = digits[5:]
    elif digits.startswith('977') and len(digits) == 13:
        digits = digits[3:]
    elif digits.startswith('0') and len(digits) == 11:
        digits = digits[1:]
    return digits


def phone_to_username(country_code, raw_phone):
    """
    SINGLE SOURCE OF TRUTH for turning a country code + a typed number into an
    account key. Register, login, checkout and account-claim all call this, so
    the same person can never end up with two different keys depending on which
    form they used.

    Nepal (+977) keeps the bare 10-digit number, which is what existing
    accounts use. Every other country gets <cc><local digits>, because two
    people in two countries can legitimately hold the same 10 digits — the
    country code has to be part of the key for those.

    Tolerant of the number being typed WITH its country code already
    ("+9779841234567", "9779841234567") in any of the four forms.
    """
    cc = re.sub(r"\D", "", country_code or "") or "977"
    if cc == "977":
        return _normalize_phone(raw_phone)
    digits = re.sub(r"\D", "", raw_phone or "")
    # Don't double the country code if they typed it in the number field too.
    if digits.startswith(cc) and len(digits) > len(cc):
        digits = digits[len(cc):]
    return cc + digits


def validate_customer_name(raw):
    """
    Returns (cleaned, error). Real orders need a name a rider can ask for at
    the door. Rejects "JUST 4 U" and similar.

    Deliberately permissive about SHAPE — single names are normal in Nepal
    ("Sita"), and Devanagari must pass — but strict about digits and length,
    which is what junk entries actually look like.
    """
    name = " ".join((raw or "").split())
    if len(name) < 2:
        return None, "Please enter your name."
    if len(name) > 60:
        return None, "Name is too long (60 characters max)."
    if any(ch.isdigit() for ch in name):
        return None, "Name can't contain numbers. Please enter your real name."
    # Letters of ANY script, plus combining marks, plus the punctuation real
    # names use. The marks matter: Devanagari matras (शर्मा) are category Mn,
    # not isalpha(), so a naive isalpha() check rejects every Nepali name.
    import unicodedata
    def _ok(ch):
        return (ch.isalpha()
                or unicodedata.category(ch).startswith("M")
                or ch in " .-'‌‍")
    if not all(_ok(ch) for ch in name):
        return None, "Name can only contain letters, spaces, hyphens and apostrophes."
    letters = [ch for ch in name if ch.isalpha()]
    if len(letters) < 2:
        return None, "Please enter your real name."
    # keyboard mashing / one repeated letter
    if len(set(ch.lower() for ch in letters)) < 2:
        return None, "Please enter your real name."
    if re.search(r"qwert|asdfg|zxcvb|uiop|hjkl", name, re.I):
        return None, "Please enter your real name."
    return name, None


def validate_delivery_address(raw):
    """
    Returns (cleaned, error). A rider has to find this place, so a 4-character
    string like "Fxgf" is worse than useless — it costs a phone call and a
    delayed delivery.
    """
    addr = " ".join((raw or "").split())
    if len(addr) < 10:
        return None, ("Please enter a fuller address so our rider can find you "
                      "(area, landmark, city).")
    if len(addr) > 400:
        return None, "Address is too long (400 characters max)."
    if len(addr.split()) < 2:
        return None, "Please include at least an area and a landmark."
    if len(set(addr.lower().replace(" ", ""))) < 5:
        return None, "That address doesn't look complete. Please check it."
    if re.search(r"(.)\1{4,}", addr):
        return None, "That address doesn't look complete. Please check it."
    if re.search(r"qwert|asdfg|zxcvb|uiop|hjkl", addr, re.I):
        return None, "That address doesn't look complete. Please check it."
    return addr, None


def infer_delivery_zone(address):
    """
    Match a typed address against the configured zones so the customer is not
    asked for something they already told us.

    Nepali addresses are written specific -> general ("Lazimpat, near Nabil
    Bank, Kathmandu"), so when several zones appear the EARLIEST one is the
    precise one. Picking the longest name would choose "Kathmandu" over
    "Lazimpat" and lose the detail.
    """
    if not address:
        return None
    low = address.lower()
    hits = []
    for zone in DeliveryZone.objects.filter(is_active=True):
        name = (zone.name or "").strip().lower()
        if not name:
            continue
        pos = low.find(name)
        if pos != -1:
            hits.append((pos, zone))
    if not hits:
        return None
    hits.sort(key=lambda h: h[0])
    return hits[0][1]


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
            "products":       list(Product.objects.select_related("category", "custom_badge").filter(is_active=True)),
            "steps":          list(HowStep.objects.all()),
            "pricing_extras_json": json.dumps(list(PricingExtra.objects.filter(is_active=True).values("id", "name", "price"))),
        }
        cache.set(_KEY, ctx, 300)  # 5-minute cache — admin edits show within 5 min
    # Sale prices are applied per-request on the (freshly unpickled) cached list,
    # so a time-boxed sale is always current and never baked into the page cache.
    from .discounts import apply_discounts
    apply_discounts(ctx["products"])
    return render(request, "core/index.html", ctx)


def products_api(request):
    """
    JSON API for frontend category filter — no page reload needed.
    /api/products/?category=tropical
    Rate-limited: 60 requests per minute per IP.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_products_{ip}", 60, 60):
        return JsonResponse({"error": "Too many requests. Please slow down."}, status=429)

    cat_slug = request.GET.get("category", "")
    qs = Product.objects.select_related("category", "custom_badge").filter(is_active=True)
    if cat_slug and cat_slug != "all":
        qs = qs.filter(category__slug=cat_slug)

    from .discounts import apply_discounts
    products = apply_discounts(qs)
    data = [
        {
            "id":             p.id,
            "name":           p.name,
            "slug":           p.slug,
            "category":       p.category.name if p.category else None,
            "category_slug":  p.category.slug if p.category else "all",
            "category_icon":  p.category.icon if p.category else "",
            "category_color": (p.category.pill_color if p.category else "") or "",
            "category_fg":    p.category.pill_fg if p.category else "#ffffff",
            "emoji":          p.emoji,
            "image_url":      p.image.url if p.image else None,
            # `price` / `price_main` carry the EFFECTIVE (discounted) price so the
            # cart totals match what the server will actually charge.
            "price":          p.sale_price,
            "price_main":     f"Rs. {p.sale_price}",
            "price_unit":     p.price_unit,
            "original_price": p.original_price,
            "on_sale":        p.on_sale,
            "discount_percent": p.sale_percent,
            "sale_label":     p.sale_label,
            "sale_color":     p.sale_color,
            "sale_fg":        p.sale_text_color,
            "desc":           p.description,
            "badge":          p.badge,
            "badge_label":    p.custom_badge.label if p.custom_badge_id else "",
            "badge_icon":     p.custom_badge.icon if p.custom_badge_id else "",
            "badge_color":    (p.custom_badge.color if p.custom_badge_id else "") or "",
            "badge_fg":       p.custom_badge.text_color if p.custom_badge_id else "#ffffff",
            "is_available":   p.is_available,
            "freshness_note": p.freshness_note,
            "best_for":       p.best_for,
            "product_type":   p.product_type,
            "is_popular":     p.is_popular,
        }
        for p in qs
    ]
    resp = JsonResponse({"products": data})
    resp["Cache-Control"] = "public, max-age=60"
    return resp


def _get_client_ip(request):
    """
    Client IP used for rate limiting.

    Cloudflare (Tunnel or proxied DNS) sets CF-Connecting-IP to the real
    visitor and overwrites any value the visitor sent, so it is both accurate
    and unspoofable *as long as the app is only reachable through Cloudflare* —
    which a Tunnel guarantees, since it opens no public port on the origin.
    This matters because cloudflared connects over localhost: without it every
    visitor looks like 127.0.0.1 and shares one rate-limit bucket, so a handful
    of orders would lock out the whole site.

    Falling back: X-Forwarded-For is attacker-controllable (a client can
    prepend fake IPs), so only the LAST entry — appended by our own proxy — is
    trusted, then REMOTE_ADDR for a direct connection.
    """
    cf_ip = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if cf_ip:
        return cf_ip

    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        parts = [p.strip() for p in forwarded.split(",") if p.strip()]
        if parts:
            return parts[-1]
    return request.META.get("REMOTE_ADDR", "unknown")


def _rate_check(key, limit, window):
    """Returns True if request is allowed, False if rate limit hit."""
    hits = cache.get(key, 0)
    if hits >= limit:
        return False
    cache.set(key, hits + 1, window)
    return True


def _notify_order_async(order_pk):
    """Send the order-notification email in a daemon thread so it never blocks
    the checkout response. Re-loads the order inside the thread and closes the
    thread's DB connection afterwards to avoid leaking connections."""
    import threading

    # Don't spawn a thread that will only find notifications switched off. It
    # would still open a second DB connection to re-load the order, which on
    # SQLite contends with the request's own write ("database table is locked").
    try:
        from .models import SiteSettings
        if not SiteSettings.load().enable_order_notifications:
            return
    except Exception:
        return

    def _worker():
        from django.db import connection
        try:
            from .utils import send_order_notification
            order = Order.objects.get(pk=order_pk)
            send_order_notification(order)
        except Exception:
            logger.exception("order notification failed for order pk=%s", order_pk)
        finally:
            connection.close()

    threading.Thread(target=_worker, daemon=True).start()


@require_POST
def order_api(request):
    """
    Saves a customer order to the DB before opening WhatsApp.
    - Logged-in users: name/phone/address are pulled from profile automatically.
    - Guests: must send name, phone, address in the POST body.
    POST body: { items: [...], total, extras?, promo_id?, discount_amount?,
                 name?, phone?, address?  (guest-only fields) }
    Rate-limited: 10 orders per hour per IP.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_order_{ip}", 10, 3600):
        return JsonResponse({"error": "Too many requests. Please try again later."}, status=429)

    try:
        data     = json.loads(request.body)
        items    = data.get("items", [])
        promo_id = data.get("promo_id")
        # NOTE: client-sent `total`, `extras`, and `discount_amount` are ignored —
        # every amount is recomputed from the DB below so a forged payload can't
        # create a "Rs. 1" order or a fake discount.

        # ── Resolve customer identity ─────────────────────────────────────────
        linked_user = None
        country_code = (data.get("country_code") or "+977").strip()
        if request.user.is_authenticated:
            linked_user = request.user
            try:
                profile = request.user.profile
            except UserProfile.DoesNotExist:
                return JsonResponse({"error": "Profile not found. Please contact support."}, status=400)

            # Edited address from the delivery-confirmation popup. Save it so the
            # next order pre-fills the corrected one, and clear the cached zone so
            # it re-infers for the new address.
            override = (data.get("delivery_address") or "").strip()
            if override and override != (profile.address or ""):
                profile.address = override
                profile.delivery_zone = None
                profile.save(update_fields=["address", "delivery_zone"])

            name  = request.user.get_full_name() or request.user.username
            phone = profile.phone
            zone = profile.delivery_zone
            if not zone and profile.address:
                # They already gave us an address; don't make them pick a zone
                # from a list that the address usually names outright. Infer it
                # and save it, so this is asked at most once, silently.
                zone = infer_delivery_zone(profile.address)
                if zone:
                    profile.delivery_zone = zone
                    profile.save(update_fields=["delivery_zone"])

            parts = []
            if zone:
                parts.append(zone.name)
            if profile.address:
                parts.append(profile.address)
            if not parts:
                # Genuinely nothing to deliver to — this is the only case that
                # still needs asking.
                return JsonResponse({
                    "error": "Please add your delivery address before ordering.",
                    "needs_zone": True,
                }, status=400)
            address = " — ".join(parts)
            if profile.map_link:
                address += f" | Maps: {profile.map_link}"
        else:
            name    = data.get("name", "").strip()
            phone   = data.get("phone", "").strip()
            address = data.get("address", "").strip()
            if not name or not phone or not address:
                return JsonResponse({"error": "All fields are required."}, status=400)
            # Junk guest orders ("JUST 4 U" / "Fxgf") cost a rider a phone call
            # and a failed delivery, so reject them at the door.
            # A number that already has an account must not place an orphan
            # guest order — the customer would never see it in their history
            # and the shop would hold two identities for one person. Ask them
            # to sign in instead, WITHOUT creating anything yet.
            account_key = phone_to_username(country_code, phone)
            if account_key and User.objects.filter(username=account_key).exists():
                return JsonResponse({
                    "needs_login": True,
                    "phone": account_key,
                    "country_code": country_code,
                    "error": "This number already has an account. Sign in to place the order.",
                }, status=409)

            name, err = validate_customer_name(name)
            if err:
                return JsonResponse({"error": err}, status=400)
            address, err = validate_delivery_address(address)
            if err:
                return JsonResponse({"error": err}, status=400)

        if not items:
            return JsonResponse({"error": "Your cart is empty."}, status=400)
        # 8-10 digits for Nepal: mobiles are 10 (98XXXXXXXX) but landlines are
        # shorter, and demanding 10 turned away people who only have one.
        # Customers abroad have their own lengths entirely.
        _digits = _clean_phone(phone)
        if re.sub(r"\D", "", country_code or "") in ("", "977"):
            if not (8 <= len(_digits) <= 10):
                return JsonResponse({"error": "Please enter a valid phone number (8-10 digits)."}, status=400)
        elif not (6 <= len(_digits) <= 15):
            return JsonResponse({"error": "Please enter a valid phone number."}, status=400)

        # ── Recompute all money server-side — NEVER trust client-sent prices ───
        # The client `total`, `extras` prices and `discount_amount` are ignored;
        # everything is recalculated from authoritative DB values so a forged
        # payload can't create a "Rs. 1" order or a fake discount.
        from django.utils import timezone as _tz
        from .discounts import discount_map, discounted_price

        # Active sale prices, computed once. A product's charged unit price is its
        # discounted price when a sale covers it — so the customer pays the sale
        # price the storefront showed, enforced here on the server.
        dmap = discount_map()

        product_subtotal = 0
        valid_items = []  # (product, qty, unit_price)
        for item in items:
            try:
                pid = int(item.get("id"))
                qty = int(item.get("qty"))
            except (TypeError, ValueError):
                continue
            if qty <= 0 or qty > 999:
                continue
            try:
                product = Product.objects.get(pk=pid, is_active=True)
            except Product.DoesNotExist:
                continue
            unit_price = discounted_price(product.price, dmap.get(product.id, {}).get("percent", 0))
            product_subtotal += unit_price * qty
            valid_items.append((product, qty, unit_price))

        if not valid_items:
            return JsonResponse({"error": "Your cart has no valid items."}, status=400)

        # Add-ons — authoritative: every active PricingExtra applies.
        active_extras = list(PricingExtra.objects.filter(is_active=True))
        extras_subtotal = sum(e.price for e in active_extras)

        subtotal = product_subtotal + extras_subtotal

        # Promo — re-validate against the DB and recompute the discount.
        discount = 0
        applied_promo = None
        if promo_id:
            try:
                promo = PromoCode.objects.get(pk=promo_id, is_active=True)
                today = _tz.localdate()
                valid = not (
                    (promo.valid_from and today < promo.valid_from)
                    or (promo.valid_until and today > promo.valid_until)
                    or (promo.max_uses > 0 and promo.uses_count >= promo.max_uses)
                    or (subtotal < promo.min_order_amount)
                )
                if valid:
                    if promo.discount_type == "percent":
                        discount = int(round(subtotal * float(promo.discount_value) / 100))
                    else:
                        discount = min(int(promo.discount_value), subtotal)
                    applied_promo = promo
            except (PromoCode.DoesNotExist, ValueError, TypeError):
                pass

        order = Order.objects.create(
            customer_name=name[:100],
            customer_phone=phone[:20],
            customer_country_code=country_code[:6],
            delivery_address=address,
            status="pending",
            discount_amount=discount,
            promo_code=applied_promo,
            user=linked_user,
        )
        OrderItem.objects.bulk_create(
            [
                OrderItem(order=order, product=p, name=p.name, unit=p.unit,
                          unit_price=unit_price, quantity=qty)
                for p, qty, unit_price in valid_items
            ] + [
                OrderItem(order=order, name=e.name, unit_price=e.price,
                          quantity=1, is_addon=True)
                for e in active_extras
            ]
        )
        # Computes total_price (= items + add-ons − discount) and writes the
        # WhatsApp/export summary text from the structured rows.
        order.rebuild_from_items()
        if applied_promo:
            PromoCode.objects.filter(pk=applied_promo.pk).update(
                uses_count=django_models.F("uses_count") + 1
            )
        # ── Send email notification off the request path ──────────────────────
        # SMTP to Gmail is a blocking network handshake (seconds). Running it
        # inline made the customer's "Place Order" hang until the mail sent.
        # Fire it in a background thread so the order response returns instantly.
        _notify_order_async(order.pk)

        # Tell the client whether this phone can still be claimed as an account,
        # so the success screen only offers signup when it would actually work.
        can_claim = False
        if not linked_user:
            can_claim = not User.objects.filter(
                username=_normalize_phone(phone)).exists()

        return JsonResponse({
            "success": True,
            "order_code": order.order_code,
            "can_claim": can_claim,
            "name": name,
        })

    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)
    except Exception:
        logger.exception("order_api: unexpected error saving order for IP %s", _get_client_ip(request))
        return JsonResponse({"error": "Something went wrong. Please try again."}, status=500)


@require_POST
@login_required
def set_zone_api(request):
    """
    AJAX: update the logged-in user's delivery zone and optional map link.
    POST body: { zone_id: int, map_link: str (optional) }
    """
    try:
        data     = json.loads(request.body)
        zone_id  = data.get("zone_id")
        map_link = (data.get("map_link") or "").strip()

        profile, _ = UserProfile.objects.get_or_create(user=request.user)

        if zone_id:
            try:
                zone = DeliveryZone.objects.get(pk=zone_id, is_active=True)
                profile.delivery_zone = zone
            except DeliveryZone.DoesNotExist:
                return JsonResponse({"error": "Invalid zone selected."}, status=400)
        else:
            profile.delivery_zone = None

        profile.map_link = map_link[:500]
        profile.save(update_fields=["delivery_zone", "map_link"])
        return JsonResponse({"success": True})
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)


@require_POST
def feedback_api(request):
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_feedback_{ip}", 5, 3600):
        return JsonResponse({"error": "Too many submissions. Please try again later."}, status=429)

    try:
        data    = json.loads(request.body)
        stars   = int(data.get("stars") or 5)
        message = (data.get("message") or "").strip()

        # Prefer auth data over posted fields for logged-in users — prevents dumb re-entry
        if request.user.is_authenticated:
            name  = (request.user.get_full_name() or request.user.username).strip()
            try:
                phone = request.user.profile.phone or request.user.username
            except UserProfile.DoesNotExist:
                phone = request.user.username
        else:
            name  = (data.get("name") or "").strip()
            phone = (data.get("phone") or "").strip()

        if not name or not phone or not message:
            return JsonResponse({"error": "Name, phone and message are required."}, status=400)
        if len(_clean_phone(phone)) < 7:
            return JsonResponse({"error": "Invalid phone number."}, status=400)
        if stars not in range(1, 6):
            return JsonResponse({"error": "Invalid star rating."}, status=400)
        if _is_jibberish(message):
            return JsonResponse({"error": "Please write a genuine review (at least 3 meaningful words)."}, status=400)

        FeedbackSubmission.objects.create(
            name=name[:80], phone=phone[:20], stars=stars, message=message
        )
        return JsonResponse({"success": True})
    except (json.JSONDecodeError, ValueError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)


# ── AUTH VIEWS ────────────────────────────────────────────────────────────────

def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    error = None

    if request.method == "POST":
        ip           = _get_client_ip(request)
        identifier   = request.POST.get("identifier", "").strip()
        country_code = (request.POST.get("country_code") or "+977").strip()
        password     = request.POST.get("password", "")

        # IP-level rate limit: 15 attempts per 15 minutes
        if not _rate_check(f"rl_login_ip_{ip}", 15, 900):
            error = "Too many login attempts. Please try again in 15 minutes."
            return render(request, "core/login.html", {"error": error})

        # Per-identifier rate limit: 5 attempts per 15 minutes
        id_key = re.sub(r"[^a-z0-9]", "", identifier.lower())[:50]
        if id_key and not _rate_check(f"rl_login_id_{id_key}", 5, 900):
            error = "Too many attempts for this account. Please try again in 15 minutes."
            return render(request, "core/login.html", {"error": error, "form_identifier": identifier})

        # Try phone number first (username = cleaned digits), then email lookup.
        # Country code only applies when the identifier looks like a phone (no '@').
        user = None
        clean_id = re.sub(r"\D", "", identifier)
        if clean_id and "@" not in identifier:
            phone_username = phone_to_username(country_code, identifier)
            user = authenticate(request, username=phone_username, password=password)
            # Fallback: try the raw cleaned digits too (covers legacy accounts)
            if not user:
                user = authenticate(request, username=clean_id, password=password)
        if not user:
            try:
                u = User.objects.get(email__iexact=identifier)
                user = authenticate(request, username=u.username, password=password)
            except (User.DoesNotExist, User.MultipleObjectsReturned):
                pass
        if user:
            login(request, user)
            from django.utils.http import url_has_allowed_host_and_scheme
            next_url = request.GET.get("next", "")
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return redirect("dashboard")
        error = "Incorrect phone/email or password. Please try again."
        form_identifier = identifier

    return render(request, "core/login.html", {
        "error":           error,
        "form_identifier": locals().get("form_identifier", ""),
    })


# ── FORGOT PASSWORD (OTP flow) ────────────────────────────────────────────────

def _mask_dest(channel, dest):
    if channel == "sms":
        return "***" + dest[-4:] if len(dest) >= 4 else "***"
    # email
    name, _, domain = dest.partition("@")
    return (name[:2] + "***@" + domain) if domain else "***"


def forgot_password(request):
    """Step 1: pick channel (SMS or Email), enter phone / email."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    error = None
    if request.method == "POST":
        ip = _get_client_ip(request)
        # Same rate-limit budget as before to prevent OTP-request spam.
        if not _rate_check(f"rl_pwreset_{ip}", 5, 3600):
            error = "Too many reset requests. Please try again later."
            return render(request, "core/forgot_password.html", {"error": error})

        channel = (request.POST.get("channel") or "sms").strip()
        dest    = (request.POST.get("destination") or "").strip()
        if channel not in ("sms", "email") or not dest:
            error = "Please enter your phone or email."
            return render(request, "core/forgot_password.html", {"error": error})

        # Per-destination limit so a single number/email can't be a beacon.
        dest_key = re.sub(r"[^a-z0-9]", "", dest.lower())[:60]
        if not _rate_check(f"rl_otp_dest_{dest_key}", 3, 3600):
            error = "Too many codes sent to that destination. Try again later."
            return render(request, "core/forgot_password.html", {"error": error})

        user = None
        if channel == "sms":
            username = _normalize_phone(dest)
            user = User.objects.filter(username=username).first()
        else:
            user = User.objects.filter(email__iexact=dest).first()

        # Note: to avoid leaking whether an account exists, we always show
        # the "we sent a code" page. If no user matched, no OTP is created.
        if user:
            from .sms import create_and_send_otp
            otp = create_and_send_otp(user, channel, dest)
            request.session["otp_id"] = otp.pk
        request.session["otp_masked"]  = _mask_dest(channel, dest)
        request.session["otp_channel"] = channel
        return redirect("forgot-password-verify")

    return render(request, "core/forgot_password.html", {"error": error})


def forgot_password_verify(request):
    """Step 2: enter the 6-digit code + new password."""
    if request.user.is_authenticated:
        return redirect("dashboard")

    from .models import Otp
    otp_id     = request.session.get("otp_id")
    masked     = request.session.get("otp_masked", "")
    channel    = request.session.get("otp_channel", "sms")

    error = None
    if request.method == "POST":
        ip = _get_client_ip(request)
        if not _rate_check(f"rl_otp_verify_{ip}", 15, 900):
            error = "Too many attempts. Please try again in 15 minutes."
            return render(request, "core/forgot_password_verify.html",
                          {"error": error, "masked": masked, "channel": channel})

        code      = re.sub(r"\D", "", request.POST.get("code", ""))[:8]
        pw1       = request.POST.get("password", "")
        pw2       = request.POST.get("password2", "")

        if not code:
            error = "Enter the code from your phone or email."
        elif len(pw1) < 8 or not re.search(r"\d", pw1):
            error = "New password needs at least 8 characters and one number."
        elif pw1 != pw2:
            error = "Passwords do not match."
        else:
            otp = Otp.objects.filter(pk=otp_id, used=False).first() if otp_id else None
            if not otp:
                error = "That code has already been used. Request a new one."
            elif otp.is_expired:
                error = "That code has expired. Request a new one."
            elif otp.attempts >= 5:
                error = "Too many wrong tries. Request a new code."
            elif otp.code != code:
                Otp.objects.filter(pk=otp.pk).update(attempts=otp.attempts + 1)
                error = "Incorrect code. Please try again."
            else:
                user = otp.user
                user.set_password(pw1)
                user.save()
                Otp.objects.filter(pk=otp.pk).update(used=True)
                # Clean up the session
                for k in ("otp_id", "otp_masked", "otp_channel"):
                    request.session.pop(k, None)
                login(request, user)
                return redirect("dashboard")

    return render(request, "core/forgot_password_verify.html",
                  {"error": error, "masked": masked, "channel": channel})


def logout_view(request):
    logout(request)
    return redirect("home")


def csrf_failure_view(request, reason=""):
    """
    Friendly page shown when Django rejects a POST for a bad/missing/expired
    CSRF token. Gives the user a hard-refresh button and a link back to the
    page they were on. Always returns 403.
    """
    ctx = {
        "reason":   reason or "Your security token expired or your session refreshed.",
        "back_url": request.META.get("HTTP_REFERER") or "/",
    }
    return render(request, "core/csrf_failure.html", ctx, status=403)


def register_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    error     = None
    form_data = {}

    if request.method == "POST":
        # Registration spam guard — unlimited signups would let one script fill
        # the users table (and each account can then place orders).
        if not _rate_check(f"rl_register_{_get_client_ip(request)}", 10, 3600):
            return render(request, "core/register.html", {
                "error": "Too many registration attempts. Please try again later.",
                "form_data": {},
            })
        name         = request.POST.get("name", "").strip()
        phone_raw    = request.POST.get("phone", "").strip()
        country_code = (request.POST.get("country_code") or "+977").strip()
        if not country_code.startswith("+"):
            country_code = "+" + re.sub(r"\D", "", country_code)
        phone_username = phone_to_username(country_code, phone_raw)
        email     = request.POST.get("email", "").strip()
        address   = request.POST.get("address", "").strip()
        password  = request.POST.get("password", "")
        password2 = request.POST.get("password2", "")

        form_data = {"name": name, "email": email, "address": address,
                     "phone": phone_raw, "country_code": country_code}

        # Delivery address is the whole point of the account — it is what makes
        # one-click reordering work, and a rider cannot deliver without it.
        # It used to be marked "optional" on the form.
        addr_clean, addr_err = validate_delivery_address(address)
        if addr_err:
            error = addr_err
            address = ""
        else:
            address = addr_clean

        if not name:
            error = "Full name is required."
        elif country_code == "+977" and not (8 <= len(phone_username) <= 10):
            error = "Please enter a valid 10-digit Nepal phone number."
        elif country_code != "+977" and (len(phone_local) < 6 or len(phone_local) > 14):
            error = "Please enter a valid phone number for the selected country."
        elif User.objects.filter(username=phone_username).exists():
            error = "An account with this phone number already exists. Please log in."
        elif len(password) < 8:
            error = "Password must be at least 8 characters long."
        elif not re.search(r"\d", password):
            error = "Password must contain at least one number."
        elif password != password2:
            error = "Passwords do not match."
        else:
            try:
                user = User.objects.create_user(
                    username=phone_username,
                    email=email,
                    password=password,
                    first_name=name,
                )
            except IntegrityError:
                # Race with a concurrent signup for the same number — the
                # .exists() check above passed for both requests.
                error = "An account with this phone number already exists. Please log in."
            else:
                UserProfile.objects.create(
                    user=user,
                    phone=phone_username,
                    country_code=country_code,
                    address=address,
                )
                login(request, user)
                return redirect("dashboard")

    return render(request, "core/register.html", {"error": error, "form_data": form_data})


@login_required
def dashboard_view(request):
    profile, _ = UserProfile.objects.get_or_create(
        user=request.user,
        defaults={"phone": request.user.username},
    )

    success_msg = request.session.pop("dash_success", None)
    error_msg   = request.session.pop("dash_error", None)

    if request.method == "POST":
        action = request.POST.get("action")

        if action == "update_profile":
            name    = request.POST.get("name", "").strip()
            email   = request.POST.get("email", "").strip()
            address = request.POST.get("address", "").strip()
            map_link = request.POST.get("map_link", "").strip()
            name_clean, name_err = validate_customer_name(name)
            addr_clean, addr_err = validate_delivery_address(address)
            if name_err:
                request.session["dash_error"] = name_err
            elif addr_err:
                request.session["dash_error"] = addr_err
            else:
                request.user.first_name = name_clean
                request.user.email      = email
                request.user.save(update_fields=["first_name", "email"])
                profile.address = addr_clean
                profile.map_link = map_link[:500]
                # The zone is worked out FROM the address, never asked for.
                # Reading it from POST here would wipe it to None now that the
                # picker is gone from the form.
                inferred = infer_delivery_zone(addr_clean)
                if inferred:
                    profile.delivery_zone = inferred
                profile.save(update_fields=["address", "map_link", "delivery_zone"])
                request.session["dash_success"] = "Profile updated successfully."

        elif action == "change_password":
            old_pw  = request.POST.get("old_password", "")
            new_pw  = request.POST.get("new_password", "")
            new_pw2 = request.POST.get("new_password2", "")
            if not request.user.check_password(old_pw):
                request.session["dash_error"] = "Current password is incorrect."
            elif len(new_pw) < 8:
                request.session["dash_error"] = "New password must be at least 8 characters."
            elif not re.search(r"\d", new_pw):
                request.session["dash_error"] = "New password must include at least one number."
            elif new_pw != new_pw2:
                request.session["dash_error"] = "New passwords do not match."
            else:
                request.user.set_password(new_pw)
                request.user.save()
                login(request, request.user)
                request.session["dash_success"] = "Password changed successfully."

        elif action == "add_address":
            label    = request.POST.get("label", "").strip()
            addr_txt = request.POST.get("address_text", "").strip()
            if label and addr_txt:
                SavedAddress.objects.create(user=request.user, label=label, address=addr_txt)
                request.session["dash_success"] = "Address saved."
            else:
                request.session["dash_error"] = "Both label and address are required."

        elif action == "delete_address":
            addr_id = request.POST.get("address_id")
            SavedAddress.objects.filter(user=request.user, pk=addr_id).delete()
            request.session["dash_success"] = "Address removed."

        # The old "beg the admin to reset my password" action was removed —
        # dashboard "Reset password" now links to the OTP-based /forgot-password/
        # flow instead. Any stray POSTs from cached pages just fall through.

        return redirect("dashboard")

    from django.utils import timezone as _tz
    _now = _tz.now()
    orders = Order.objects.filter(
        user=request.user
    ).order_by("-created_at")[:20]
    for o in orders:
        age = (_now - o.created_at).total_seconds()
        o.can_cancel = o.status == "pending" and age <= 3600
        o.too_late   = o.status == "pending" and age > 3600

    saved_addresses = SavedAddress.objects.filter(user=request.user)
    delivery_zones  = DeliveryZone.objects.filter(is_active=True)

    return render(request, "core/dashboard.html", {
        "profile":         profile,
        "orders":          orders,
        "saved_addresses": saved_addresses,
        "delivery_zones":  delivery_zones,
        "success_msg":     success_msg,
        "error_msg":       error_msg,
    })


def about(request):
    ctx = cache.get("view_about")
    if ctx is None:
        about_page = AboutPage.load()
        about_images = list(about_page.images.order_by("order"))
        # Marquee feed — pull up to 24 active products for the scrolling strip.
        # Prioritise "fresh"-badged items, then top up with other actives.
        fresh_qs = (
            Product.objects.filter(is_active=True, badge="fresh")
            .only("id", "name", "emoji", "image", "slug")
        )
        sample_products = list(fresh_qs[:24])
        if len(sample_products) < 12:
            needed = 24 - len(sample_products)
            existing_ids = {p.id for p in sample_products}
            fill_qs = (
                Product.objects.filter(is_active=True)
                .exclude(id__in=existing_ids)
                .only("id", "name", "emoji", "image", "slug")[:needed]
            )
            sample_products.extend(list(fill_qs))
        testimonials = list(Testimonial.objects.filter(is_active=True))
        ctx = {
            "about": about_page,
            "about_images": about_images,
            "sample_products": sample_products,
            "testimonials": testimonials,
        }
        cache.set("view_about", ctx, 600)  # 10 min
    return render(request, "core/about.html", ctx)


def info(request):
    ctx = cache.get("view_info")
    if ctx is None:
        ctx = {
            "delivery": DeliveryInfo.load(),
            "faqs":     list(FAQItem.objects.filter(is_active=True)),
            "policy":   PolicyPage.load(),
        }
        cache.set("view_info", ctx, 600)  # 10 min
    return render(request, "core/info.html", ctx)


def vacancy(request):
    ctx = cache.get("view_vacancy")
    if ctx is None:
        page = VacancyPage.load()
        ctx = {
            "page":     page,
            "listings": list(VacancyListing.objects.filter(is_active=True)) if page.is_hiring else [],
        }
        cache.set("view_vacancy", ctx, 600)  # 10 min
    return render(request, "core/vacancy.html", ctx)


def product_detail(request, slug):
    cache_key = f"view_product_{slug}"
    ctx = cache.get(cache_key)
    if ctx is None:
        product = get_object_or_404(Product, slug=slug, is_active=True)
        related = list(
            Product.objects.filter(category=product.category, is_active=True, is_available=True)
            .exclude(pk=product.pk)
            .select_related("category")[:6]
        )
        nutrition_items = []
        if product.nutrition_info:
            for part in product.nutrition_info.split(","):
                part = part.strip()
                if not part:
                    continue
                if ":" in part:
                    label, value = part.split(":", 1)
                    nutrition_items.append({"label": label.strip(), "value": value.strip()})
                else:
                    nutrition_items.append({"label": part, "value": ""})
        best_for_tags = [t.strip() for t in product.best_for.split(",") if t.strip()]
        ctx = {
            "product":         product,
            "related":         related,
            "nutrition_items": nutrition_items,
            "best_for_tags":   best_for_tags,
        }
        cache.set(cache_key, ctx, 300)  # 5 min
    from .discounts import apply_discounts
    apply_discounts([ctx["product"]] + ctx["related"])
    return render(request, "core/product_detail.html", ctx)


def category_detail(request, slug):
    cache_key = f"view_category_{slug}"
    ctx = cache.get(cache_key)
    if ctx is None:
        category = get_object_or_404(Category, slug=slug)
        products = list(
            Product.objects.filter(category=category, is_active=True)
            .select_related("category", "custom_badge")
        )
        best_for_tags = [t.strip() for t in category.best_for.split(",") if t.strip()]
        ctx = {
            "category":      category,
            "products":      products,
            "best_for_tags": best_for_tags,
        }
        cache.set(cache_key, ctx, 300)  # 5 min
    from .discounts import apply_discounts
    apply_discounts(ctx["products"])
    return render(request, "core/category_detail.html", ctx)


# ── ORDER TRACKING ─────────────────────────────────────────────────────────────

def order_tracking(request, order_code):
    from django.utils import timezone
    # Rate-limit order tracking to prevent brute-force code enumeration
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_track_{ip}", 30, 300):  # 30 lookups per 5 min per IP
        from django.http import HttpResponse
        return HttpResponse("Too many requests. Please slow down.", status=429)
    order = get_object_or_404(Order, order_code=order_code, is_active=True)
    STATUS_STAGES = ["pending", "confirmed", "delivered"]
    is_cancelled = order.status == "cancelled"
    try:
        current_index = STATUS_STAGES.index(order.status)
    except ValueError:
        current_index = -1
    stages = [
        {"key": s, "label": s.capitalize(), "done": (i <= current_index)}
        for i, s in enumerate(STATUS_STAGES)
    ]
    age_seconds = (timezone.now() - order.created_at).total_seconds()
    can_cancel = order.status == "pending" and age_seconds <= 3600
    too_late   = order.status == "pending" and age_seconds > 3600
    # Offer account creation here rather than inside the cart drawer: this is a
    # real page the customer can bookmark, and it removes the whole class of
    # bug where the drawer was left stuck in a "success" state.
    can_claim = bool(
        request.GET.get("new")
        and order.user_id is None
        and not request.user.is_authenticated
        and age_seconds <= 3600
        and not User.objects.filter(
            username=phone_to_username(order.customer_country_code or "+977",
                                       order.customer_phone)).exists()
    )
    return render(request, "core/order_tracking.html", {
        "order":        order,
        "stages":       stages,
        "is_cancelled": is_cancelled,
        "can_cancel":   can_cancel,
        "too_late":     too_late,
        "just_ordered": bool(request.GET.get("new")),
        "can_claim":    can_claim,
        "claim_username": phone_to_username(order.customer_country_code or "+977",
                                            order.customer_phone),
    })


@require_POST
def cancel_order_api(request, order_code):
    from django.utils import timezone
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_cancel_{ip}", 5, 3600):
        return JsonResponse({"error": "Too many requests. Please try again later."}, status=429)
    order = get_object_or_404(Order, order_code=order_code, is_active=True)
    if order.status != "pending":
        return JsonResponse({"error": "Only pending orders can be cancelled."}, status=400)
    age_seconds = (timezone.now() - order.created_at).total_seconds()
    if age_seconds > 3600:
        return JsonResponse({"error": "Cancellation window has expired. Please contact us on WhatsApp."}, status=400)
    order.status = "cancelled"
    order.status_updated_at = timezone.now()
    order.save(update_fields=["status", "status_updated_at"])
    return JsonResponse({"success": True})


# ── INLINE LOGIN DURING CHECKOUT ───────────────────────────────────────────────

@require_POST
def checkout_login_api(request):
    """
    Sign a returning customer in WITHOUT leaving the checkout.

    Navigating to /login/ mid-checkout is how carts get lost: the cart lives
    in localStorage on the page they would be leaving, and they rarely come
    back. This authenticates in place so the order can be submitted straight
    after, cart intact.

    Same rate limit as the real login form so it cannot be used as a softer
    password-guessing endpoint.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_login_{ip}", 15, 900):
        return JsonResponse({"error": "Too many attempts. Please try again later."}, status=429)
    if request.user.is_authenticated:
        return JsonResponse({"success": True})

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    phone    = phone_to_username(data.get("country_code") or "+977",
                                 data.get("phone") or "")
    password = data.get("password") or ""
    if len(phone) < 8 or not password:
        return JsonResponse({"error": "Enter your password to continue."}, status=400)

    user = authenticate(request, username=phone, password=password)
    if user is None:
        return JsonResponse({"error": "Wrong password. Try again, or use Forgot password."}, status=400)

    login(request, user)
    # login() rotates the CSRF token. The page still holds the pre-login one,
    # so the very next POST (the order itself) would be rejected with 403 and
    # the customer would lose the order they just authenticated to place.
    # Hand back the fresh token so the client can update its forms.
    from django.middleware.csrf import get_token
    profile = getattr(user, "profile", None)
    return JsonResponse({
        "success": True,
        "has_zone": bool(profile and profile.delivery_zone_id),
        "name": user.get_full_name() or user.username,
        "csrf_token": get_token(request),
    })


# ── CLAIM ACCOUNT AFTER A GUEST ORDER ──────────────────────────────────────────

@require_POST
def claim_account_api(request):
    """
    Turn a guest who just ordered into a user with ONE field: a password.

    No OTP on purpose. Requiring a code here adds friction at the moment of
    purchase and burns SMS credit on every abandoned attempt, while buying
    little — the shop confirms the order by phone/WhatsApp anyway, which is
    the real check on that number.

    The trade-off is that an unverified number can be claimed, so this only
    works when NO account already holds it, and only for a phone that has an
    order in the last hour. Password reset still goes through OTP.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_claim_{ip}", 8, 3600):
        return JsonResponse({"error": "Too many attempts. Please try again later."}, status=429)
    if request.user.is_authenticated:
        return JsonResponse({"error": "You're already signed in."}, status=400)

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"error": "Invalid request."}, status=400)

    order_code = (data.get("order_code") or "").strip()
    password   = data.get("password") or ""

    if len(password) < 8 or not re.search(r"\d", password):
        return JsonResponse({"error": "Password must be at least 8 characters and include a number."}, status=400)

    # The order proves this person just used this phone number on this device.
    from django.utils import timezone as _tz
    from datetime import timedelta
    order = Order.objects.filter(
        order_code=order_code,
        user__isnull=True,
        created_at__gte=_tz.now() - timedelta(hours=1),
    ).first()
    if not order:
        return JsonResponse({"error": "That order can no longer be claimed. Please register normally."}, status=400)

    phone = phone_to_username(order.customer_country_code or "+977",
                              order.customer_phone)
    if len(phone) < 8:
        return JsonResponse({"error": "Please register normally."}, status=400)
    if User.objects.filter(username=phone).exists():
        return JsonResponse({"error": "An account already exists for this number. Please sign in."}, status=400)

    # They may have corrected their name on the claim card.
    typed_name = (data.get("name") or "").strip()
    if typed_name:
        cleaned, name_err = validate_customer_name(typed_name)
        if name_err:
            return JsonResponse({"error": name_err}, status=400)
        display_name = cleaned
    else:
        display_name = order.customer_name or ""
    try:
        user = User.objects.create_user(
            username=phone, password=password,
            first_name=display_name[:30],
        )
    except IntegrityError:
        return JsonResponse({"error": "An account already exists for this number. Please sign in."}, status=400)

    profile, _ = UserProfile.objects.get_or_create(user=user, defaults={"phone": phone})
    if not profile.phone:
        profile.phone = phone
    if order.delivery_address and not profile.address:
        profile.address = order.delivery_address[:300]
    profile.save()

    # Attach this order AND any other recent guest order from the same number,
    # so their dashboard is not empty the moment they land on it.
    Order.objects.filter(
        customer_phone=order.customer_phone, user__isnull=True
    ).update(user=user)

    login(request, user)
    return JsonResponse({"success": True, "redirect": "/dashboard/"})


# ── PROMO CODE VALIDATION ──────────────────────────────────────────────────────

@require_POST
def promo_validate_api(request):
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_promo_{ip}", 20, 3600):
        return JsonResponse({"error": "Too many requests."}, status=429)
    try:
        data       = json.loads(request.body)
        code_input = (data.get("code") or "").strip().upper()
        cart_total = int(data.get("cart_total", 0))

        if not code_input:
            return JsonResponse({"valid": False, "message": "Please enter a promo code."})

        from django.utils import timezone as _tz
        today = _tz.localdate()

        try:
            promo = PromoCode.objects.get(code=code_input, is_active=True)
        except PromoCode.DoesNotExist:
            return JsonResponse({"valid": False, "message": "Invalid or expired promo code."})

        if promo.valid_from and today < promo.valid_from:
            return JsonResponse({"valid": False, "message": "This code is not active yet."})
        if promo.valid_until and today > promo.valid_until:
            return JsonResponse({"valid": False, "message": "This promo code has expired."})
        if promo.max_uses > 0 and promo.uses_count >= promo.max_uses:
            return JsonResponse({"valid": False, "message": "This promo code has reached its usage limit."})
        if cart_total < promo.min_order_amount:
            return JsonResponse({
                "valid": False,
                "message": f"Minimum order of Rs. {promo.min_order_amount} required for this code.",
            })

        if promo.discount_type == "percent":
            discount = int(round(cart_total * float(promo.discount_value) / 100))
        else:
            discount = min(int(promo.discount_value), cart_total)

        return JsonResponse({
            "valid":           True,
            "discount_amount": discount,
            "message":         f"Code applied! You save Rs. {discount}.",
            "promo_id":        promo.pk,
        })

    except (json.JSONDecodeError, TypeError, ValueError):
        return JsonResponse({"error": "Invalid request."}, status=400)


# ── CONTACT & BRANCHES ─────────────────────────────────────────────────────────

def contact(request):
    branches = Branch.objects.filter(is_active=True).prefetch_related("details")

    if request.method == "POST":
        ip = _get_client_ip(request)
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

        if not _rate_check(f"rl_contact_{ip}", 5, 3600):
            if is_ajax:
                return JsonResponse({"error": "Too many submissions. Please try again later."}, status=429)
            return redirect("contact")

        try:
            data = json.loads(request.body)
        except (json.JSONDecodeError, TypeError):
            if is_ajax:
                return JsonResponse({"error": "Invalid request."}, status=400)
            return redirect("contact")

        subject = (data.get("subject") or "").strip()
        message = (data.get("message") or "").strip()

        if request.user.is_authenticated:
            name  = (request.user.get_full_name() or request.user.username).strip()
            email = request.user.email or ""
            try:
                phone = request.user.profile.phone or request.user.username
            except UserProfile.DoesNotExist:
                phone = request.user.username
        else:
            name  = (data.get("name") or "").strip()
            email = (data.get("email") or "").strip()
            phone = (data.get("phone") or "").strip()
            if not email and not phone:
                return JsonResponse({"error": "Please provide at least an email or phone number."}, status=400)

        if not name or not subject or not message:
            return JsonResponse({"error": "Name, subject, and message are required."}, status=400)

        ContactMessage.objects.create(
            name=name[:100], email=email[:254],
            phone=phone[:20], subject=subject[:200],
            message=message,
        )
        return JsonResponse({"success": True})

    return render(request, "core/contact.html", {
        "branches": branches,
        "page": ContactPage.load(),
    })


# ── PRODUCTION UTILS ──────────────────────────────────────────────────────────

def robots_txt(request):
    """Render robots.txt template with dynamic hostname."""
    return render(
        request, 
        "robots.txt", 
        {"scheme": request.scheme, "host": request.get_host()}, 
        content_type="text/plain"
    )


def sitemap_xml(request):
    """Render sitemap.xml with all pages, categories, and active products."""
    ctx = {
        "scheme":             request.scheme,
        "host":               request.get_host(),
        # Only categories that actually have something to show — an empty
        # category page is thin content Google may flag.
        "sitemap_categories": Category.objects.filter(products__is_active=True).distinct().only("slug"),
        "sitemap_products":   Product.objects.filter(is_active=True).only("slug"),
    }
    return render(request, "sitemap.xml", ctx, content_type="application/xml")


@require_POST
def error_report_api(request):
    """
    Receives client-side JS errors from window.onerror / unhandledrejection.
    Rate-limited hard because it is an unauthenticated POST endpoint.
    """
    ip = _get_client_ip(request)
    if not _rate_check(f"rl_errrpt_{ip}", 60, 3600):
        return JsonResponse({"ok": False}, status=429)

    # Only accept from our own origin — Cloudflare Tunnel means the Host header
    # is authoritative here (verified against ALLOWED_HOSTS by Django already).
    origin = request.META.get("HTTP_ORIGIN", "")
    host   = request.get_host()
    if origin and host not in origin:
        return JsonResponse({"ok": False}, status=400)

    try:
        data = json.loads(request.body or "{}")
    except (json.JSONDecodeError, TypeError):
        return JsonResponse({"ok": False}, status=400)

    message = (data.get("message") or "").strip()[:500]
    if not message:
        return JsonResponse({"ok": False}, status=400)

    from .error_capture import record_client_error
    record_client_error(
        message=message,
        stack=(data.get("stack") or "")[:8000],
        url=(data.get("url") or "")[:500],
        user_agent=(request.META.get("HTTP_USER_AGENT") or "")[:400],
        ip=ip if ip and ip != "unknown" else None,
        user_id=request.user.pk if request.user.is_authenticated else None,
    )
    return JsonResponse({"ok": True})


def health_check(request):
    """Health check for load balancers / uptime monitoring.

    Actually pings the database — returns HTTP 503 if it's unreachable so a
    monitor or load balancer can detect a real outage instead of always
    seeing 'healthy'.
    """
    from django.db import connection
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        db_ok = True
    except Exception:
        logger.exception("health_check: database ping failed")
        db_ok = False

    return JsonResponse(
        {
            "status":   "healthy" if db_ok else "degraded",
            "app":      "falfruit",
            "database": "connected" if db_ok else "error",
        },
        status=200 if db_ok else 503,
    )
