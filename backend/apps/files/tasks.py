from celery import shared_task

from . import services
from .scanner import ScanUnavailable


@shared_task(name="files.scan_file", autoretry_for=(ScanUnavailable,), retry_backoff=60, max_retries=5)
def scan_file(file_id):
    return services.scan(file_id)


@shared_task(name="files.rescan_pending")
def rescan_pending():
    return services.rescan_pending()
