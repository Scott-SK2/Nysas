"""Lot S4 : préférences, plage silencieuse, appareils, push et e-mail par l'outbox (chapitre 9)."""

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.notifications import services
from apps.notifications.models import DeviceToken, NotificationDelivery, OutboxEvent
from apps.notifications.push import ExpoPush, text_for

from .conftest import api, at
from .fakes import FakePush
from .helpers import make_mission

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def push(settings):
    settings.PUSH_PROVIDER = "tests.fakes.FakePush"
    FakePush.reset()
    return FakePush


def device(user, token="ExponentPushToken[scott]"):
    reply = api(user).post("/api/v1/devices", {"platform": "ios", "token": token})
    assert reply.status_code == 201 and "token" not in reply.json()  # le jeton n'est jamais renvoyé
    return reply.json()["id"]


def test_new_assignment_is_pushed_without_any_business_detail(world, push):
    device(world.scott)
    mission = make_mission(world, title="Captation chez Client Secret", location="Bruxelles")
    assert push.sent == []  # rien ne part dans la transaction de l'action
    services.dispatch_outbox()
    assert len(push.sent) == 1
    message = push.sent[0]
    assert (message["to"], message["title"], message["body"]) == (
        "ExponentPushToken[scott]", "NYSAS", "Nouvelle demande de mission.",
    )  # fmt: skip
    # Ni titre de mission, ni nom de client, ni lieu (9.2) : seulement de quoi ouvrir la notification.
    assert set(message["data"]) == {"notification_id", "kind"}
    assert "Secret" not in str(message) and "Bruxelles" not in str(message) and str(mission.pk) not in str(message)
    delivery = NotificationDelivery.objects.get()
    assert (delivery.channel, delivery.status, delivery.provider_ref) == ("push", "sent", "receipt-1")
    services.dispatch_outbox()
    assert len(push.sent) == 1  # rejouable sans double envoi


def test_preferences_choose_channels_per_category(world, push):
    client = api(world.scott)
    defaults = client.get("/api/v1/me/preferences").json()
    assert defaults["quiet_start"] is None
    assert defaults["categories"][0] == {"category": "assignments", "channels": ["push"]}
    assert [c["category"] for c in defaults["categories"]] == [
        "assignments",
        "missions",
        "events",
        "reminders",
        "system",
    ]
    saved = client.put(
        "/api/v1/me/preferences",
        {"categories": [{"category": "assignments", "channels": ["email"]}, {"category": "missions", "channels": []}]},
    ).json()
    assert saved["categories"][0]["channels"] == ["email"] and saved["categories"][1]["channels"] == []
    assert client.put("/api/v1/me/preferences", {"categories": [{"category": "x", "channels": []}]}).status_code == 400
    assert (
        client.put("/api/v1/me/preferences", {"categories": [{"category": "events", "channels": ["sms"]}]}).status_code
        == 400
    )

    device(world.scott)
    make_mission(world, title="Titre confidentiel")
    services.dispatch_outbox()
    assert push.sent == []  # push désactivé pour les demandes : e-mail à la place
    assert len(mail.outbox) == 1 and mail.outbox[0].to == [world.scott.email]
    assert "Nouvelle demande de mission." in mail.outbox[0].body and "confidentiel" not in mail.outbox[0].body
    # La notification interne existe toujours, quels que soient les canaux.
    assert api(world.scott).get("/api/v1/notifications").json()["results"][0]["kind"] == "assignment.created"


def test_quiet_hours_defer_the_push_to_the_end_of_the_range(world, push, monkeypatch):
    client = api(world.scott)
    assert client.put("/api/v1/me/preferences", {"quiet_start": "22:00", "quiet_end": "07:00"}).status_code == 200
    assert client.put("/api/v1/me/preferences", {"quiet_start": "22:00"}).status_code == 400
    assert client.put("/api/v1/me/preferences", {"quiet_start": "22:00", "quiet_end": "22:00"}).status_code == 400
    # Scott est à Bruxelles (UTC+1 en janvier) : 23h30 locales, plage 22h-7h.
    night = at(2027, 1, 12, 22, 30)
    assert services.quiet_until(world.scott, night) == at(2027, 1, 13, 6, 0)
    assert services.quiet_until(world.scott, at(2027, 1, 13, 2, 0)) == at(2027, 1, 13, 6, 0)  # après minuit
    assert services.quiet_until(world.scott, at(2027, 1, 13, 6, 0)) is None  # la fin est exclue
    assert services.quiet_until(world.scott, at(2027, 1, 12, 12, 0)) is None

    device(world.scott)
    make_mission(world)
    monkeypatch.setattr(services, "quiet_until", lambda user, now=None: timezone.now() + timedelta(hours=7))
    services.dispatch_outbox()
    assert push.sent == []
    event = OutboxEvent.objects.get(type="notification", state="pending")
    assert event.attempts == 0 and event.next_attempt_at > timezone.now() + timedelta(hours=6)  # différé, pas échoué
    monkeypatch.setattr(services, "quiet_until", lambda user, now=None: None)  # la plage est terminée
    OutboxEvent.objects.filter(pk=event.pk).update(next_attempt_at=timezone.now())
    services.dispatch_outbox()
    assert len(push.sent) == 1


def test_a_reminder_set_by_the_user_ignores_quiet_hours(world, push, monkeypatch):
    device(world.owner, "ExponentPushToken[owner]")
    monkeypatch.setattr(services, "quiet_until", lambda user, now=None: timezone.now() + timedelta(hours=7))
    services.notify(world.owner, "reminder.due", dedup_key="reminder:test")
    services.dispatch_outbox()
    assert [m["body"] for m in push.sent] == ["Rappel."]


def test_invalid_tokens_are_disabled_at_send_and_from_receipts(world, push):
    first, second = device(world.scott, "ExponentPushToken[ancien]"), device(world.scott, "ExponentPushToken[neuf]")
    push.invalid = {"ExponentPushToken[ancien]"}
    make_mission(world)
    services.dispatch_outbox()
    assert [m["to"] for m in push.sent] == ["ExponentPushToken[neuf]"]
    assert DeviceToken.objects.get(pk=first).active is False and DeviceToken.objects.get(pk=second).active is True
    # Reçu : le fournisseur dit plus tard que le second jeton n'est plus valide non plus.
    assert services.check_push_receipts() == 0  # trop tôt : le reçu n'est pas encore demandé
    NotificationDelivery.objects.update(updated_at=timezone.now() - timedelta(minutes=5))
    push.receipt_errors = {"receipt-1": "DeviceNotRegistered"}
    assert services.check_push_receipts() == 1
    assert NotificationDelivery.objects.get(device_id=second).status == "failed"
    assert DeviceToken.objects.filter(active=True).count() == 0
    assert services.check_push_receipts() == 0  # rejouable


def test_successful_receipt_marks_the_delivery_delivered(world, push):
    device(world.scott)
    make_mission(world)
    services.dispatch_outbox()
    NotificationDelivery.objects.update(updated_at=timezone.now() - timedelta(minutes=5))
    assert services.check_push_receipts() == 1 and NotificationDelivery.objects.get().status == "delivered"


def test_push_provider_down_is_retried_with_backoff_then_fails(world, push):
    device(world.scott)
    make_mission(world)
    push.down = True
    for attempt in range(1, 6):
        OutboxEvent.objects.filter(type="notification").update(next_attempt_at=timezone.now())
        services.dispatch_outbox()
        event = OutboxEvent.objects.get(type="notification")
        assert event.attempts == attempt
    assert event.state == "failed" and event.last_error == "PushError"  # cinq tentatives, puis échec
    # Résilience : la panne du push ne gêne ni l'action ni la notification interne.
    assert api(world.scott).get("/api/v1/notifications").json()["results"]


def test_no_provider_means_no_push_and_no_error(world, settings):
    settings.PUSH_PROVIDER = ""
    device(world.scott)
    make_mission(world)
    services.dispatch_outbox()
    assert OutboxEvent.objects.get(type="notification").state == "done" and not NotificationDelivery.objects.exists()


def test_devices_belong_to_one_account(world):
    token = "ExponentPushToken[partage]"
    first = device(world.scott, token)
    assert api(world.owner).delete(f"/api/v1/devices/{first}").status_code == 404  # pas le sien
    second = device(world.owner, token)  # même appareil, autre compte : le jeton change de propriétaire
    assert first == second and DeviceToken.objects.get().user_id == world.owner.pk
    assert api(world.scott).delete(f"/api/v1/devices/{first}").status_code == 404
    assert api(world.owner).delete(f"/api/v1/devices/{first}").status_code == 204
    assert api(world.owner).post("/api/v1/devices", {"platform": "windows", "token": "x"}).status_code == 400


def test_push_texts_are_generic_and_expo_adapter_parses_replies(monkeypatch):
    assert text_for("mission.to_validate") == "Une mission attend votre validation."
    assert text_for("inconnu.type") == "Vous avez une nouvelle notification."
    calls = []

    def fake_post(self, path, body):
        calls.append((path, body))
        if path == "send":
            return [{"status": "ok", "id": "r1"}, {"status": "error", "details": {"error": "DeviceNotRegistered"}}]
        return {"r1": {"status": "ok"}, "r2": {"status": "error", "details": {"error": "MessageRateExceeded"}}}

    monkeypatch.setattr(ExpoPush, "_post", fake_post)
    sent = ExpoPush().send(
        [{"to": "a", "title": "NYSAS", "body": "x", "data": {}}, {"to": "b", "title": "", "body": "", "data": {}}]
    )
    assert sent == [{"ok": True, "id": "r1"}, {"ok": False, "error": "DeviceNotRegistered"}]
    assert ExpoPush().receipts(["r1", "r2"]) == {
        "r1": {"ok": True, "error": ""}, "r2": {"ok": False, "error": "MessageRateExceeded"},
    }  # fmt: skip
