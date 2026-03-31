from django.core.cache import cache
from .models import SiteSettings, Branch, Product, FooterLink, HeroVideo, HeroPhoto, SITE_CTX_CACHE_KEY

_CTX_CACHE_KEY = SITE_CTX_CACHE_KEY
_CTX_TTL       = 300  # 5 minutes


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

    ctx = {
        "settings":            SiteSettings.load(),
        # prefetch_related avoids N+1 when template iterates branch.details.all
        "branches":            list(Branch.objects.filter(is_active=True).prefetch_related("details")),
        "footer_quick":        list(FooterLink.objects.filter(column="quick")),
        "footer_nav_products": list(Product.objects.filter(is_active=True).only("name")[:4]),
        "hero_videos":         list(HeroVideo.objects.filter(is_active=True).exclude(device="mobile").values_list("video", flat=True)),
        "hero_videos_mobile":  list(HeroVideo.objects.filter(is_active=True).exclude(device="desktop").values_list("video", flat=True)),
        "hero_photos":         list(HeroPhoto.objects.filter(is_active=True).exclude(device="mobile").values_list("photo", flat=True)),
        "hero_photos_mobile":  list(HeroPhoto.objects.filter(is_active=True).exclude(device="desktop").values_list("photo", flat=True)),
        "hero_photo_fallback": HeroPhoto.objects.filter(is_active=True).exclude(device="mobile").values_list("photo", flat=True).first(),
    }
    cache.set(_CTX_CACHE_KEY, ctx, _CTX_TTL)
    return ctx
