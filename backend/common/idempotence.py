"""Idempotency-Key (cahier 7.1) : même clé et même corps -> réponse d'origine ; corps différent -> 422."""

import functools
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .errors import IdempotencyMismatch, ValidationFailed
from .models import IdempotencyKey


def _request_hash(request) -> str:
    body = json.dumps(request.data, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(f"{request.method}\n{request.path}\n{body}".encode()).hexdigest()


def idempotent(view_method):
    @functools.wraps(view_method)
    def wrapper(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key", "").strip()
        if not key or len(key) > 200:
            raise ValidationFailed(fields={"Idempotency-Key": ["En-tête obligatoire (200 caractères au plus)."]})
        request_hash = _request_hash(request)
        now = timezone.now()
        with transaction.atomic():
            # Verrou consultatif : deux requêtes simultanées portant la même clé s'exécutent l'une après l'autre.
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"{request.user.pk}:{key}"])
            existing = IdempotencyKey.objects.filter(user=request.user, key=key).first()
            if existing and existing.expires_at > now:
                if existing.request_hash != request_hash:
                    raise IdempotencyMismatch()
                return Response(existing.response["body"], status=existing.response["status"])
            response = view_method(self, request, *args, **kwargs)
            if 200 <= response.status_code < 300:
                if existing:
                    existing.delete()
                IdempotencyKey.objects.create(
                    user=request.user,
                    key=key,
                    request_hash=request_hash,
                    response={
                        "status": response.status_code,
                        "body": json.loads(JSONRenderer().render(response.data)) if response.data is not None else None,
                    },
                    expires_at=now + timedelta(hours=settings.NYSAS["IDEMPOTENCY_RETENTION_HOURS"]),
                )
            return response

    return wrapper
