"""Sondes de l'hébergeur : servies quel que soit l'en-tête Host, sans redirection HTTPS ni authentification."""

import pytest
from django.test import Client


def test_healthz_answers_without_database_or_known_host(settings):
    settings.ALLOWED_HOSTS = ["api.example.org"]
    settings.SECURE_SSL_REDIRECT = True
    response = Client().get("/healthz", HTTP_HOST="10.0.0.7:10000")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.django_db
def test_readyz_checks_database_and_cache(settings):
    settings.ALLOWED_HOSTS = ["api.example.org"]
    response = Client().get("/readyz", HTTP_HOST="10.0.0.7:10000")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": True, "cache": True}}


@pytest.mark.django_db
def test_readyz_is_503_when_a_dependency_is_down(monkeypatch):
    monkeypatch.setattr("common.middleware._cache_ok", lambda: False)
    response = Client().get("/readyz")
    assert response.status_code == 503
    assert response.json()["checks"] == {"database": True, "cache": False}


def test_other_paths_still_validate_the_host(settings):
    settings.ALLOWED_HOSTS = ["api.example.org"]
    assert Client().get("/api/v1/me", HTTP_HOST="evil.example").status_code == 400
