"""Type d'un fichier vérifié sur son contenu (cahier 11.1), sans faire confiance au nom ni au type déclaré.

Seules les familles listées sont acceptées : PDF, images, documents bureautiques, audio et vidéo courants.
Tout le reste est refusé, exécutables et SVG compris (un SVG peut contenir du script).
"""

# extension -> (famille, types MIME acceptés à la déclaration)
EXTENSIONS = {
    "pdf": ("pdf", {"application/pdf"}),
    "png": ("png", {"image/png"}),
    "jpg": ("jpeg", {"image/jpeg"}),
    "jpeg": ("jpeg", {"image/jpeg"}),
    "gif": ("gif", {"image/gif"}),
    "webp": ("webp", {"image/webp"}),
    "heic": ("isobmff", {"image/heic", "image/heif"}),
    "docx": ("zip", {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"}),
    "xlsx": ("zip", {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}),
    "pptx": ("zip", {"application/vnd.openxmlformats-officedocument.presentationml.presentation"}),
    "odt": ("zip", {"application/vnd.oasis.opendocument.text"}),
    "ods": ("zip", {"application/vnd.oasis.opendocument.spreadsheet"}),
    "odp": ("zip", {"application/vnd.oasis.opendocument.presentation"}),
    "doc": ("ole", {"application/msword"}),
    "xls": ("ole", {"application/vnd.ms-excel"}),
    "ppt": ("ole", {"application/vnd.ms-powerpoint"}),
    "txt": ("text", {"text/plain"}),
    "csv": ("text", {"text/csv", "text/plain"}),
    "mp3": ("mp3", {"audio/mpeg"}),
    "wav": ("wav", {"audio/wav", "audio/x-wav", "audio/wave"}),
    "ogg": ("ogg", {"audio/ogg", "video/ogg"}),
    "m4a": ("isobmff", {"audio/mp4", "audio/x-m4a", "audio/m4a"}),
    "mp4": ("isobmff", {"video/mp4"}),
    "mov": ("isobmff", {"video/quicktime"}),
    "webm": ("matroska", {"video/webm", "audio/webm"}),
    "mkv": ("matroska", {"video/x-matroska"}),
}


def extension(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def declared_family(name: str, mime: str) -> str | None:
    """Famille attendue d'après le nom et le type déclarés, ou None si la combinaison n'est pas admise."""
    entry = EXTENSIONS.get(extension(name))
    if entry is None or mime.split(";")[0].strip().lower() not in entry[1]:
        return None
    return entry[0]


def detect(head: bytes) -> str | None:
    """Famille reconnue dans les premiers octets du contenu."""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"
    if head[4:8] == b"ftyp":
        return "isobmff"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "matroska"
    if head.startswith(b"OggS"):
        return "ogg"
    if head.startswith(b"ID3") or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return "mp3"
    if head and b"\x00" not in head:
        try:
            head.decode("utf-8")
        except UnicodeDecodeError as exc:
            # Un caractère coupé en fin d'extrait n'est pas une erreur.
            if exc.start < len(head) - 4:
                return None
        return "text"
    return None
