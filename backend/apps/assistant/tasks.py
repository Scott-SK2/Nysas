from celery import shared_task

from . import services


@shared_task(name="assistant.expire_actions")
def expire_actions():
    return services.expire_actions()
