"""
ارسال پیامک یادآوری سرویس دوره‌ای.

ویزیت‌های تحویل‌شده‌ای که «تاریخ سرویس بعدی» آن‌ها تا N روز آینده است (یا گذشته
و هنوز یادآوری نشده)، و آخرین ویزیتِ آن خودرو هستند، یک‌بار پیامک می‌گیرند.
روزانه با cron اجرا کنید:  python manage.py send_service_reminders
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone

from garage_app.models import Visit
from notifications_app.events import service_reminder_message
from notifications_app.models import NotificationLog
from notifications_app.sms import send_sms


class Command(BaseCommand):
    help = 'ارسال پیامک یادآوری سرویس بعدی به مشتریان'

    def add_arguments(self, parser):
        parser.add_argument('--days', type=int, default=None, help='چند روز قبل از موعد')
        parser.add_argument('--dry-run', action='store_true', help='فقط نمایش، بدون ارسال')

    def handle(self, *args, **opts):
        days = opts['days'] if opts['days'] is not None else settings.SERVICE_REMINDER_DAYS_BEFORE
        today = timezone.localdate()
        already = NotificationLog.objects.filter(kind='service_reminder', status='sent').values('visit_id')

        candidates = (
            Visit.objects.filter(
                status='delivered',
                next_service_date__isnull=False,
                next_service_date__lte=today + timedelta(days=days),
                next_service_date__gte=today - timedelta(days=30),
            )
            .exclude(id__in=already)
            .select_related('car__owner__profile')
        )
        latest_per_car = dict(
            Visit.objects.exclude(status='cancelled').values('car_id').annotate(m=Max('created_at'))
            .values_list('car_id', 'm')
        )

        sent = 0
        for visit in candidates:
            if not visit.car or latest_per_car.get(visit.car_id) != visit.created_at:
                continue  # خودرو بعد از این ویزیت دوباره آمده است
            owner = visit.car.owner
            if owner is not None and getattr(getattr(owner, 'profile', None), 'sms_opt_out', False):
                continue  # مشتری پیامک یادآوری/تبلیغاتی نمی‌خواهد
            phone = owner.phone if owner else None
            message = service_reminder_message(visit)
            if opts['dry_run']:
                self.stdout.write(f'[dry-run] {phone}: {message}')
                continue
            log = send_sms('service_reminder', phone, message, visit=visit)
            sent += 1 if log.status == 'sent' else 0
        self.stdout.write(self.style.SUCCESS(f'{sent} یادآوری ارسال شد.'))
