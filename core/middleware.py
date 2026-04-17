"""
SeparateAdminSessionMiddleware
-------------------------------
Keeps /godpanel/ admin sessions completely isolated from customer sessions.

  Admin panel  → reads/writes cookie: 'admin_sid'
  Customer site → reads/writes cookie: 'sessionid'

Without this, logging into the admin also logs you in on the customer site
(and vice-versa), because Django uses one session cookie for the whole domain.

Must be listed BEFORE SessionMiddleware in settings.MIDDLEWARE.
"""

_ADMIN_PREFIX = "/godpanel/"
_ADMIN_COOKIE = "admin_sid"
_SITE_COOKIE  = "sessionid"   # Django's default SESSION_COOKIE_NAME


class SeparateAdminSessionMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        is_admin = request.path.startswith(_ADMIN_PREFIX)

        if is_admin:
            # For admin requests: present admin_sid as sessionid to SessionMiddleware.
            # Also hide the real site sessionid so the admin never picks up a
            # customer session.
            admin_val = request.COOKIES.get(_ADMIN_COOKIE)
            patched = {k: v for k, v in request.COOKIES.items()
                       if k not in (_SITE_COOKIE, _ADMIN_COOKIE)}
            if admin_val:
                patched[_SITE_COOKIE] = admin_val
            request.COOKIES = patched

        response = self.get_response(request)

        if is_admin and _SITE_COOKIE in response.cookies:
            # Rename the outgoing session cookie: sessionid → admin_sid
            src = response.cookies[_SITE_COOKIE]
            response.cookies[_ADMIN_COOKIE] = src.value
            dst = response.cookies[_ADMIN_COOKIE]
            for attr in ("expires", "path", "domain", "secure", "httponly", "samesite", "max-age"):
                val = src.get(attr)
                if val:
                    dst[attr] = val
            dst["path"] = "/"   # cookie must be sent on all paths
            del response.cookies[_SITE_COOKIE]

        return response


# ══════════════════════════════════════════════════════════════════════════════
#  CanonicalHostMiddleware
#  ------------------------
#  Forces all traffic to a single canonical host via 301 redirect.
#  Prevents "duplicate content" penalties from www vs non-www and
#  fixes the "page does not redirect to another URL" SEO error.
#
#  Set CANONICAL_HOST in settings (e.g. "falfruit.com" or "www.falfruit.com").
#  Leave unset to disable the redirect.
# ══════════════════════════════════════════════════════════════════════════════

from django.conf import settings
from django.http import HttpResponsePermanentRedirect


class CanonicalHostMiddleware:
    """
    301-redirects any request whose Host header doesn't match
    settings.CANONICAL_HOST to the canonical version. Skips localhost,
    IP-only hosts, and health check endpoints.
    """

    def __init__(self, get_response):
        self.get_response = get_response
        self.canonical = getattr(settings, "CANONICAL_HOST", "") or ""

    def __call__(self, request):
        if self.canonical:
            host = request.get_host().split(":")[0].lower()
            # Skip local / IP-only / health hosts
            skip = (
                not host
                or host in ("localhost", "127.0.0.1", "0.0.0.0")
                or host.replace(".", "").isdigit()
                or request.path.startswith("/health")
            )
            if not skip and host != self.canonical.lower():
                new_url = f"{request.scheme}://{self.canonical}{request.get_full_path()}"
                return HttpResponsePermanentRedirect(new_url)
        return self.get_response(request)


# ══════════════════════════════════════════════════════════════════════════════
#  PublicCacheHeadersMiddleware
#  -----------------------------
#  Adds Cache-Control headers to GET responses on public pages so that
#  Cloudflare / browsers can serve cached copies, dramatically improving
#  the server response time SEO metric.
# ══════════════════════════════════════════════════════════════════════════════

_CACHEABLE_PREFIXES = (
    "/", "/about/", "/info/", "/contact/", "/vacancy/",
    "/products/", "/category/",
)
_NO_CACHE_PREFIXES = (
    "/godpanel/", "/api/", "/login/", "/logout/", "/register/",
    "/dashboard/", "/orders/",
)


class PublicCacheHeadersMiddleware:
    """
    Sets Cache-Control on GET responses for public read-only pages.
    - Public HTML: 5 min browser, 1 hour CDN (with stale-while-revalidate).
    - Private/API: explicit no-store to avoid leaking cached personalised data.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Skip non-GET and error responses
        if request.method != "GET" or response.status_code >= 400:
            return response

        path = request.path

        # Never cache authenticated / API / admin surfaces
        if any(path.startswith(p) for p in _NO_CACHE_PREFIXES):
            response["Cache-Control"] = "private, no-store, max-age=0"
            return response

        # Skip if view already set an explicit Cache-Control
        if "Cache-Control" in response:
            return response

        # Home page has auth-dependent content (nav, cart button, data-logged-in)
        # — browser cache only (no CDN) to avoid Cloudflare serving a logged-in
        # version to anonymous visitors (and to prevent stale hero-video data).
        if path == "/":
            response["Cache-Control"] = "private, max-age=0, must-revalidate"
            return response

        # Other public HTML pages — fast from CDN, quick to refresh
        response["Cache-Control"] = (
            "public, max-age=120, s-maxage=300, stale-while-revalidate=3600"
        )
        return response
