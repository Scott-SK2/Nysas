from django.apps import AppConfig


class AgendaConfig(AppConfig):
    name = "apps.agenda"
    label = "agenda"

    def ready(self):
        from . import receivers  # noqa: F401
