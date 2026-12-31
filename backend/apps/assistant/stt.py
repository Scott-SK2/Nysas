"""Transcription derrière une interface (cahier 3.1, 8.7). Le fournisseur reste à choisir ; français requis.

L'audio n'existe qu'en mémoire, le temps de l'appel : il n'est écrit ni sur disque, ni en base, ni dans les
journaux, y compris en cas d'échec.
"""

import struct

from django.conf import settings
from django.utils.module_loading import import_string


class TranscriptionError(Exception):
    pass


class Transcriber:
    def transcribe(self, audio: bytes, mime: str, language: str, timeout: float) -> tuple[str, float]:
        """Renvoie (texte, durée en secondes)."""
        raise NotImplementedError


class UnconfiguredTranscriber(Transcriber):
    def transcribe(self, audio, mime, language, timeout):
        raise TranscriptionError("aucun fournisseur de transcription configuré")


class DemoTranscriber(Transcriber):
    """Démonstration : ne transcrit rien et renvoie toujours la phrase du scénario de référence."""

    TEXT = (
        "J'ai une conférence le 20 mai 2027 à 14h à Bruxelles. J'aimerais que Scott et son équipe viennent filmer. "
        "Prévois aussi un rappel la veille."
    )

    def transcribe(self, audio, mime, language, timeout):
        return self.TEXT, m4a_duration(audio) or 8.0


def m4a_duration(audio: bytes) -> float | None:
    """Durée lue dans l'en-tête « mvhd » d'un fichier MP4/M4A, ou None si elle n'y figure pas."""
    index = audio.find(b"mvhd")
    if index < 0 or len(audio) < index + 32:
        return None
    version = audio[index + 4]
    try:
        if version == 1:
            timescale, duration = struct.unpack(">IQ", audio[index + 24 : index + 36])
        else:
            timescale, duration = struct.unpack(">II", audio[index + 16 : index + 24])
    except struct.error:
        return None
    return duration / timescale if timescale else None


ALIASES = {"": "apps.assistant.stt.UnconfiguredTranscriber", "demo": "apps.assistant.stt.DemoTranscriber"}


def get_transcriber() -> Transcriber:
    path = ALIASES.get(settings.STT_PROVIDER, settings.STT_PROVIDER)
    if path == ALIASES["demo"] and settings.APP_ENV == "production":
        return UnconfiguredTranscriber()
    return import_string(path)()
