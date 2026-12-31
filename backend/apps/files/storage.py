"""Stockage des fichiers derrière une interface (cahier 3.3). Bucket privé, accès par URL signée de courte durée.

- LocalStorage : dossier local, pour le développement et les tests. Les URL signées pointent vers l'API.
- R2Storage : Cloudflare R2 (API compatible S3). Le navigateur envoie et reçoit directement depuis R2.
"""

from pathlib import Path

from django.conf import settings
from django.core import signing
from django.utils.module_loading import import_string

SIGN_SALT = "nysas.files.local"


class Storage:
    def upload_url(self, key: str, mime: str, size: int) -> dict:
        """{"url", "method", "headers"} : où et comment le client envoie le contenu."""
        raise NotImplementedError

    def download_url(self, key: str, name: str, ttl: int) -> str:
        raise NotImplementedError

    def size(self, key: str) -> int | None:
        """Taille réelle de l'objet, ou None s'il n'existe pas."""
        raise NotImplementedError

    def chunks(self, key: str):
        """Contenu de l'objet, par blocs."""
        raise NotImplementedError

    def put(self, key: str, data: bytes, mime: str) -> None:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError


class LocalStorage(Storage):
    def __init__(self):
        self.root = Path(settings.FILES_LOCAL_DIR)

    def path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("clé hors du dossier de stockage")
        return path

    def _signed(self, payload: dict) -> str:
        return "/api/v1/files/local/" + signing.dumps(payload, salt=SIGN_SALT, compress=True)

    def upload_url(self, key, mime, size):
        return {
            "url": self._signed({"k": key, "op": "put", "s": size}),
            "method": "PUT",
            "headers": {"Content-Type": mime},
        }

    def download_url(self, key, name, ttl):
        return self._signed({"k": key, "op": "get", "n": name, "ttl": ttl})

    def size(self, key):
        path = self.path(key)
        return path.stat().st_size if path.is_file() else None

    def chunks(self, key):
        with self.path(key).open("rb") as handle:
            while block := handle.read(1 << 16):
                yield block

    def put(self, key, data, mime):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)


class R2Storage(Storage):
    def __init__(self):
        import boto3
        from botocore.config import Config

        self.bucket = settings.R2_BUCKET
        self.client = boto3.client(
            "s3",
            endpoint_url=f"https://{settings.R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
            aws_access_key_id=settings.R2_ACCESS_KEY_ID,
            aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
            region_name="auto",
            config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}),
        )

    def upload_url(self, key, mime, size):
        # Type et taille font partie de la signature : un envoi d'une autre taille est refusé par R2.
        url = self.client.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": mime, "ContentLength": size},
            ExpiresIn=settings.NYSAS["FILE_UPLOAD_URL_SECONDS"],
        )
        return {"url": url, "method": "PUT", "headers": {"Content-Type": mime}}

    def download_url(self, key, name, ttl):
        safe = name.replace('"', "").replace("\\", "")
        return self.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket, "Key": key,
                "ResponseContentDisposition": f'attachment; filename="{safe}"',
                "ResponseContentType": "application/octet-stream",
            },
            ExpiresIn=ttl,
        )  # fmt: skip

    def size(self, key):
        from botocore.exceptions import ClientError

        try:
            return self.client.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except ClientError as exc:
            if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    def chunks(self, key):
        yield from self.client.get_object(Bucket=self.bucket, Key=key)["Body"].iter_chunks(1 << 16)

    def put(self, key, data, mime):
        self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime)

    def delete(self, key):
        self.client.delete_object(Bucket=self.bucket, Key=key)


ALIASES = {"local": "apps.files.storage.LocalStorage", "r2": "apps.files.storage.R2Storage"}


def get_storage() -> Storage:
    name = settings.FILE_STORAGE
    if name == "local" and settings.APP_ENV == "production":
        raise RuntimeError("Le stockage local n'est pas admis en production : configurer FILE_STORAGE=r2.")
    return import_string(ALIASES.get(name, name))()
