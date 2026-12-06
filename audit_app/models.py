from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    ACTIONS = [('create', 'ایجاد'), ('update', 'ویرایش'), ('delete', 'حذف')]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    action = models.CharField(max_length=10, choices=ACTIONS)
    model = models.CharField(max_length=100)          # app_label.ModelName
    model_label = models.CharField(max_length=100)    # نام فارسی
    object_id = models.CharField(max_length=64)
    object_repr = models.CharField(max_length=255)
    changes = models.JSONField(default=dict, blank=True)  # {field: [old, new]}
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['model', 'object_id'])]
