from celery import shared_task

from . import services


@shared_task(name="privacy.build_export")
def build_export(request_id, link_days=None, template="export_ready"):
    return services.build_export(request_id, link_days, template)


@shared_task(name="privacy.erase_account")
def erase_account(user_id):
    return services.erase_account(user_id)


@shared_task(name="privacy.apply_retention")
def apply_retention():
    return services.apply_retention()
