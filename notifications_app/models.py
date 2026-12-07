from django.db import models


class NotificationLog(models.Model):
    """سابقه‌ی پیامک‌های ارسالی (برای جلوگیری از ارسال تکراری و پیگیری)."""
    KIND_CHOICES = [
        ('visit_check_in', 'پذیرش خودرو'),
        ('visit_ready', 'آماده تحویل'),
        ('service_reminder', 'یادآوری سرویس'),
        ('cheque_due', 'سررسید چک'),
        ('campaign', 'پیامک گروهی'),
        ('manual', 'پیامک دستی'),
    ]
    STATUS_CHOICES = [('sent', 'ارسال شد'), ('failed', 'ناموفق'), ('skipped', 'رد شد')]

    kind = models.CharField(max_length=30, choices=KIND_CHOICES)
    recipient = models.CharField(max_length=20, blank=True)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='sent')
    error = models.TextField(blank=True, null=True)
    visit = models.ForeignKey(
        'garage_app.Visit', on_delete=models.SET_NULL, null=True, blank=True, related_name='notifications'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
