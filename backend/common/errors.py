"""Format d'erreur unique de l'API (cahier 7.2)."""

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, JsonResponse
from rest_framework import exceptions, status
from rest_framework.response import Response

from .context import get_correlation_id

logger = logging.getLogger(__name__)


class ApiError(Exception):
    status_code = 400
    code = "VALIDATION_ERROR"
    message = "Requête invalide."

    def __init__(self, message=None, *, fields=None, headers=None):
        super().__init__(message or self.message)
        self.message = message or self.message
        self.fields = fields or {}
        self.headers = headers or {}


def _make(name, status_code, code, message):
    return type(name, (ApiError,), {"status_code": status_code, "code": code, "message": message})


ValidationFailed = _make("ValidationFailed", 400, "VALIDATION_ERROR", "Entrée invalide.")
NotAuthenticated = _make("NotAuthenticated", 401, "NOT_AUTHENTICATED", "Authentification requise.")
MfaRequired = _make("MfaRequired", 401, "MFA_REQUIRED", "Une vérification MFA est requise.")
Forbidden = _make("Forbidden", 403, "FORBIDDEN", "Action interdite.")
NotFound = _make("NotFound", 404, "NOT_FOUND", "Objet introuvable.")
VersionConflict = _make("VersionConflict", 409, "VERSION_CONFLICT", "L'objet a été modifié entre-temps.")
InvalidTransition = _make("InvalidTransition", 409, "INVALID_TRANSITION", "Transition refusée.")
AlreadyTaken = _make("AlreadyTaken", 409, "ALREADY_TAKEN", "Déjà pris en charge.")
InvitationExpired = _make("InvitationExpired", 410, "INVITATION_EXPIRED", "Invitation expirée.")
IdempotencyMismatch = _make(
    "IdempotencyMismatch", 422, "IDEMPOTENCY_MISMATCH", "Clé d'idempotence réutilisée avec un autre corps."
)
ApprovalStale = _make(
    "ApprovalStale", 409, "APPROVAL_STALE", "La proposition a changé : une nouvelle approbation est nécessaire."
)
ActionExpired = _make("ActionExpired", 410, "ACTION_EXPIRED", "Cette proposition a expiré.")
QuotaExceeded = _make("QuotaExceeded", 429, "QUOTA_EXCEEDED", "Quota de l'assistant atteint pour ce mois.")
AssistantUnavailable = _make(
    "AssistantUnavailable", 503, "ASSISTANT_UNAVAILABLE", "L'assistant est indisponible. Utilisez les formulaires."
)
FileNotReady = _make("FileNotReady", 409, "FILE_NOT_READY", "Le fichier est encore en cours d'analyse.")
FileRejected = _make("FileRejected", 409, "FILE_REJECTED", "Ce fichier a été refusé par l'analyse de sécurité.")
ServiceUnavailable = _make("ServiceUnavailable", 503, "SERVICE_UNAVAILABLE", "Service momentanément indisponible.")
TenantOwner = _make(
    "TenantOwner", 409, "TENANT_OWNER", "Transférez ou fermez d'abord l'espace client dont vous êtes propriétaire."
)
RateLimited = _make("RateLimited", 429, "RATE_LIMITED", "Trop de tentatives. Réessayez plus tard.")


def error_body(code, message, fields=None):
    return {
        "error": {
            "code": code,
            "message": message,
            "fields": fields or {},
            "correlation_id": get_correlation_id(),
        }
    }


def exception_handler(exc, context):
    if isinstance(exc, ApiError):
        return Response(error_body(exc.code, exc.message, exc.fields), status=exc.status_code, headers=exc.headers)
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    if not isinstance(exc, exceptions.APIException):
        return None  # 500 : traité par handler500, journalisé par Django.

    headers = {}
    if isinstance(exc, exceptions.ValidationError):
        detail = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        return Response(error_body("VALIDATION_ERROR", ValidationFailed.message, detail), status=400)
    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        code, message, http = "NOT_AUTHENTICATED", NotAuthenticated.message, 401
    elif isinstance(exc, exceptions.PermissionDenied):
        code, message, http = "FORBIDDEN", Forbidden.message, 403
    elif isinstance(exc, exceptions.NotFound):
        code, message, http = "NOT_FOUND", NotFound.message, 404
    elif isinstance(exc, exceptions.Throttled):
        code, message, http = "RATE_LIMITED", RateLimited.message, 429
        if exc.wait:
            headers["Retry-After"] = str(int(exc.wait))
    elif isinstance(exc, exceptions.ParseError | exceptions.UnsupportedMediaType):
        code, message, http = "VALIDATION_ERROR", "Corps de requête illisible.", 400
    elif isinstance(exc, exceptions.MethodNotAllowed):
        code, message, http = "METHOD_NOT_ALLOWED", "Méthode non autorisée.", 405
    else:
        code, message, http = "ERROR", str(exc.detail), exc.status_code
    return Response(error_body(code, message), status=http, headers=headers)


def handler404(request, exception=None):
    return JsonResponse(error_body("NOT_FOUND", NotFound.message), status=status.HTTP_404_NOT_FOUND)


def handler500(request):
    return JsonResponse(error_body("INTERNAL_ERROR", "Erreur interne."), status=500)
