from django.core.cache import cache
from .models import (
    SiteSettings, Branch, Product, FooterLink, HeroVideo, HeroPhoto,
    DeliveryZone, SITE_CTX_CACHE_KEY,
)

_CTX_CACHE_KEY = SITE_CTX_CACHE_KEY
_CTX_TTL       = 60   # Lowered to 1 minute to ensure admin changes reflect faster


def _active_sale_banner():
    """The live sale to announce site-wide, or None. Isolated + fail-safe so a
    discount hiccup can never take down the whole context processor."""
    try:
        from .discounts import active_banner
        return active_banner()
    except Exception:
        return None


def site_settings(request):
    """
    Injects global data into every template context — available on all pages
    including 404/500 error pages.

    All 8 DB queries are cached for 5 minutes so repeated page loads hit 0 queries.
    Cache is busted automatically on TTL expiry (admin saves are infrequent enough
    that a 5-min delay is acceptable for a content site).
    """
    ctx = cache.get(_CTX_CACHE_KEY)
    if ctx is not None:
        return ctx

    try:
        ctx = {
            "settings":            SiteSettings.load(),
            "branches":            list(Branch.objects.filter(is_active=True).prefetch_related("details")),
            "footer_quick":        list(FooterLink.objects.filter(column="quick")),
            # Custom links for the other two footer columns — previously only
            # the "quick" column was ever rendered, so links added to
            # Products/Contact in admin silently never appeared.
            "footer_products_links": list(FooterLink.objects.filter(column="products")),
            "footer_contact_links":  list(FooterLink.objects.filter(column="contact")),
            "footer_nav_products": list(Product.objects.filter(is_active=True).only("name", "slug")[:4]),
            # Active zones for the checkout zone-picker popup
            "delivery_zones":      list(DeliveryZone.objects.filter(is_active=True)),
            "hero_videos":         list(HeroVideo.objects.filter(is_active=True).exclude(device="mobile").values_list("video", flat=True)),
            "hero_videos_mobile":  list(HeroVideo.objects.filter(is_active=True).exclude(device="desktop").values_list("video", flat=True)),
            "hero_photos":         list(HeroPhoto.objects.filter(is_active=True).exclude(device="mobile").values_list("photo", flat=True)),
            "hero_photos_mobile":  list(HeroPhoto.objects.filter(is_active=True).exclude(device="desktop").values_list("photo", flat=True)),
            "hero_photo_fallback": HeroPhoto.objects.filter(is_active=True).exclude(device="mobile").values_list("photo", flat=True).first(),
            # Separate mobile fallback so a DESKTOP-only photo never leaks onto
            # phones via --hero-bg / preload (it was shown on both before).
            "hero_photo_fallback_mobile": HeroPhoto.objects.filter(is_active=True).exclude(device="desktop").values_list("photo", flat=True).first(),
            # Per-clip playback settings, keyed by the same /media/ URL the
            # data-videos attribute carries. Kept SEPARATE from those lists so
            # the existing pipe-joined contract is untouched — the player looks
            # a clip up here and falls back to sane defaults when absent.
            "hero_video_settings": {
                f"/media/{v.video}": {"rate": v.playback_speed, "hold": v.hold_last_frame}
                for v in HeroVideo.objects.filter(is_active=True).only(
                    "video", "playback_speed", "hold_last_frame")
            },
            # Live sale banner (or None). Busted from cache on any DiscountCampaign
            # change; a date-boxed sale otherwise reflects within the 60s TTL.
            "sale_banner": _active_sale_banner(),
        }
    except Exception:
        # DB unavailable — return safe empty context so 404/500 pages still render
        ctx = {
            "settings": None, "branches": [], "footer_quick": [],
            "footer_products_links": [], "footer_contact_links": [],
            "footer_nav_products": [], "delivery_zones": [],
            "hero_videos": [], "hero_videos_mobile": [],
            "hero_photos": [], "hero_photos_mobile": [], "hero_photo_fallback": None,
            "hero_photo_fallback_mobile": None,
            "hero_video_settings": {},
            "sale_banner": None,
        }
        return ctx

    cache.set(_CTX_CACHE_KEY, ctx, _CTX_TTL)
    return ctx
