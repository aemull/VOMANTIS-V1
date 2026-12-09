from django.apps import AppConfig

class MaintenanceConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'maintenance'
    verbose_name = 'VOMANTIS Maintenance'

    def ready(self):
        from . import login_history  # Register Django authentication signal receivers.
