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
from django.middleware.gzip import GZipMiddleware
from django.utils.cache import patch_vary_headers


class SelectiveGZipMiddleware(GZipMiddleware):
    """
    GZip everything except /media/. Videos and images are already compressed —
    re-gzipping an MP4 burns CPU on every request for ~0% size gain, strips
    Content-Length (browsers lose download progress), and interferes with the
    206 partial responses that video streaming depends on.
    """

    def process_response(self, request, response):
        if request.path.startswith("/media/"):
            return response
        return super().process_response(request, response)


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

_NO_CACHE_PREFIXES = (
    "/godpanel/", "/api/", "/login/", "/logout/", "/register/",
    "/dashboard/", "/orders/", "/health",
)


class PublicCacheHeadersMiddleware:
    """
    Sets Cache-Control on GET responses for public read-only pages.
    - Public HTML: short browser cache, longer CDN cache (stale-while-revalidate).
    - Private/API/health: explicit no-store to avoid leaking cached personalised
      data or masking outages behind a CDN-cached /health response.
    - Any request carrying a session cookie is treated as personalised: every
      page renders auth-dependent chrome (nav, cart, and the contact page even
      embeds the user's email/phone), so it must NEVER be publicly cacheable.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Skip non-GET and error responses
        if request.method != "GET" or response.status_code >= 400:
            return response

        # A view that set its own Cache-Control knows best (e.g. products_api
        # deliberately serves anonymous catalogue data with public max-age=60).
        if "Cache-Control" in response:
            return response

        path = request.path

        # Never cache authenticated / API / admin / health surfaces
        if any(path.startswith(p) for p in _NO_CACHE_PREFIXES):
            response["Cache-Control"] = "private, no-store, max-age=0"
            return response

        # Uploaded media is immutable-ish (re-uploads get new filenames) — let
        # browsers and the CDN hold onto it.
        if path.startswith("/media/"):
            response["Cache-Control"] = "public, max-age=86400"
            return response

        # Personalised traffic: anyone with a session cookie sees auth-dependent
        # HTML — keep it out of shared caches entirely.
        if request.COOKIES.get("sessionid"):
            response["Cache-Control"] = "private, max-age=0, must-revalidate"
            return response

        # Home page rotates hero media and has auth-dependent chrome — browser
        # revalidation only, no CDN copy.
        if path == "/":
            response["Cache-Control"] = "private, max-age=0, must-revalidate"
            return response

        # Anonymous public HTML — fast from CDN, quick to refresh. Vary: Cookie
        # tells spec-respecting caches the logged-in variant differs.
        response["Cache-Control"] = (
            "public, max-age=120, s-maxage=300, stale-while-revalidate=3600"
        )
        patch_vary_headers(response, ("Cookie",))
        return response
