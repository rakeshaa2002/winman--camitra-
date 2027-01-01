from django.conf import settings
from django.contrib import admin
from django.db.transaction import non_atomic_requests
from django.http import FileResponse, JsonResponse
from django.urls import include, path, re_path
from django.views.decorators.http import require_safe


@non_atomic_requests  # no database for these two: they answer while it is away
def health(request):
    return JsonResponse({"ok": True})


@non_atomic_requests
@require_safe
def page(request):
    """The built React page. It gets every address that is not the API and finds out by itself what to draw."""
    return FileResponse(open(settings.CAMITRA_PAGE / "index.html", "rb"), content_type="text/html; charset=utf-8",
                        headers={"Cache-Control": "no-cache", "X-Robots-Tag": "noindex"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", health),
    path("api/", include("apps.core.urls")),
    path("api/", include("apps.taxrules.urls")),
    path("api/", include("apps.computation.urls")),
    path("api/", include("apps.salary.urls")),
    path("api/", include("apps.documents.urls")),
    path("api/", include("apps.imports.urls")),
    path("api/", include("apps.portal.urls")),
    path("api/", include("apps.filing.urls")),
    path("api/", include("apps.practice.urls")),
    path("api/", include("apps.gst.urls")),
    path("api/", include("apps.sheet.urls")),
    path("api/", include("apps.tds.urls")),
    path("api/", include("apps.accounting.urls")),
]
if settings.CAMITRA_PUBLIC:
    urlpatterns.append(re_path(r"^(?!(?:api|admin|static|assets|healthz)(?:/|$))", page))
