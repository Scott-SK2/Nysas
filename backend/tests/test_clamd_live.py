"""Adaptateur ClamAV contre un vrai clamd. Ignoré sans CLAMD_TEST_HOST (ex. `docker compose up clamav`,
puis CLAMD_TEST_HOST=127.0.0.1 pytest tests/test_clamd_live.py). Joué dans la CI."""

import os

import pytest
from django.conf import settings

from apps.files.scanner import EICAR, ClamdScanner

HOST = os.environ.get("CLAMD_TEST_HOST", "")
pytestmark = pytest.mark.skipif(not HOST, reason="CLAMD_TEST_HOST non défini : pas de clamd réel")
MEBIBYTE = 1024 * 1024


@pytest.fixture
def scanner(settings):
    settings.CLAMD_HOST = HOST
    settings.CLAMD_PORT = int(os.environ.get("CLAMD_TEST_PORT", "3310"))
    return ClamdScanner()


def test_clean_content_is_clean(scanner):
    assert scanner.is_clean([b"%PDF-1.7 un document ordinaire"]) is True
    assert scanner.is_clean([]) is True


def test_eicar_is_rejected_even_split_across_chunks(scanner):
    assert scanner.is_clean([EICAR]) is False
    assert scanner.is_clean([EICAR[:30], EICAR[30:]]) is False


def test_largest_accepted_file_gets_a_verdict(scanner):
    """Un fichier à la taille maximale doit recevoir un verdict : sinon il resterait en attente pour toujours."""
    block = os.urandom(MEBIBYTE)
    blocks = settings.NYSAS["FILE_MAX_BYTES"] // MEBIBYTE
    assert scanner.is_clean(block for _ in range(blocks)) is True
