from celery import shared_task

from . import services


@shared_task(name="agenda.send_due_reminders")
def send_due_reminders():
    return services.send_due_reminders()
