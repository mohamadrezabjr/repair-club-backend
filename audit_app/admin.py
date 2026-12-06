from django.contrib import admin

from audit_app.models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'action', 'model_label', 'object_repr')
    list_filter = ('action', 'model')
    readonly_fields = [f.name for f in AuditLog._meta.fields]
