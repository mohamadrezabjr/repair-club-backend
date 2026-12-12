"""
رویدادهای ویزیت که پیامک دارند. برای هر مرحله، حالتِ تنظیم‌شده در پنل:
  auto   → بعد از commit تراکنش ارسال می‌شود
  manual → پیامک «منتظر تأیید» ساخته می‌شود تا کاربر «ارسال» یا «نفرست» بزند
  off    → هیچ
اگر SMS_ENABLED در تنظیمات سرور خاموش باشد، هیچ پیامکی ساخته یا ارسال نمی‌شود.
"""
from django.db import transaction
from django.utils import timezone

from notifications_app.config import STATUS_EVENT, event_config, render, sms_enabled
from notifications_app.sms import send_sms


def _customer(visit):
    car = visit.car
    owner = car.owner if car else None
    name = None
    if owner is not None and hasattr(owner, 'profile'):
        name = ' '.join(filter(None, [owner.profile.first_name, owner.profile.last_name])) or None
    return owner.phone if owner else None, name or 'مشتری گرامی'


def _plate(visit):
    car = visit.car
    if not car:
        return '---'
    return f'{car.plate_first:02d} {car.plate_letter} {car.plate_second:03d} - {car.plate_region:02d}'


def visit_message(kind, visit, template=None):
    _, name = _customer(visit)
    mileage = f' کیلومتر پیشنهادی: {visit.next_mileage:,}.' if kind == 'service_reminder' and visit.next_mileage else ''
    return render(template or event_config(kind)['template'], name=name, plate=_plate(visit), mileage=mileage)


def queue_pending(kind, phone, message, visit):
    """پیامک منتظر تأیید؛ اگر همین مرحله برای همین ویزیت منتظر است، متنش به‌روز می‌شود."""
    from notifications_app.models import NotificationLog
    existing = NotificationLog.objects.filter(kind=kind, visit=visit, status='pending').first()
    if existing:
        existing.message, existing.recipient = message, phone or ''
        existing.save(update_fields=['message', 'recipient'])
        return existing
    return NotificationLog.objects.create(kind=kind, recipient=phone or '', message=message, status='pending', visit=visit)


def dispatch(kind, visit):
    """پیامک یک مرحله‌ی ویزیت طبق حالت تنظیم‌شده. خروجی: حالت اعمال‌شده یا None."""
    # فروش مستقیم (بدون خودرو) پیامک مرحله‌ای ندارد
    if not sms_enabled() or getattr(visit, 'kind', 'service') != 'service':
        return None
    cfg = event_config(kind)
    if cfg['mode'] == 'off':
        return None
    phone, _ = _customer(visit)
    message = visit_message(kind, visit, cfg['template'])
    if cfg['mode'] == 'auto':
        transaction.on_commit(lambda: send_sms(kind, phone, message, visit=visit))
    else:
        transaction.on_commit(lambda: queue_pending(kind, phone, message, visit))
    return cfg['mode']


def cancel_stale_pending(visit, keep_kind=None):
    """پیامک‌های منتظرِ مرحله‌های قبلی این ویزیت دیگر معنی ندارند (مثلاً «آماده‌ی تحویل» بعد از تحویل)."""
    from notifications_app.models import NotificationLog
    qs = NotificationLog.objects.filter(visit=visit, status='pending', kind__startswith='visit_')
    if keep_kind:
        qs = qs.exclude(kind=keep_kind)
    qs.update(status='cancelled', error='مرحله‌ی ویزیت عوض شد', decided_at=timezone.now())


def notify_visit_checked_in(visit):
    dispatch('visit_check_in', visit)


def notify_visit_status_changed(visit, old_status, new_status):
    kind = STATUS_EVENT.get(new_status)
    cancel_stale_pending(visit, keep_kind=kind)
    if kind:
        dispatch(kind, visit)


def service_reminder_message(visit):
    return visit_message('service_reminder', visit)
