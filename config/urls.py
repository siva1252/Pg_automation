from django.contrib import admin
from django.urls import include, path, re_path

from . import spa

admin.site.site_header = "PG Rent - superuser admin"

urlpatterns = [
    path("admin/", admin.site.urls),          # superuser fallback only; day-to-day work is in the React app
    path("api/whatsapp/", include("integrations.whatsapp.urls")),
    path("api/", include("apps.api.urls")),
    # Everything else is a React route.
    re_path(r"^(?!api/|admin/|static/).*$", spa.index, name="spa"),
]
