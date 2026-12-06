"""رویدادهای ویزیت که پیامک می‌فرستند. پیامک بعد از commit تراکنش ارسال می‌شود."""
from django.conf import settings
from django.db import transaction

from notifications_app.sms import send_sms


def _garage_name():
    return getattr(settings, 'GARAGE_NAME', 'تعمیرگاه')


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


def notify_visit_checked_in(visit):
    phone, name = _customer(visit)
    message = (
        f'{name}، خودروی شما با پلاک {_plate(visit)} در {_garage_name()} پذیرش شد. '
        f'از اعتماد شما سپاسگزاریم.'
    )
    transaction.on_commit(lambda: send_sms('visit_check_in', phone, message, visit=visit))


def notify_visit_status_changed(visit, old_status, new_status):
    if new_status != 'ready':
        return
    phone, name = _customer(visit)
    message = f'{name}، خودروی شما با پلاک {_plate(visit)} آماده‌ی تحویل است. {_garage_name()}'
    transaction.on_commit(lambda: send_sms('visit_ready', phone, message, visit=visit))


def service_reminder_message(visit):
    _, name = _customer(visit)
    parts = [f'{name}، زمان سرویس دوره‌ای خودروی {_plate(visit)} فرا رسیده است.']
    if visit.next_mileage:
        parts.append(f'کیلومتر پیشنهادی: {visit.next_mileage:,}.')
    parts.append(f'منتظر شما هستیم — {_garage_name()}')
    return ' '.join(parts)
