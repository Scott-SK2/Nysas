"""Fournisseur de démonstration : aucune IA, quelques règles écrites à la main.

Il sert à essayer l'interface de l'assistant et à faire tourner les tests de bout en bout sans clé d'API. Il ne
comprend que des phrases proches du scénario de référence (une date, des heures, un lieu, un prénom) et une
question sur les missions. Il est refusé en production : voir `llm.get_provider`.
"""

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from .llm import LLMProvider, call, say

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre"]  # fmt: skip
DATE = re.compile(rf"(\d{{1,2}})(?:er)?\s+({'|'.join(MONTHS)})\s+(\d{{4}})", re.I)
HOUR = r"(\d{1,2})\s?h\s?(\d{2})?"
START = re.compile(rf"(?:à|de)\s+{HOUR}", re.I)
END = re.compile(rf"(?:jusqu'à|jusqu’à|à|-)\s+{HOUR}", re.I)
PLACE = re.compile(r"\bà\s+([A-ZÉÈ][\wéèêëàâîïôöûüç-]+)")
PERSON = re.compile(
    r"\b(?:que|par|avec|demande à)\s+([A-ZÉÈ][\wéèêëàâîïôöûüç-]+)\b(?=.*\b(?:film|capt|équipe|vien))", re.S
)
HELP = (
    "Je suis un assistant de démonstration, sans modèle d'IA branché. Essayez : « J'ai une conférence le "
    "20 mai 2027 à 14h à Bruxelles. J'aimerais que Scott et son équipe viennent filmer. Prévois aussi un rappel "
    "la veille. »"
)


def _data(content):
    """Contenu d'un bloc <donnees>…</donnees>."""
    match = re.search(r"<donnees>(.*)</donnees>", content, re.S)
    return json.loads(match.group(1).replace("<\\/", "</")) if match else {}


class DemoProvider(LLMProvider):
    def complete(self, *, system, messages, tools, timeout):
        zone = ZoneInfo(re.search(r"\), fuseau ([\w/+-]+)\.", system).group(1))
        # La demande en cours : les messages de l'utilisateur depuis la dernière réponse finale de l'assistant.
        texts, tool_results = [], {}
        for message in messages:
            if message["role"] == "user":
                texts.append(message["text"])
            elif message["role"] == "tool" and not message.get("is_error"):
                tool_results[message["name"]] = message["content"]
                if message["name"] not in ("find_people", "get_missions", "ask_user"):
                    texts, tool_results = [], {}  # une proposition a été faite : la suite est une nouvelle demande
        text = " ".join(texts)
        last = messages[-1]

        if re.search(r"\bmissions?\b", text, re.I) and re.search(r"quelles?|où en|liste|état", text, re.I):
            if last["role"] == "tool" and last["name"] == "get_missions":
                rows = _data(last["content"]).get("missions", [])
                if not rows:
                    return say("Aucune mission visible pour le moment.")
                return say("Missions : " + " ; ".join(f"« {m['title']} » ({m['state']})" for m in rows[:5]) + ".")
            return call(("get_missions", {}))

        date = DATE.search(text)
        if not date:
            return say(HELP)
        after_date = text[date.end() :]
        start = START.search(after_date)
        if not start:
            return call(("ask_user", {"question": "À quelle heure commence-t-il ?", "missing": ["event.start_at"]}))
        end = END.search(after_date[start.end() :])
        if not end:
            return call(("ask_user", {"question": "Jusqu'à quelle heure dure-t-il ?", "missing": ["event.end_at"]}))

        def moment(match):
            return datetime(
                int(date.group(3)), MONTHS.index(date.group(2).lower()) + 1, int(date.group(1)),
                int(match.group(1)), int(match.group(2) or 0), tzinfo=zone,
            ).isoformat()  # fmt: skip

        place = PLACE.search(after_date)
        title = "Conférence" if re.search(r"conf[ée]rence", text, re.I) else "Rendez-vous"
        event = {"title": title, "start_at": moment(start), "end_at": moment(end), "timezone": str(zone)}
        if place:
            event["location"] = place.group(1)
        calls = [("create_event", event)]

        person = PERSON.search(text)
        if person:
            if "find_people" not in tool_results:
                return call(("find_people", {"query": person.group(1)}))
            found = _data(tool_results["find_people"])
            teams, members = found.get("teams", []), found.get("members", [])
            if len(teams) > 1 or (not teams and len(members) != 1):
                names = ", ".join(x["name"] for x in (teams or members)) or "personne"
                return call(("ask_user", {"question": f"Qui exactement ? J'ai trouvé : {names}.",
                                          "missing": ["mission.target"]}))  # fmt: skip
            target = {"team_id": teams[0]["team_id"]} if teams else {"membership_id": members[0]["membership_id"]}
            calls.append(("create_mission", {
                "title": f"Captation : {title.lower()}", "brief": text[:500], "event_ref": "act1", "target": target,
            }))  # fmt: skip
        if re.search(r"rappel", text, re.I):
            calls.append(("schedule_reminder", {"event_ref": "act1", "day_before_time": "18:00"}))
        return call(*calls)
