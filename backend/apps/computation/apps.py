from django.apps import AppConfig


class ComputationConfig(AppConfig):
    name = "apps.computation"
    label = "computation"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import schedules  # noqa: F401  (registers the schedules)
