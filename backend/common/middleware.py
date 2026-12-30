import uuid

from .context import set_correlation_id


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
