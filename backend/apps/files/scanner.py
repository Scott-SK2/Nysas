"""Antivirus derrière une interface. Un fichier n'est téléchargeable qu'après un verdict « sain » (cahier 11.1)."""

import socket
import struct

from django.conf import settings
from django.utils.module_loading import import_string

EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


class ScanUnavailable(Exception):
    """L'antivirus ne répond pas : le fichier reste en attente et l'analyse sera retentée."""


class Scanner:
    def is_clean(self, chunks) -> bool:
        raise NotImplementedError


class UnconfiguredScanner(Scanner):
    def is_clean(self, chunks):
        raise ScanUnavailable("aucun antivirus configuré")


class SignatureScanner(Scanner):
    """Développement et tests uniquement : ne reconnaît que le fichier de test EICAR. Ce n'est pas un antivirus."""

    def is_clean(self, chunks):
        tail = b""
        for chunk in chunks:
            if EICAR in tail + chunk:
                return False
            tail = chunk[-len(EICAR) :]
        return True


class ClamdScanner(Scanner):
    """ClamAV par le protocole INSTREAM de clamd (TCP)."""

    def is_clean(self, chunks):
        try:
            with socket.create_connection((settings.CLAMD_HOST, settings.CLAMD_PORT), timeout=10) as sock:
                sock.settimeout(60)
                sock.sendall(b"zINSTREAM\0")
                for chunk in chunks:
                    sock.sendall(struct.pack("!I", len(chunk)) + chunk)
                sock.sendall(struct.pack("!I", 0))
                reply = b""
                while not reply.endswith(b"\0") and (block := sock.recv(4096)):
                    reply += block
        except OSError as exc:
            raise ScanUnavailable(type(exc).__name__) from exc
        text = reply.rstrip(b"\0").decode("utf-8", "replace").strip()
        if text.endswith("OK"):
            return True
        if text.endswith("FOUND"):
            return False
        raise ScanUnavailable("réponse inattendue de clamd")


ALIASES = {
    "": "apps.files.scanner.UnconfiguredScanner",
    "signature": "apps.files.scanner.SignatureScanner",
    "clamd": "apps.files.scanner.ClamdScanner",
}


def get_scanner() -> Scanner:
    name = settings.FILE_SCANNER
    if name == "signature" and settings.APP_ENV == "production":
        return UnconfiguredScanner()
    return import_string(ALIASES.get(name, name))()
