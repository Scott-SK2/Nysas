"""Pièces jointes (cahier 5.3, 7.4, 11.1).

Parcours : réserver un dépôt (URL d'envoi signée), envoyer le contenu directement au stockage, confirmer.
La confirmation vérifie la taille et le type sur le contenu réel, puis lance l'antivirus. Le téléchargement
reste bloqué tant que le verdict n'est pas « sain ». Un fichier suit les droits de l'objet auquel il est joint.
"""

import hashlib
import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.agenda import services as agenda
from apps.audit import services as audit
from apps.missions import services as missions
from apps.missions.models import Comment
from apps.notifications import services as notifications
from apps.organizations import access
from common.errors import FileNotReady, FileRejected, Forbidden, NotFound, ValidationFailed

from . import sniff
from .models import Attachment, File
from .scanner import ScanUnavailable, get_scanner
from .storage import get_storage

logger = logging.getLogger(__name__)
Scan = File.Scan


def _target(actor, mission_id=None, event_id=None, comment_id=None):
    """L'objet auquel on joint le fichier, lu avec les droits de l'acteur : introuvable s'il ne le voit pas."""
    if sum(x is not None for x in (mission_id, event_id, comment_id)) != 1:
        raise ValidationFailed(fields={"mission_id": ["Indiquez une mission, un événement ou un commentaire."]})
    if mission_id:
        mission = missions.get_mission(actor, mission_id)
        return {"mission": mission}, mission.organization
    if comment_id:
        comment = Comment.objects.filter(pk=comment_id).select_related("mission").first()
        if comment is None:
            raise NotFound()
        mission = missions.get_mission(actor, comment.mission_id)
        return {"comment": comment}, mission.organization
    event = agenda.get_event(actor, event_id)
    if event.organization_id is None:
        raise ValidationFailed(fields={"event_id": ["Un événement personnel ne reçoit pas de pièce jointe."]})
    return {"event": event}, event.organization


def _check_visible(actor, file):
    """Lève NotFound si l'acteur ne voit plus l'objet du fichier (membre révoqué, prestataire non affecté…)."""
    link = file.attachment
    if link.event_id:
        agenda.get_event(actor, link.event_id)
    else:
        missions.get_mission(actor, link.mission_id or link.comment.mission_id)


def _get(actor, file_id):
    file = File.objects.filter(pk=file_id).select_related("attachment__comment", "uploader", "organization").first()
    if file is None:
        raise NotFound()
    _check_visible(actor, file)
    # Un dépôt non confirmé n'existe que pour son auteur.
    if file.uploaded_at is None and file.uploader_id != actor.pk:
        raise NotFound()
    return file


@transaction.atomic
def reserve(actor, data: dict):
    """Réserve un dépôt et renvoie l'URL d'envoi signée. Aucun contenu ne transite par l'API."""
    target, organization = _target(actor, data.get("mission_id"), data.get("event_id"), data.get("comment_id"))
    access.ensure_writable(organization)
    name = data["name"].strip().replace("/", "_").replace("\\", "_")[:200]
    errors = {}
    if not 0 < data["size"] <= settings.NYSAS["FILE_MAX_BYTES"]:
        errors["size"] = ["25 Mo au plus."]
    if sniff.declared_family(name, data["mime"]) is None:
        errors["name"] = ["Type de fichier non accepté : PDF, images, documents bureautiques, audio et vidéo courants."]
    if errors:
        raise ValidationFailed(fields=errors)
    file = File.objects.create(
        organization=organization, uploader=actor, name=name, mime=data["mime"].split(";")[0].strip().lower(),
        size=data["size"], storage_key=f"org/{organization.pk}/{uuid.uuid4()}",
    )  # fmt: skip
    Attachment.objects.create(file=file, **target)
    return file, get_storage().upload_url(file.storage_key, file.mime, file.size)


def complete(actor, file_id):
    """Confirme le dépôt : taille et type vérifiés sur le contenu, puis analyse antivirus planifiée."""
    file = _get(actor, file_id)
    if file.uploader_id != actor.pk:
        raise Forbidden()
    if file.uploaded_at is not None:
        return file  # déjà confirmé : rejouable
    storage = get_storage()
    real_size = storage.size(file.storage_key)
    if real_size is None:
        raise ValidationFailed("Le contenu n'a pas été reçu. Renvoyez le fichier.")
    head = next(iter(storage.chunks(file.storage_key)), b"")[:4096] if real_size else b""
    if real_size != file.size or sniff.detect(head) != sniff.declared_family(file.name, file.mime):
        storage.delete(file.storage_key)
        file.delete()
        raise ValidationFailed("Le contenu ne correspond pas au type ou à la taille annoncés. Le fichier a été refusé.")
    with transaction.atomic():
        file.uploaded_at = timezone.now()
        file.save(update_fields=["uploaded_at", "updated_at"])
        audit.record(actor, "file.upload", file, changes={"name": file.name, "size": file.size})
        from .tasks import scan_file

        transaction.on_commit(lambda: scan_file.delay(str(file.pk)))
    return file


def scan(file_id) -> str:
    """Analyse antivirus. Rejouable : un fichier déjà jugé n'est pas analysé une seconde fois."""
    file = File.objects.filter(pk=file_id, uploaded_at__isnull=False, scan_status=Scan.PENDING).first()
    if file is None:
        return "skipped"
    storage = get_storage()
    digest = hashlib.sha256()

    def chunks():
        for chunk in storage.chunks(file.storage_key):
            digest.update(chunk)
            yield chunk

    try:
        clean = get_scanner().is_clean(chunks())
    except ScanUnavailable:
        logger.error("antivirus unavailable, file stays pending", extra={"file_id": str(file.pk)})
        raise
    if not clean:
        storage.delete(file.storage_key)
    with transaction.atomic():
        updated = File.objects.filter(pk=file.pk, scan_status=Scan.PENDING).update(
            scan_status=Scan.CLEAN if clean else Scan.REJECTED, sha256=digest.hexdigest() if clean else "",
            updated_at=timezone.now(),
        )  # fmt: skip
        if updated and not clean:
            notifications.notify(file.uploader, "file.rejected", obj=file, dedup_key=f"file:{file.pk}:rejected")
            audit.record(None, "file.rejected", file)
    return "clean" if clean else "rejected"


def rescan_pending() -> int:
    """Relance l'analyse des fichiers restés en attente (antivirus indisponible au moment du dépôt)."""
    from .tasks import scan_file

    ids = list(
        File.objects.filter(uploaded_at__isnull=False, scan_status=Scan.PENDING).values_list("pk", flat=True)[:200]
    )
    for file_id in ids:
        scan_file.delay(str(file_id))
    return len(ids)


def download_url(actor, file_id) -> dict:
    """URL signée de 5 minutes, seulement si le fichier est sain."""
    file = _get(actor, file_id)
    if file.scan_status == Scan.REJECTED:
        raise FileRejected()
    if file.uploaded_at is None or file.scan_status != Scan.CLEAN:
        raise FileNotReady()
    ttl = settings.NYSAS["FILE_DOWNLOAD_URL_SECONDS"]
    audit.record(actor, "file.download", file)
    return {
        "url": get_storage().download_url(file.storage_key, file.name, ttl),
        "expires_at": timezone.now() + timedelta(seconds=ttl),
    }


def list_files(actor, *, mission_id=None, event_id=None):
    """Fichiers confirmés d'une mission (commentaires compris) ou d'un événement, et les dépôts en cours de l'acteur."""
    from django.db.models import Q

    if mission_id:
        missions.get_mission(actor, mission_id)
        scope = Q(attachment__mission_id=mission_id) | Q(attachment__comment__mission_id=mission_id)
    else:
        agenda.get_event(actor, event_id)
        scope = Q(attachment__event_id=event_id)
    return (
        File.objects.filter(scope)
        .filter(Q(uploaded_at__isnull=False) | Q(uploader=actor))
        .select_related("uploader", "attachment")
    )


def delete(actor, file_id):
    """Par son auteur ou un administrateur de l'organisation."""
    file = _get(actor, file_id)
    membership = access.membership_for(actor, file.organization_id)
    if file.uploader_id != actor.pk and membership.role not in access.PRIVILEGED_ROLES:
        raise Forbidden()
    access.ensure_writable(file.organization)
    key = file.storage_key
    with transaction.atomic():
        audit.record(actor, "file.delete", file, changes={"name": file.name})
        file.delete()
    get_storage().delete(key)
