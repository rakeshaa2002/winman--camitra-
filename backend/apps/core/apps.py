from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "apps.core"
    label = "core"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from django.db.models.signals import post_delete, post_save

        from .reading import forget
        post_save.connect(forget, dispatch_uid="law saved")
        post_delete.connect(forget, dispatch_uid="law deleted")
