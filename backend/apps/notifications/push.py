"""Push derrière une interface (cahier 3.3). Un push ne contient ni titre de mission, ni nom de client, ni lieu
(9.2) : seulement une phrase générique par type. Le détail s'affiche après ouverture et authentification."""

import json
import urllib.request

from django.conf import settings
from django.utils.module_loading import import_string

TITLE = "NYSAS"
DEFAULT_TEXT = "Vous avez une nouvelle notification."
TEXTS = {
    "assignment.created": "Nouvelle demande de mission.",
    "assignment.nudge": "Une demande attend votre réponse.",
    "assignment.declined": "Une demande a été refusée.",
    "assignment.expired": "Une demande est restée sans réponse.",
    "assignment.removed": "Vous n'êtes plus sollicité pour une mission.",
    "mission.answer": "Vous avez reçu une réponse.",
    "mission.respond": "Une demande a reçu une réponse.",
    "mission.important_change": "Une mission a changé : confirmation demandée.",
    "mission.changed": "Une mission a changé.",
    "mission.blocked": "Une mission est bloquée.",
    "mission.unblocked": "Une mission est débloquée.",
    "mission.to_validate": "Une mission attend votre validation.",
    "mission.corrections": "Des corrections sont demandées.",
    "mission.done": "Une mission est terminée.",
    "mission.cancelled": "Une mission est annulée.",
    "mission.due_soon": "Une échéance approche.",
    "mission.overdue": "Une mission est en retard.",
    "mission.comment": "Nouveau commentaire.",
    "event.invitation": "Invitation à un événement.",
    "event.changed": "Un événement a changé.",
    "event.cancelled": "Un événement est annulé.",
    "reminder.due": "Rappel.",
    "file.rejected": "Un fichier a été refusé.",
}


def text_for(kind: str) -> str:
    return TEXTS.get(kind, DEFAULT_TEXT)


class PushError(Exception):
    """Le fournisseur ne répond pas : l'envoi sera retenté par l'outbox."""


class PushProvider:
    def send(self, messages: list[dict]) -> list[dict]:
        """Un résultat par message : {"ok": True, "id": reçu} ou {"ok": False, "error": code}."""
        raise NotImplementedError

    def receipts(self, ids: list[str]) -> dict:
        """{reçu: {"ok": bool, "error": code}} pour les reçus disponibles."""
        raise NotImplementedError


class UnconfiguredPush(PushProvider):
    """Aucun fournisseur : le canal push est simplement absent, la notification interne suffit."""

    enabled = False


class ExpoPush(PushProvider):
    enabled = True
    URL = "https://exp.host/--/api/v2/push/"

    def _post(self, path, body):
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if settings.EXPO_ACCESS_TOKEN:
            headers["Authorization"] = f"Bearer {settings.EXPO_ACCESS_TOKEN}"
        request = urllib.request.Request(self.URL + path, json.dumps(body).encode(), headers)  # noqa: S310 - URL fixe
        try:
            with urllib.request.urlopen(request, timeout=10) as response:  # noqa: S310
                return json.loads(response.read())["data"]
        except (OSError, ValueError, KeyError) as exc:
            raise PushError(type(exc).__name__) from exc

    def send(self, messages):
        data = self._post("send", [{**m, "sound": "default"} for m in messages])
        return [
            {"ok": True, "id": item.get("id", "")}
            if item.get("status") == "ok"
            else {"ok": False, "error": (item.get("details") or {}).get("error", "error")}
            for item in data
        ]

    def receipts(self, ids):
        data = self._post("getReceipts", {"ids": ids})
        return {
            key: {"ok": item.get("status") == "ok", "error": (item.get("details") or {}).get("error", "")}
            for key, item in data.items()
        }


ALIASES = {"": "apps.notifications.push.UnconfiguredPush", "expo": "apps.notifications.push.ExpoPush"}


def get_push() -> PushProvider:
    return import_string(ALIASES.get(settings.PUSH_PROVIDER, settings.PUSH_PROVIDER))()
