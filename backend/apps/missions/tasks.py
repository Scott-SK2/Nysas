from celery import shared_task

from . import services


@shared_task(name="missions.process_response_deadlines")
def process_response_deadlines():
    return services.process_response_deadlines()


@shared_task(name="missions.flag_due_missions")
def flag_due_missions():
    return services.flag_due_missions()
