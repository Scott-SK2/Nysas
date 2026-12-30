from django.conf import settings
from rest_framework.permissions import BasePermission

from .errors import MfaRequired, NotAuthenticated


class IsAuthenticatedWithMfa(BasePermission):
    """Authentification obligatoire ; MFA obligatoire pour owner, org_admin et platform_admin (11.1).

    Une vue peut poser `mfa_exempt = True` (profil, enrôlement MFA) pour rester joignable avant l'enrôlement.
    """

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated:
            raise NotAuthenticated()
        if (
            settings.NYSAS["MFA_ENFORCED"]
            and not getattr(view, "mfa_exempt", False)
            and not user.mfa_enabled
            and user.mfa_required
        ):
            raise MfaRequired("Activez la MFA pour continuer : votre rôle l'exige.")
        return True
