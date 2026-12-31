"""Dictée (8.7, US-16) : audio court, texte rendu à l'utilisateur, audio conservé nulle part."""

import logging
import struct

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.assistant import stt
from apps.assistant.models import AssistantUsage, Conversation, Message
from apps.audit.models import AuditLog

from .conftest import api

pytestmark = pytest.mark.django_db
URL = "/api/v1/assistant/transcriptions"
WEBM = b"\x1a\x45\xdf\xa3" + b"MARQUEUR-AUDIO-SECRET" + b"\x01" * 400


def m4a(seconds):
    mvhd = b"mvhd" + bytes(4) + bytes(8) + struct.pack(">II", 1000, int(seconds * 1000))
    return b"\x00\x00\x00\x20ftypM4A " + bytes(20) + mvhd + bytes(80)


class Recorder(stt.Transcriber):
    calls: list = []
    result = ("bonjour, crée une réunion demain à dix heures ", 4.2)

    def transcribe(self, audio, mime, language, timeout):
        type(self).calls.append((len(audio), mime, language, timeout))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def recorder(settings):
    settings.STT_PROVIDER = "tests.test_dictation.Recorder"
    Recorder.calls, Recorder.result = [], ("bonjour, crée une réunion demain à dix heures ", 4.2)
    return Recorder


def post(world, content=WEBM, mime="audio/webm", user=None, name="dictee.webm"):
    body = {"organization_id": str(world.org.pk), "audio": SimpleUploadedFile(name, content, content_type=mime)}
    return api(user or world.owner).post(URL, body, format="multipart")


def test_dictation_returns_editable_text_and_keeps_no_audio(world, recorder, settings, tmp_path, caplog):
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path)
    settings.STT_PRICE_PER_MINUTE = 0.6
    with caplog.at_level(logging.DEBUG):
        reply = post(world)
    assert reply.status_code == 200
    assert reply.json() == {"text": "bonjour, crée une réunion demain à dix heures", "duration_seconds": 4.2}
    assert recorder.calls == [(len(WEBM), "audio/webm", "fr", 30)]
    # Rien n'est envoyé à l'assistant : l'utilisateur corrige d'abord le texte (US-16).
    assert Conversation.objects.count() == 0 and Message.objects.count() == 0
    # L'audio n'existe plus : ni fichier temporaire, ni journal, ni base.
    assert list(tmp_path.iterdir()) == [] and "MARQUEUR" not in caplog.text
    entry = AuditLog.objects.get(action="assistant.transcription")
    assert entry.changes == {"seconds": 4} and entry.via == "assistant"
    usage = AssistantUsage.objects.get(user=world.owner)
    assert usage.audio_seconds == 4 and float(usage.estimated_cost) == pytest.approx(0.04)


def test_m4a_is_accepted_and_long_recordings_are_refused_before_any_call(world, recorder):
    assert post(world, m4a(12), "audio/m4a", name="d.m4a").status_code == 200
    assert stt.m4a_duration(m4a(12)) == 12 and stt.m4a_duration(WEBM) is None
    too_long = post(world, m4a(61), "audio/mp4", name="d.m4a")
    assert too_long.status_code == 400 and "60 secondes" in str(too_long.json())
    assert post(world, WEBM + bytes(2 * 1024 * 1024), "audio/webm").status_code == 400  # trop gros
    assert len(recorder.calls) == 1  # le fournisseur n'a rien reçu des deux envois refusés
    # Durée inconnue à l'avance (webm) : la durée mesurée par le fournisseur fait foi, le texte est écarté.
    recorder.result = ("texte trop long", 75.0)
    late = post(world)
    assert late.status_code == 400 and "texte trop long" not in str(late.json())


def test_only_m4a_and_webm_checked_on_content(world, recorder):
    assert post(world, b"ID3\x03" + bytes(100), "audio/mpeg", name="d.mp3").status_code == 400
    assert post(world, b"MZ\x90\x00" + bytes(100), "audio/webm").status_code == 400  # contenu différent du type annoncé
    assert post(world, WEBM, "audio/mp4").status_code == 400
    assert recorder.calls == []


def test_failure_keeps_nothing_and_points_to_the_keyboard(world, recorder, settings, tmp_path, caplog):
    settings.FILE_UPLOAD_TEMP_DIR = str(tmp_path)
    recorder.result = stt.TranscriptionError("panne")
    with caplog.at_level(logging.DEBUG):
        reply = post(world)
    assert (reply.status_code, reply.json()["error"]["code"]) == (503, "ASSISTANT_UNAVAILABLE")
    assert "clavier" in reply.json()["error"]["message"]
    assert list(tmp_path.iterdir()) == [] and "MARQUEUR" not in caplog.text
    settings.STT_PROVIDER = ""  # aucun fournisseur configuré : même réponse
    assert post(world).status_code == 503


def test_dictation_follows_assistant_access_and_rate_limit(world, recorder):
    assert post(world, user=world.member_m.user).status_code == 403
    assert post(world, user=world.stranger).status_code == 404
    assert api(world.owner).post(URL, {"organization_id": str(world.org.pk)}, format="multipart").status_code == 400
    statuses = [post(world).status_code for _ in range(21)]
    assert statuses.count(200) == 20 and statuses[-1] == 429


def test_demo_transcriber_is_refused_in_production(settings):
    settings.STT_PROVIDER = "demo"
    assert "conférence" in stt.get_transcriber().transcribe(WEBM, "audio/webm", "fr", 30)[0]
    settings.APP_ENV = "production"
    assert isinstance(stt.get_transcriber(), stt.UnconfiguredTranscriber)
