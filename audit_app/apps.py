from django.apps import AppConfig


class AuditAppConfig(AppConfig):
    name = 'audit_app'
    verbose_name = 'سابقه‌ی تغییرات'

    def ready(self):
        from audit_app import signals  # noqa: F401
        signals.register()
