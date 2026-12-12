"""ارسال پیامک با ثبت در NotificationLog. هیچ خطایی به بیرون نشت نمی‌کند."""
import logging

from django.conf import settings

from notifications_app.models import NotificationLog
from notifications_app.providers.sms_providers import KavenegarSMSProvider, TestSMSProvider

logger = logging.getLogger(__name__)

PROVIDERS = {
    'test': TestSMSProvider,
    'kavenegar': KavenegarSMSProvider,
}


def get_sms_provider():
    cls = PROVIDERS.get(getattr(settings, 'SMS_PROVIDER', 'test'), TestSMSProvider)
    return cls(api_key=getattr(settings, 'SMS_API_KEY', ''), sender=getattr(settings, 'SMS_SENDER', None))


def deliver(log, user=None, message=None):
    """
    ارسال یک پیامک «منتظر تأیید» (کاربر «ارسال» زد). متن را می‌توان پیش از ارسال ویرایش کرد.
    خروجی همان log با وضعیت sent/failed.
    """
    from django.utils import timezone
    if message is not None and message.strip():
        log.message = message.strip()
    log.decided_by = user if (user and user.is_authenticated) else None
    log.decided_at = timezone.now()
    if not log.recipient:
        log.status, log.error = 'failed', 'شماره‌ی گیرنده ندارد'
    else:
        try:
            get_sms_provider().send_sms(log.recipient, log.message)
            log.status, log.error = 'sent', None
        except Exception as exc:
            logger.exception('SMS send failed')
            log.status, log.error = 'failed', str(exc)[:500]
    log.save(update_fields=['message', 'status', 'error', 'decided_by', 'decided_at'])
    return log


def send_sms(kind, phone, message, visit=None):
    if not getattr(settings, 'SMS_ENABLED', True):
        return NotificationLog.objects.create(
            kind=kind, recipient=phone or '', message=message, status='skipped',
            error='SMS_ENABLED خاموش است', visit=visit,
        )
    if not phone:
        return NotificationLog.objects.create(
            kind=kind, message=message, status='skipped', error='شماره‌ی گیرنده ندارد', visit=visit,
        )
    try:
        get_sms_provider().send_sms(phone, message)
        return NotificationLog.objects.create(kind=kind, recipient=phone, message=message, visit=visit)
    except Exception as exc:  # ارسال پیامک نباید جریان اصلی برنامه را خراب کند
        logger.exception('SMS send failed')
        return NotificationLog.objects.create(
            kind=kind, recipient=phone, message=message, status='failed', error=str(exc)[:500], visit=visit,
        )
