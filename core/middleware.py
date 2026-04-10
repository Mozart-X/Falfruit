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
