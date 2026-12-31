"""Authentification par jeton : en-tête Authorization (mobile) ou cookie httpOnly (web), cahier 7.1.

Le web ne voit jamais ses jetons : ils vivent dans des cookies httpOnly, Secure, SameSite. Toute requête
d'écriture authentifiée par cookie doit porter l'en-tête X-CSRF-Token, comparé à la valeur signée dans le
jeton lui-même : un site tiers ne peut ni la lire ni la deviner.
"""

from django.conf import settings
from django.utils.crypto import constant_time_compare
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework_simplejwt.authentication import JWTAuthentication

from .errors import Forbidden

ACCESS_COOKIE = "nysas_access"
REFRESH_COOKIE = "nysas_refresh"
CSRF_COOKIE = "nysas_csrf"
REFRESH_PATH = "/api/v1/auth"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def check_csrf(request, token):
    sent = request.headers.get("X-CSRF-Token", "")
    expected = token.get("csrf", "")
    if not sent or not expected or not constant_time_compare(sent, expected):
        raise Forbidden("Jeton CSRF absent ou invalide.")


class JWTCookieAuthentication(JWTAuthentication):
    def authenticate(self, request):
        if self.get_header(request) is not None:
            return super().authenticate(request)
        raw = request.COOKIES.get(ACCESS_COOKIE)
        if not raw:
            return None
        token = self.get_validated_token(raw)
        if request.method not in SAFE_METHODS:
            check_csrf(request, token)
        return self.get_user(token), token


def set_session_cookies(response, tokens: dict):
    secure = settings.APP_ENV not in ("local", "test")
    common = {"secure": secure, "samesite": "Lax"}
    jwt = settings.SIMPLE_JWT
    response.set_cookie(
        ACCESS_COOKIE, tokens["access"], httponly=True, max_age=int(jwt["ACCESS_TOKEN_LIFETIME"].total_seconds()),
        path="/", **common,
    )  # fmt: skip
    refresh_age = int(jwt["REFRESH_TOKEN_LIFETIME"].total_seconds())
    response.set_cookie(
        REFRESH_COOKIE, tokens["refresh"], httponly=True, max_age=refresh_age, path=REFRESH_PATH, **common
    )
    # Lisible par le script de la page, qui le recopie dans X-CSRF-Token.
    response.set_cookie(CSRF_COOKIE, tokens["csrf"], httponly=False, max_age=refresh_age, path="/", **common)


def clear_session_cookies(response):
    response.delete_cookie(ACCESS_COOKIE, path="/", samesite="Lax")
    response.delete_cookie(REFRESH_COOKIE, path=REFRESH_PATH, samesite="Lax")
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="Lax")


class JWTCookieScheme(OpenApiAuthenticationExtension):
    target_class = "common.authentication.JWTCookieAuthentication"
    name = ["jwtAuth", "cookieAuth"]

    def get_security_definition(self, auto_schema):
        return [
            {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
            {"type": "apiKey", "in": "cookie", "name": ACCESS_COOKIE},
        ]
