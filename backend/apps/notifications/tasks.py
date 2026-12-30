from celery import shared_task

from . import services


@shared_task(name="notifications.dispatch_outbox")
def dispatch_outbox():
    return services.dispatch_outbox()
