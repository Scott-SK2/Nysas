import re

import pytest
from django.core import mail
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import PasswordResetToken, User
from apps.audit.models import AuditLog
from apps.notifications import services as notifications
from apps.notifications.models import OutboxEvent

from .conftest import api, make_user

pytestmark = pytest.mark.django_db
PASSWORD = "Tr3s-long-mot-de-passe!"


def user_with_password(**extra):
    user = make_user("Compte", **extra)
    user.set_password(PASSWORD)
    user.save()
    return user


def current_code(user):
    device = TOTPDevice.objects.get(user=user)
    return f"{totp(device.bin_key, step=device.step, t0=device.t0, digits=device.digits):06d}"


def test_password_is_hashed_with_argon2():
    assert user_with_password().password.startswith("argon2")


def test_login_refresh_rotation_and_logout():
    user = user_with_password(mfa_enabled=False)
    client = api()
    tokens = client.post("/api/v1/auth/token", {"email": user.email.upper(), "password": PASSWORD}).json()
    assert client.get("/api/v1/me", HTTP_AUTHORIZATION=f"Bearer {tokens['access']}").json()["email"] == user.email
    rotated = client.post("/api/v1/auth/refresh", {"refresh": tokens["refresh"]})
    assert rotated.status_code == 200
    # L'ancien jeton de renouvellement est à usage unique.
    assert client.post("/api/v1/auth/refresh", {"refresh": tokens["refresh"]}).status_code == 401
    assert client.post("/api/v1/auth/logout", {"refresh": rotated.json()["refresh"]}).status_code == 204
    assert client.post("/api/v1/auth/refresh", {"refresh": rotated.json()["refresh"]}).status_code == 401
    assert AuditLog.objects.filter(action="auth.login", actor=user).count() == 1


def test_wrong_credentials_and_unknown_account_look_the_same():
    user = user_with_password(mfa_enabled=False)
    wrong = api().post("/api/v1/auth/token", {"email": user.email, "password": "faux"})
    unknown = api().post("/api/v1/auth/token", {"email": "personne@example.test", "password": "faux"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_five_failures_lock_the_account_for_15_minutes():
    user = user_with_password(mfa_enabled=False)
    client = api()
    for _ in range(5):
        assert client.post("/api/v1/auth/token", {"email": user.email, "password": "faux"}).status_code == 401
    locked = client.post("/api/v1/auth/token", {"email": user.email, "password": PASSWORD})
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "RATE_LIMITED"
    assert locked["Retry-After"] == "900"


def test_mfa_enrollment_then_login_requires_code_and_backup_code_is_single_use():
    user = user_with_password(mfa_enabled=False)
    client = api(user)
    assert client.post("/api/v1/auth/mfa/enroll").json()["otpauth_url"].startswith("otpauth://totp/")
    assert client.post("/api/v1/auth/mfa/verify", {"code": "000000"}).status_code == 400
    device = TOTPDevice.objects.get(user=user)
    device.last_t = -1
    device.save()
    codes = client.post("/api/v1/auth/mfa/verify", {"code": current_code(user)}).json()["backup_codes"]
    assert len(codes) == 10 and User.objects.get(pk=user.pk).mfa_enabled

    anonymous = api()
    creds = {"email": user.email, "password": PASSWORD}
    missing = anonymous.post("/api/v1/auth/token", creds)
    assert (missing.status_code, missing.json()["error"]["code"]) == (401, "MFA_REQUIRED")
    assert anonymous.post("/api/v1/auth/token", {**creds, "otp": "123456"}).status_code == 401
    assert anonymous.post("/api/v1/auth/token", {**creds, "otp": codes[0]}).status_code == 200
    assert anonymous.post("/api/v1/auth/token", {**creds, "otp": codes[0]}).status_code == 401  # usage unique


def test_privileged_roles_must_enable_mfa(world):
    world.owner.mfa_enabled = False
    world.owner.save()
    client = api(world.owner)
    blocked = client.get("/api/v1/organizations")
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (401, "MFA_REQUIRED")
    assert client.get("/api/v1/me").json()["mfa_required"] is True  # le profil et l'enrôlement restent joignables
    assert client.post("/api/v1/auth/mfa/enroll").status_code == 200
    world.member_m.user.mfa_enabled = False
    world.member_m.user.save()
    assert api(world.member_m.user).get("/api/v1/organizations").status_code == 200


def test_password_reset_answers_the_same_and_token_is_single_use():
    user = user_with_password(mfa_enabled=False)
    client = api()
    known = client.post("/api/v1/auth/password/reset", {"email": user.email})
    unknown = client.post("/api/v1/auth/password/reset", {"email": "personne@example.test"})
    assert known.status_code == unknown.status_code == 202 and known.content == unknown.content
    assert notifications.dispatch_outbox() == 1
    raw = re.search(r"token=([\w-]+)", mail.outbox[0].body).group(1)
    stored = PasswordResetToken.objects.get(user=user)
    assert raw not in stored.token_hash and len(stored.token_hash) == 64  # stocké haché
    assert OutboxEvent.objects.get().payload == {}  # le lien ne reste pas dans l'outbox après l'envoi
    weak = client.post("/api/v1/auth/password/confirm", {"token": raw, "password": "court"})
    assert weak.status_code == 400 and "password" in weak.json()["error"]["fields"]
    new = "Un-autre-mot-de-passe-9"
    assert client.post("/api/v1/auth/password/confirm", {"token": raw, "password": new}).status_code == 204
    assert client.post("/api/v1/auth/password/confirm", {"token": raw, "password": new}).status_code == 400
    assert client.post("/api/v1/auth/token", {"email": user.email, "password": new}).status_code == 200


def test_outbox_retries_with_backoff_then_fails(monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    def boom(payload):
        raise ConnectionError("fournisseur en panne")

    monkeypatch.setitem(notifications.HANDLERS, "email", boom)
    event = notifications.queue_email(to="a@example.test", template="password_reset", context={"url": "x"})
    delays = []
    for _ in range(5):
        assert notifications.dispatch_outbox() == 0
        event.refresh_from_db()
        delays.append(round((event.next_attempt_at - timezone.now()) / timedelta(minutes=1)))
        assert notifications.dispatch_outbox() == 0  # pas avant l'échéance
        OutboxEvent.objects.filter(pk=event.pk).update(next_attempt_at=timezone.now())
    event.refresh_from_db()
    assert delays == [1, 5, 15, 60, 240]
    assert (event.state, event.attempts, event.last_error) == ("failed", 5, "ConnectionError")


# --- Session web : cookies httpOnly et CSRF (7.1) ------------------------------------------------------------


def web_login(user):
    client = api()
    response = client.post("/api/v1/auth/token", {"email": user.email, "password": PASSWORD, "use_cookies": True})
    assert response.status_code == 204 and response.content == b""
    return client, response


def test_web_session_uses_httponly_cookies_and_never_exposes_tokens(world):
    user = world.member_m.user
    user.set_password(PASSWORD)
    user.mfa_enabled = False
    user.save()
    client, response = web_login(user)
    cookies = response.cookies
    assert cookies["nysas_access"]["httponly"] and cookies["nysas_refresh"]["httponly"]
    assert not cookies["nysas_csrf"]["httponly"]
    assert {c["samesite"] for c in cookies.values()} == {"Lax"}
    assert cookies["nysas_refresh"]["path"] == "/api/v1/auth"
    me = client.get("/api/v1/me").json()
    assert me["email"] == user.email
    assert me["memberships"] == [
        {
            "membership_id": str(world.member_m.pk), "organization_id": str(world.org.pk),
            "organization_name": "Client SA", "role": "member", "capabilities": [], "can_use_assistant": False,
        }
    ]  # fmt: skip


def test_cookie_writes_require_the_csrf_header(world):
    user = world.member_m.user
    user.set_password(PASSWORD)
    user.mfa_enabled = False
    user.save()
    client, response = web_login(user)
    csrf = response.cookies["nysas_csrf"].value
    assert client.patch("/api/v1/me", {"full_name": "Pirate"}).status_code == 403  # requête forgée par un tiers
    assert client.patch("/api/v1/me", {"full_name": "Pirate"}, HTTP_X_CSRF_TOKEN="faux").status_code == 403
    ok = client.patch("/api/v1/me", {"full_name": "Nouveau Nom"}, HTTP_X_CSRF_TOKEN=csrf)
    assert ok.status_code == 200 and ok.json()["full_name"] == "Nouveau Nom"
    # Un jeton en en-tête (mobile) n'a pas besoin de CSRF : il n'est pas envoyé automatiquement par le navigateur.
    tokens = api().post("/api/v1/auth/token", {"email": user.email, "password": PASSWORD}).json()
    assert set(tokens) == {"access", "refresh"}
    mobile = api().patch("/api/v1/me", {"full_name": "Mobile"}, HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
    assert mobile.status_code == 200


def test_cookie_refresh_rotates_and_logout_clears(world):
    user = world.member_m.user
    user.set_password(PASSWORD)
    user.mfa_enabled = False
    user.save()
    client, response = web_login(user)
    csrf = response.cookies["nysas_csrf"].value
    old_refresh = response.cookies["nysas_refresh"].value
    assert client.post("/api/v1/auth/refresh", {}).status_code == 403  # sans CSRF
    rotated = client.post("/api/v1/auth/refresh", {}, HTTP_X_CSRF_TOKEN=csrf)
    assert rotated.status_code == 204 and rotated.cookies["nysas_refresh"].value != old_refresh
    assert rotated.cookies["nysas_csrf"].value != csrf
    assert api().post("/api/v1/auth/refresh", {"refresh": old_refresh}).status_code == 401  # usage unique
    out = client.post("/api/v1/auth/logout", {})
    assert out.status_code == 204 and out.cookies["nysas_access"].value == ""
    assert client.get("/api/v1/me").status_code == 401
    expired = client.post("/api/v1/auth/refresh", {}, HTTP_X_CSRF_TOKEN=rotated.cookies["nysas_csrf"].value)
    assert expired.status_code == 401
