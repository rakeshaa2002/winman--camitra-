from django.apps import AppConfig


class SalaryConfig(AppConfig):
    name = "apps.salary"
    label = "salary"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import relief89, schedules  # noqa: F401  (registers the salary schedules)
