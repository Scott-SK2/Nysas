import logging
import uuid

from django.core.cache import cache
from django.db import connection
from django.http import JsonResponse

from .context import set_correlation_id

logger = logging.getLogger(__name__)


class HealthMiddleware:
    """Sondes de l'hébergeur, servies avant tout le reste : elles arrivent en HTTP interne, avec un en-tête
    Host quelconque, et ne doivent ni être redirigées vers HTTPS ni refusées par ALLOWED_HOSTS.

    /healthz : le processus répond. /readyz : la base et Redis répondent aussi (503 sinon)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == "/healthz":
            return JsonResponse({"status": "ok"})
        if request.path == "/readyz":
            checks = {"database": _database_ok(), "cache": _cache_ok()}
            ready = all(checks.values())
            body = {"status": "ok" if ready else "unavailable", "checks": checks}
            return JsonResponse(body, status=200 if ready else 503)
        return self.get_response(request)


def _database_ok() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True
    except Exception:
        logger.exception("readyz: base de données injoignable")
        return False


def _cache_ok() -> bool:
    try:
        cache.set("readyz", "1", 10)
        return cache.get("readyz") == "1"
    except Exception:
        logger.exception("readyz: cache injoignable")
        return False


class CorrelationIdMiddleware:
    """Attribue un X-Correlation-Id à chaque requête ; il est repris dans les journaux et l'audit."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Correlation-Id", "")
        try:
            correlation_id = str(uuid.UUID(incoming))
        except ValueError:
            correlation_id = str(uuid.uuid4())
        set_correlation_id(correlation_id)
        request.correlation_id = correlation_id
        response = self.get_response(request)
        response["X-Correlation-Id"] = correlation_id
        return response
