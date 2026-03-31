from django.urls import path, include, re_path
from django.conf import settings
from django.views.static import serve

from core.admin import falfruit_admin
from core.views import robots_txt, sitemap_xml, health_check

urlpatterns = [
    # Admin — non-default path hardens against credential-stuffing bots
    path("godpanel/", falfruit_admin.urls),
    path("robots.txt", robots_txt),
    path("sitemap.xml", sitemap_xml),
    path("health/", health_check),
    path("", include("core.urls")),
    # Serve media files in all environments (use nginx in high-traffic production)
    re_path(r"^media/(?P<path>.*)$", serve, {"document_root": settings.MEDIA_ROOT}),
]
