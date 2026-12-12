from django.db import models


class NotificationLog(models.Model):
    """سابقه‌ی پیامک‌های ارسالی (برای جلوگیری از ارسال تکراری و پیگیری)."""
    KIND_CHOICES = [
        ('visit_check_in', 'پذیرش خودرو'),
        ('visit_repairing', 'شروع تعمیر'),
        ('visit_ready', 'آماده تحویل'),
        ('visit_delivered', 'تحویل خودرو'),
        ('service_reminder', 'یادآوری سرویس'),
        ('cheque_due', 'سررسید چک'),
        ('campaign', 'پیامک گروهی'),
        ('manual', 'پیامک دستی'),
    ]
    STATUS_CHOICES = [
        ('sent', 'ارسال شد'), ('failed', 'ناموفق'), ('skipped', 'رد شد'),
        # حالت «با تأیید»: پیامک آماده است و منتظر می‌ماند تا کاربر «ارسال» یا «نفرست» بزند
        ('pending', 'منتظر تأیید'), ('cancelled', 'ارسال نشد'),
    ]

    kind = models.CharField(max_length=30, choices=KIND_CHOICES)
    recipient = models.CharField(max_length=20, blank=True)
    message = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='sent')
    error = models.TextField(blank=True, null=True)
    visit = models.ForeignKey(
        'garage_app.Visit', on_delete=models.SET_NULL, null=True, blank=True, related_name='notifications'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # چه کسی پیامک منتظر تأیید را فرستاد / کنار گذاشت، و کی
    decided_by = models.ForeignKey('auth_app.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']


class SmsSettings(models.Model):
    """
    تنظیمات پیامک پنل (یک ردیف). برای هر مرحله: حالت (auto خودکار / manual با تأیید / off خاموش) و متن.
    events = {"visit_ready": {"mode": "manual", "template": "…"}, …}؛ کلید نبود = پیش‌فرض (notifications_app.config).
    روشن/خاموش کل سامانه با SMS_ENABLED در تنظیمات سرور است، نه اینجا.
    """
    events = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
