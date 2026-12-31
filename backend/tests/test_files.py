"""Pièces jointes : dépôt signé, type vérifié sur le contenu, antivirus, droits de l'objet joint (5.3, 7.4, 11.1)."""

import pytest

from apps.audit.models import AuditLog
from apps.files import services, sniff
from apps.files.models import File
from apps.files.scanner import EICAR, ClamdScanner, ScanUnavailable, SignatureScanner, get_scanner
from apps.files.storage import LocalStorage, R2Storage, get_storage
from apps.notifications.models import Notification
from apps.organizations import services as orgs

from .conftest import api, idem
from .helpers import make_event, make_mission

pytestmark = pytest.mark.django_db
PDF = b"%PDF-1.7\n" + b"contenu " * 200


@pytest.fixture(autouse=True)
def storage_dir(settings, tmp_path):
    settings.FILES_LOCAL_DIR = str(tmp_path)


def reserve(user, mission, name="brief.pdf", mime="application/pdf", content=PDF, **extra):
    body = {"name": name, "mime": mime, "size": len(content), "mission_id": str(mission.pk), **extra}
    return api(user).post("/api/v1/files", body, **idem())


def upload(user, mission, commit, name="brief.pdf", mime="application/pdf", content=PDF, declared=None):
    """Parcours complet : réservation, envoi au stockage par l'URL signée, confirmation, analyse."""
    reply = reserve(user, mission, name, mime, declared or content)
    assert reply.status_code == 201, reply.json()
    data = reply.json()
    sent = api().generic("PUT", data["upload"]["url"], content, content_type=mime)
    with commit(execute=True):
        done = api(user).post(f"/api/v1/files/{data['file']['id']}/complete")
    return data["file"]["id"], sent, done


def test_upload_scan_and_download(world, django_capture_on_commit_callbacks):
    mission = make_mission(world)
    file_id, sent, done = upload(world.owner, mission, django_capture_on_commit_callbacks)
    assert sent.status_code == 200 and done.status_code == 200
    file = File.objects.get(pk=file_id)
    assert (file.scan_status, len(file.sha256), file.organization_id) == ("clean", 64, world.org.pk)
    assert (
        file.storage_key.startswith(f"org/{world.org.pk}/") and "brief" not in file.storage_key
    )  # clé sans nom lisible
    # Scott, responsable de l'équipe sollicitée, voit et télécharge le fichier de la mission.
    listed = api(world.scott).get(f"/api/v1/missions/{mission.pk}/files").json()["results"]
    assert [(f["name"], f["scan_status"], f["uploader_name"]) for f in listed] == [("brief.pdf", "clean", "Dirigeant")]
    link = api(world.scott).get(f"/api/v1/files/{file_id}/download").json()
    content = api().get(link["url"])
    assert b"".join(content.streaming_content) == PDF
    assert content["Content-Disposition"] == 'attachment; filename="brief.pdf"'
    assert content["Content-Type"] == "application/octet-stream" and content["X-Content-Type-Options"] == "nosniff"
    assert set(AuditLog.objects.filter(object_id=file_id).values_list("action", flat=True)) == {
        "file.upload", "file.download",
    }  # fmt: skip


def test_download_is_blocked_until_the_antivirus_says_clean(world, settings, django_capture_on_commit_callbacks):
    settings.FILE_SCANNER = ""  # antivirus indisponible
    mission = make_mission(world)
    reply = reserve(world.owner, mission).json()
    api().generic("PUT", reply["upload"]["url"], PDF, content_type="application/pdf")
    file_id = reply["file"]["id"]
    assert api(world.owner).post(f"/api/v1/files/{file_id}/complete").status_code == 200
    with pytest.raises(ScanUnavailable):
        services.scan(file_id)
    blocked = api(world.owner).get(f"/api/v1/files/{file_id}/download")
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (409, "FILE_NOT_READY")
    settings.FILE_SCANNER = "signature"
    assert services.rescan_pending() == 1  # reprise automatique, puis rejouable sans effet
    assert File.objects.get(pk=file_id).scan_status == "clean" and services.scan(file_id) == "skipped"
    assert api(world.owner).get(f"/api/v1/files/{file_id}/download").status_code == 200


def test_infected_file_is_rejected_deleted_and_reported(world, django_capture_on_commit_callbacks):
    mission = make_mission(world)
    infected = b"%PDF-1.7\n" + EICAR
    file_id, _, done = upload(world.owner, mission, django_capture_on_commit_callbacks, content=infected)
    assert done.status_code == 200
    file = File.objects.get(pk=file_id)
    assert file.scan_status == "rejected" and get_storage().size(file.storage_key) is None
    refused = api(world.owner).get(f"/api/v1/files/{file_id}/download")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "FILE_REJECTED")
    assert Notification.objects.filter(user=world.owner, kind="file.rejected").count() == 1


def test_type_is_checked_on_content_not_on_the_name(world, django_capture_on_commit_callbacks):
    mission = make_mission(world)
    executable = b"MZ\x90\x00" + b"\x00" * 200
    file_id, _, done = upload(world.owner, mission, django_capture_on_commit_callbacks, content=executable)
    assert done.status_code == 400 and not File.objects.filter(pk=file_id).exists()  # un .exe renommé en .pdf
    # Taille réelle différente de la taille annoncée : le stockage refuse l'envoi.
    reply = reserve(world.owner, mission).json()
    assert api().generic("PUT", reply["upload"]["url"], PDF + b"x", content_type="application/pdf").status_code == 400
    assert api(world.owner).post(f"/api/v1/files/{reply['file']['id']}/complete").status_code == 400  # rien reçu


@pytest.mark.parametrize(
    "name,mime,size",
    [
        ("virus.exe", "application/x-msdownload", 10), ("script.svg", "image/svg+xml", 10),
        ("page.html", "text/html", 10), ("faux.pdf", "image/png", 10), ("sans_extension", "application/pdf", 10),
        ("gros.pdf", "application/pdf", 25 * 1024 * 1024 + 1),
    ],
)  # fmt: skip
def test_unaccepted_types_and_sizes_are_refused_at_reservation(world, name, mime, size):
    body = {"name": name, "mime": mime, "size": size, "mission_id": str(make_mission(world).pk)}
    assert api(world.owner).post("/api/v1/files", body, **idem()).status_code == 400
    assert File.objects.count() == 0


def test_sniffing():
    assert sniff.detect(b"\x89PNG\r\n\x1a\n....") == "png" and sniff.detect(b"\xff\xd8\xff\xe0") == "jpeg"
    assert sniff.detect(b"\x00\x00\x00\x20ftypM4A ") == "isobmff" and sniff.detect(b"\x1a\x45\xdf\xa3") == "matroska"
    assert sniff.detect("Compte rendu, réunion".encode()) == "text" and sniff.detect(b"a,b\n1,2\x00") is None
    assert sniff.detect(b"MZ\x90\x00\x03") is None and sniff.detect(b"") is None
    assert sniff.declared_family("Rapport.DOCX", sniff.EXTENSIONS["docx"][1].copy().pop()) == "zip"
    assert sniff.declared_family("a.pdf", "application/pdf; charset=binary") == "pdf"


def test_files_follow_the_rights_of_their_object(world, django_capture_on_commit_callbacks):
    mission = make_mission(world)
    file_id, _, _ = upload(world.owner, mission, django_capture_on_commit_callbacks)
    # Hors périmètre : autre organisation, autre tenant, prestataire non affecté. Tout est introuvable.
    for intruder in (world.stranger, world.outsider_ext_m.user):
        client = api(intruder)
        assert client.get(f"/api/v1/files/{file_id}/download").status_code == 404
        assert client.get(f"/api/v1/missions/{mission.pk}/files").status_code == 404
        assert client.delete(f"/api/v1/files/{file_id}").status_code == 404
        assert reserve(intruder, mission).status_code == 404
    # US-11 : un membre révoqué perd l'accès aux fichiers à la requête suivante.
    assert api(world.scott).get(f"/api/v1/files/{file_id}/download").status_code == 200
    orgs.revoke_membership(world.owner, world.scott_m.pk)
    assert api(world.scott).get(f"/api/v1/files/{file_id}/download").status_code == 404
    # Seuls l'auteur et un administrateur suppriment ; un membre qui voit la mission ne le peut pas.
    assert api(world.cadreur_m.user).delete(f"/api/v1/files/{file_id}").status_code in (403, 404)
    key = File.objects.get(pk=file_id).storage_key
    assert api(world.admin_m.user).delete(f"/api/v1/files/{file_id}").status_code == 204
    assert get_storage().size(key) is None and not File.objects.exists()


def test_unconfirmed_upload_is_private_and_only_its_author_confirms(world):
    mission = make_mission(world)
    reply = reserve(world.owner, mission).json()
    file_id = reply["file"]["id"]
    api().generic("PUT", reply["upload"]["url"], PDF, content_type="application/pdf")
    assert api(world.scott).get(f"/api/v1/missions/{mission.pk}/files").json()["results"] == []
    assert api(world.scott).post(f"/api/v1/files/{file_id}/complete").status_code == 404
    assert api(world.owner).get(f"/api/v1/files/{file_id}/download").json()["error"]["code"] == "FILE_NOT_READY"


def test_event_attachment_and_archived_organization(world, django_capture_on_commit_callbacks):
    event = make_event(world)
    body = {"name": "plan.png", "mime": "image/png", "size": 12, "event_id": str(event.pk)}
    assert api(world.owner).post("/api/v1/files", body, **idem()).status_code == 201
    assert (
        api(world.owner)
        .post("/api/v1/files", {**body, "mission_id": str(make_mission(world).pk)}, **idem())
        .status_code
        == 400
    )
    assert len(api(world.owner).get(f"/api/v1/events/{event.pk}/files").json()["results"]) == 1
    orgs.update_organization(world.owner, world.org.pk, {"status": "archived"})
    assert api(world.owner).post("/api/v1/files", body, **idem()).status_code == 403  # lecture seule


def test_signed_urls_cannot_be_forged_or_swapped(world):
    reply = reserve(world.owner, make_mission(world)).json()
    url = reply["upload"]["url"]
    assert api().get(url).status_code == 404  # une URL d'envoi ne permet pas de lire
    assert api().generic("PUT", url[:-3] + "abc", PDF, content_type="application/pdf").status_code == 404
    with pytest.raises(ValueError):
        LocalStorage().path("../../etc/passwd")


def test_production_guards_and_adapters(settings):
    settings.APP_ENV = "production"
    with pytest.raises(RuntimeError):
        get_storage()  # pas de stockage local en production
    settings.FILE_SCANNER = "signature"
    with pytest.raises(ScanUnavailable):
        get_scanner().is_clean([b"x"])  # le faux antivirus n'y est jamais utilisé
    assert SignatureScanner().is_clean([b"abc", b"def"]) and not SignatureScanner().is_clean([EICAR[:30], EICAR[30:]])
    settings.CLAMD_HOST, settings.CLAMD_PORT = "127.0.0.1", 1
    with pytest.raises(ScanUnavailable):
        ClamdScanner().is_clean([b"x"])
    # R2 : la signature se calcule hors ligne ; taille et type font partie de l'URL signée.
    settings.R2_ACCOUNT_ID, settings.R2_BUCKET = "compte", "seau"
    settings.R2_ACCESS_KEY_ID, settings.R2_SECRET_ACCESS_KEY = "cle-factice", "secret-factice"
    r2 = R2Storage()
    put = r2.upload_url("org/x/y", "application/pdf", 123)
    assert put["url"].startswith("https://compte.r2.cloudflarestorage.com/seau/org/x/y?")
    assert "content-length" in put["url"] and "content-type" in put["url"]
    get = r2.download_url("org/x/y", 'a"b.pdf', 300)
    assert "X-Amz-Expires=300" in get and "attachment" in get
