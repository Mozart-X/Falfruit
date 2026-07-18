from django.urls import path, include, re_path
from django.conf import settings

from core.admin import falfruit_admin
from core.media import media_serve
from core.views import robots_txt, sitemap_xml, health_check

urlpatterns = [
    # Admin — non-default path hardens against credential-stuffing bots
    path("godpanel/", falfruit_admin.urls),
    path("robots.txt", robots_txt),
    path("sitemap.xml", sitemap_xml),
    path("health/", health_check),
    path("", include("core.urls")),
    # Range-aware media serving (django.views.static.serve ignores Range,
    # which breaks iOS video playback). Use nginx for /media/ in high-traffic production.
    re_path(r"^media/(?P<path>.*)$", media_serve, {"document_root": settings.MEDIA_ROOT}),
]
