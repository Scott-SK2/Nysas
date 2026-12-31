#!/usr/bin/env python3
"""Appel de bout en bout contre un environnement déployé (cahier 13, lot S0).

    python scripts/smoke.py https://<api>                      # sondes et contrat, sans compte
    SMOKE_EMAIL=... SMOKE_PASSWORD=... python scripts/smoke.py https://<api>   # et un parcours connecté

Le parcours connecté crée un événement personnel fictif puis l'annule. À ne lancer que sur le staging, avec un compte
de démonstration sans MFA. Aucune dépendance hors bibliothèque standard.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime, timedelta


class Api:
    def __init__(self, base: str, headers: dict[str, str]):
        self.base = base.rstrip("/")
        self.headers = headers

    def call(self, method: str, path: str, body=None, token: str = "", expect: int = 200):
        headers = {"Accept": "application/json", **self.headers}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if method == "POST":
            headers["Idempotency-Key"] = str(uuid.uuid4())
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        if status != expect:
            raise SystemExit(f"ÉCHEC  {method} {path} : HTTP {status}, attendu {expect}\n{raw[:400].decode(errors='replace')}")
        print(f"ok     {method} {path} ({status})")
        return json.loads(raw) if raw and raw[:1] in (b"{", b"[") else raw


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base_url")
    parser.add_argument("--header", action="append", default=[], help="En-tête supplémentaire, « Nom: valeur ».")
    args = parser.parse_args()
    api = Api(args.base_url, dict(item.split(": ", 1) for item in args.header))

    api.call("GET", "/healthz")
    ready = api.call("GET", "/readyz")
    assert ready["checks"] == {"database": True, "cache": True}, ready
    schema = api.call("GET", "/api/v1/schema?format=json")
    print(f"       contrat OpenAPI : {len(schema['paths'])} chemins")
    api.call("GET", "/api/v1/me", expect=401)

    email, password = os.environ.get("SMOKE_EMAIL"), os.environ.get("SMOKE_PASSWORD")
    if not (email and password):
        print("Sondes et contrat : tout répond. (Sans SMOKE_EMAIL et SMOKE_PASSWORD, pas de parcours connecté.)")
        return

    tokens = api.call("POST", "/api/v1/auth/token", {"email": email, "password": password})
    token = tokens["access"]
    api.call("GET", "/api/v1/me", token=token)
    start = (datetime.now(UTC) + timedelta(days=30)).replace(minute=0, second=0, microsecond=0)
    created = api.call(
        "POST",
        "/api/v1/events",
        {
            "title": "Essai de fumée (à ignorer)",
            "start_at": start.isoformat(),
            "end_at": (start + timedelta(hours=1)).isoformat(),
        },
        token=token,
        expect=201,
    )
    event = created["event"]
    listed = api.call("GET", f"/api/v1/events?from={start:%Y-%m-%dT%H:%M:%SZ}&to={start + timedelta(hours=2):%Y-%m-%dT%H:%M:%SZ}", token=token)
    assert any(item["id"] == event["id"] for item in listed["results"]), "l'événement créé n'est pas relu"
    api.call("POST", f"/api/v1/events/{event['id']}/cancel", {"version": event["version"]}, token=token)
    api.call("POST", "/api/v1/auth/logout", {"refresh": tokens["refresh"]}, token=token, expect=204)
    print("Parcours connecté : connexion, création, relecture et annulation d'un événement, déconnexion.")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.URLError as error:
        sys.exit(f"ÉCHEC  serveur injoignable : {error.reason}")
