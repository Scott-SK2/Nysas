"""Comptes : connexion, MFA, récupération du mot de passe, profil."""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.audit import services as audit
from common.errors import MfaRequired, NotAuthenticated, RateLimited, ValidationFailed

from .models import PasswordResetToken, User

BACKUP_CODE_COUNT = 10


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def check_password_strength(password, user=None):
    try:
        validate_password(password, user)
    except ValidationError as exc:
        raise ValidationFailed(fields={"password": list(exc.messages)})


# --- Connexion -----------------------------------------------------------------------------------------------


def _failure_key(email: str) -> str:
    return "login-failures:" + hashlib.sha256(email.lower().encode()).hexdigest()


def _check_rate_limit(email):
    if cache.get(_failure_key(email), 0) >= settings.NYSAS["LOGIN_MAX_FAILURES"]:
        window = settings.NYSAS["LOGIN_FAILURE_WINDOW_SECONDS"]
        raise RateLimited(headers={"Retry-After": str(window)})


def _register_failure(email):
    key = _failure_key(email)
    cache.add(key, 0, settings.NYSAS["LOGIN_FAILURE_WINDOW_SECONDS"])
    cache.incr(key)


def _verify_otp(user, code: str) -> bool:
    """Code TOTP à 6 chiffres, ou code de secours à usage unique. django-otp temporise après chaque échec ;
    chaque code n'est donc présenté qu'au type d'appareil qui peut le reconnaître."""
    code = code.replace(" ", "")
    model = TOTPDevice if code.isdigit() and len(code) == 6 else StaticDevice
    return any(device.verify_token(code) for device in model.objects.filter(user=user, confirmed=True))


def issue_tokens(user) -> dict:
    refresh = RefreshToken.for_user(user)
    # Valeur anti-CSRF signée dans les deux jetons ; elle ne sert qu'à l'authentification par cookie.
    refresh["csrf"] = secrets.token_urlsafe(24)
    return {"access": str(refresh.access_token), "refresh": str(refresh), "csrf": refresh["csrf"]}


def login(email: str, password: str, otp: str | None = None) -> dict:
    email = email.strip().lower()
    _check_rate_limit(email)
    user = User.objects.filter(email__iexact=email, status=User.Status.ACTIVE).first()
    if user is None:
        # Même coût de calcul que pour un compte existant, pour ne pas révéler son existence.
        User().set_password(password)
        _register_failure(email)
        raise NotAuthenticated("Identifiants invalides.")
    if not user.check_password(password):
        _register_failure(email)
        raise NotAuthenticated("Identifiants invalides.")
    if user.mfa_enabled:
        if not otp:
            raise MfaRequired()
        if not _verify_otp(user, otp):
            _register_failure(email)
            raise MfaRequired("Code MFA invalide.")
    cache.delete(_failure_key(email))
    audit.record(user, "auth.login", user)
    return issue_tokens(user)


def refresh(refresh_token: str, *, csrf_check=None) -> dict:
    """Rotation : l'ancien jeton de renouvellement est invalidé. `csrf_check(token)` est appelé quand le
    jeton vient d'un cookie."""
    try:
        token = RefreshToken(refresh_token)
        if csrf_check is not None:
            csrf_check(token)
        user = User.objects.filter(pk=token["user_id"], status=User.Status.ACTIVE).first()
        if user is None:
            raise NotAuthenticated()
        token.blacklist()
    except TokenError:
        raise NotAuthenticated("Session expirée.")
    return issue_tokens(user)


def logout(refresh_token: str) -> None:
    try:
        RefreshToken(refresh_token).blacklist()
    except TokenError:
        pass


# --- MFA -----------------------------------------------------------------------------------------------------


@transaction.atomic
def mfa_enroll(user) -> dict:
    if user.mfa_enabled:
        raise ValidationFailed("La MFA est déjà active.")
    TOTPDevice.objects.filter(user=user, confirmed=False).delete()
    device = TOTPDevice.objects.create(user=user, name="default", confirmed=False)
    return {"otpauth_url": device.config_url}


@transaction.atomic
def mfa_verify(user, code: str) -> dict:
    device = TOTPDevice.objects.select_for_update().filter(user=user, confirmed=False).first()
    if device is None or not device.verify_token(code.replace(" ", "")):
        raise ValidationFailed(fields={"code": ["Code invalide."]})
    device.confirmed = True
    device.save(update_fields=["confirmed"])
    StaticDevice.objects.filter(user=user).delete()
    static = StaticDevice.objects.create(user=user, name="backup", confirmed=True)
    codes = [StaticToken.random_token() for _ in range(BACKUP_CODE_COUNT)]
    StaticToken.objects.bulk_create([StaticToken(device=static, token=c) for c in codes])
    user.mfa_enabled = True
    user.save(update_fields=["mfa_enabled", "updated_at"])
    audit.record(user, "auth.mfa_enabled", user)
    return {"backup_codes": codes}


# --- Mot de passe --------------------------------------------------------------------------------------------


@transaction.atomic
def request_password_reset(email: str) -> None:
    """Réponse identique que l'e-mail existe ou non : rien n'est renvoyé."""
    from apps.notifications import services as notifications

    user = User.objects.filter(email__iexact=email.strip(), status=User.Status.ACTIVE).first()
    if user is None:
        return
    raw, hashed = new_token()
    PasswordResetToken.objects.create(
        user=user,
        token_hash=hashed,
        expires_at=timezone.now() + timedelta(minutes=settings.NYSAS["PASSWORD_RESET_VALIDITY_MINUTES"]),
    )
    notifications.queue_email(
        to=user.email,
        template="password_reset",
        context={"url": f"{settings.WEB_ORIGIN}/auth/reset?token={raw}"},
    )
    audit.record(None, "auth.password_reset_requested", user)


@transaction.atomic
def confirm_password_reset(token: str, password: str) -> None:
    row = (
        PasswordResetToken.objects.select_for_update()
        .filter(token_hash=hash_token(token), used_at__isnull=True, expires_at__gt=timezone.now())
        .select_related("user")
        .first()
    )
    if row is None:
        raise ValidationFailed(fields={"token": ["Lien invalide ou expiré."]})
    check_password_strength(password, row.user)
    row.user.set_password(password)
    row.user.save(update_fields=["password", "updated_at"])
    row.used_at = timezone.now()
    row.save(update_fields=["used_at"])
    audit.record(row.user, "auth.password_changed", row.user)


# --- Profil --------------------------------------------------------------------------------------------------


@transaction.atomic
def update_profile(user, data: dict):
    changes = {}
    for field in ("full_name", "locale", "timezone"):
        if field in data and getattr(user, field) != data[field]:
            changes[field] = True  # l'audit ne recopie pas les données personnelles
            setattr(user, field, data[field])
    if changes:
        user.save(update_fields=[*changes, "updated_at"])
        audit.record(user, "user.update", user, changes=changes)
    return user


@transaction.atomic
def create_user(email, full_name, password):
    check_password_strength(password)
    return User.objects.create_user(email=email, full_name=full_name, password=password)
