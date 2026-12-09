"""Serves the React app's index.html for every non-API URL, so client-side routes
(/rent/12, /tenants, ...) work on refresh and deep links."""
from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

NOT_BUILT = """<!doctype html><meta charset=utf-8><title>PG Rent</title>
<body style="font-family:system-ui;max-width:560px;margin:80px auto;line-height:1.5">
<h1>Frontend not built</h1>
<p>For development run <code>npm run dev</code> in <code>frontend/</code> and open
<a href="http://127.0.0.1:5173">http://127.0.0.1:5173</a>.</p>
<p>To serve it from Django run <code>npm run build</code> in <code>frontend/</code>, then reload this page.</p>"""


@never_cache
@ensure_csrf_cookie
def index(request, *args, **kwargs):
    path = settings.FRONTEND_DIST / "index.html"
    if not path.exists():
        return HttpResponse(NOT_BUILT, status=503)
    return HttpResponse(path.read_text(encoding="utf-8"))
