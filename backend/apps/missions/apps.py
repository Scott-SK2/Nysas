from django.apps import AppConfig


class MissionsConfig(AppConfig):
    name = "apps.missions"
    label = "missions"

    def ready(self):
        from . import receivers  # noqa: F401
