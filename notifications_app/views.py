from config.permissions import GaragePermission
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated

from notifications_app.models import NotificationLog


class NotificationLogSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = NotificationLog
        fields = '__all__'


class NotificationLogListAPIView(ListAPIView):
    serializer_class = NotificationLogSerializer
    permission_classes = [GaragePermission]

    def get_queryset(self):
        qs = NotificationLog.objects.all()
        visit = self.request.query_params.get('visit')
        if visit:
            qs = qs.filter(visit_id=visit)
        return qs[:200]


# ─── پیامک گروهی / دستی به مشتریان ─────────────────────────────────────────
from django.conf import settings as dj_settings  # noqa: E402
from rest_framework.response import Response  # noqa: E402
from rest_framework.views import APIView  # noqa: E402

from config.permissions import AdminOnly  # noqa: E402
from notifications_app.sms import send_sms  # noqa: E402

MAX_CAMPAIGN = 1000


def render_message(template, name):
    return (template.replace('{name}', name or 'مشتری گرامی')
            .replace('{garage}', getattr(dj_settings, 'GARAGE_NAME', 'تعمیرگاه')))


class SmsCampaignAPIView(APIView):
    """
    POST notifications/campaign/
    { "user_ids": [...]  یا  "filters": {segment, debt, tag, inactive_days, q},
      "message": "سلام {name} …", "dry_run": true, "include_opted_out": false }
    مشتریانی که «عدم دریافت پیامک» دارند کنار گذاشته می‌شوند (مگر پیامک تک‌نفره‌ی دستی).
    """
    permission_classes = [AdminOnly]

    def post(self, request):
        from auth_app.models import User
        from garage_app.views.customer import customer_rows, filter_rows

        message = str(request.data.get('message') or '').strip()
        if not message:
            return Response({'message': 'متن پیامک خالی است.'}, status=400)
        if len(message) > 600:
            return Response({'message': 'متن پیامک خیلی بلند است (حداکثر ۶۰۰ نویسه).'}, status=400)
        dry_run = bool(request.data.get('dry_run'))
        ids = request.data.get('user_ids')
        if ids:
            users = list(User.objects.filter(pk__in=ids, is_staff=False).select_related('profile'))
        else:
            rows = filter_rows(customer_rows(), request.data.get('filters') or {})
            users = list(User.objects.filter(pk__in=[r['id'] for r in rows]).select_related('profile'))
        single = len(users) == 1 and bool(ids)
        recipients, skipped = [], 0
        seen = set()
        for u in users:
            prof = getattr(u, 'profile', None)
            if not u.phone or u.phone in seen or (prof and prof.sms_opt_out and not single):
                skipped += 1
                continue
            seen.add(u.phone)
            name = ' '.join(filter(None, [getattr(prof, 'first_name', None), getattr(prof, 'last_name', None)]))
            recipients.append((u.phone, render_message(message, name)))
        if not dry_run and not getattr(dj_settings, 'SMS_ENABLED', False):
            return Response({'detail': 'سامانه‌ی پیامک روی سرور خاموش است؛ پیامکی ارسال نمی‌شود.'}, status=400)
        if len(recipients) > MAX_CAMPAIGN:
            return Response({'detail': f'حداکثر {MAX_CAMPAIGN} گیرنده در هر بار؛ فیلتر را محدودتر کنید.'}, status=400)
        sent = failed = 0
        if not dry_run:
            kind = 'manual' if single else 'campaign'
            for phone, text in recipients:
                log = send_sms(kind, phone, text)
                if log.status == 'sent':
                    sent += 1
                else:
                    failed += 1
        return Response({
            'dry_run': dry_run, 'recipients': len(recipients), 'skipped': skipped,
            'sent': sent, 'failed': failed, 'sample': recipients[0][1] if recipients else None,
            # تعداد تقریبی بخش پیامک فارسی (۷۰ نویسه برای یک پیامک، ۶۷ برای چندبخشی)
            'parts': 1 if len(message) <= 70 else -(-len(message) // 67),
        })


# ─── تنظیمات پیامک و پیامک‌های منتظر تأیید ─────────────────────────────────
from django.db import transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from config.permissions import RolePermission  # noqa: E402
from notifications_app.config import EVENTS, MODE_LABEL, MODES, event_config, sms_enabled  # noqa: E402
from notifications_app.models import SmsSettings  # noqa: E402
from notifications_app.sms import deliver  # noqa: E402


class SmsSettingsPermission(RolePermission):
    """همه‌ی کارکنان پنل می‌بینند (برای دانستن روشن بودن سامانه)؛ فقط مدیر تغییر می‌دهد."""
    read_only_roles = ('reception', 'accountant')


def settings_payload():
    return {
        'sms_enabled': sms_enabled(),
        'provider': getattr(dj_settings, 'SMS_PROVIDER', 'test'),
        'garage_name': getattr(dj_settings, 'GARAGE_NAME', 'تعمیرگاه'),
        'modes': [{'value': m, 'label': MODE_LABEL[m]} for m in MODES],
        'events': [
            {'key': k, 'label': e['label'], 'hint': e['hint'], 'default_mode': e['mode'],
             'default_template': e['template'], **event_config(k)}
            for k, e in EVENTS.items()
        ],
    }


class SmsSettingsAPIView(APIView):
    """
    GET  notifications/settings/   روشن بودن سامانه (از سرور) + حالت و متن هر مرحله
    PATCH notifications/settings/  {"events": {"visit_ready": {"mode": "manual", "template": "…"}}}
          متن خالی = برگشت به متن پیش‌فرض.
    """
    permission_classes = [SmsSettingsPermission]

    def get(self, request):
        return Response(settings_payload())

    @transaction.atomic
    def patch(self, request):
        data = request.data.get('events')
        if not isinstance(data, dict):
            return Response({'events': 'تنظیمات نامعتبر است.'}, status=400)
        obj = SmsSettings.objects.select_for_update().get(pk=SmsSettings.get().pk)
        events = dict(obj.events or {})
        for key, val in data.items():
            if key not in EVENTS or not isinstance(val, dict):
                return Response({'events': f'مرحله‌ی ناشناخته: {key}'}, status=400)
            cur = dict(events.get(key) or {})
            if 'mode' in val:
                if val['mode'] not in MODES:
                    return Response({'events': f'حالت نامعتبر: {val["mode"]}'}, status=400)
                cur['mode'] = val['mode']
            if 'template' in val:
                tpl = str(val['template'] or '').strip()
                if len(tpl) > 500:
                    return Response({'events': 'متن پیامک خیلی بلند است (حداکثر ۵۰۰ نویسه).'}, status=400)
                cur['template'] = tpl  # خالی = پیش‌فرض
            events[key] = cur
        obj.events = events
        obj.save(update_fields=['events', 'updated_at'])
        return Response(settings_payload())


def _pending_row(log):
    v = log.visit
    car = v.car if v else None
    owner = car.owner if car else None
    prof = getattr(owner, 'profile', None) if owner else None
    return {
        'id': log.id, 'kind': log.kind, 'kind_display': log.get_kind_display(),
        'recipient': log.recipient, 'message': log.message, 'created_at': log.created_at,
        'visit_id': v.id if v else None, 'visit_status': v.status if v else None,
        'plate': (f'{car.plate_first:02d} {car.plate_letter} {car.plate_second:03d} - {car.plate_region:02d}' if car else None),
        'customer': ' '.join(filter(None, [getattr(prof, 'first_name', None), getattr(prof, 'last_name', None)])) or None,
    }


class PendingSmsListAPIView(APIView):
    """GET notifications/pending/  پیامک‌های منتظر تأیید (جدیدترین اول)"""
    permission_classes = [GaragePermission]

    def get(self, request):
        qs = (NotificationLog.objects.filter(status='pending')
              .select_related('visit__car__owner__profile').order_by('-created_at')[:200])
        return Response({'sms_enabled': sms_enabled(), 'items': [_pending_row(l) for l in qs]})


class PendingSmsDecisionAPIView(APIView):
    """
    POST notifications/<id>/send/     {"message": "متن ویرایش‌شده (اختیاری)"}
    POST notifications/<id>/discard/  پیامک فرستاده نمی‌شود
    """
    permission_classes = [GaragePermission]

    @transaction.atomic
    def post(self, request, pk, action):
        if action not in ('send', 'discard'):
            return Response({'detail': 'عمل نامعتبر.'}, status=404)
        log = NotificationLog.objects.select_for_update().filter(pk=pk).first()
        if log is None:
            return Response({'detail': 'پیامک پیدا نشد.'}, status=404)
        if log.status != 'pending':
            return Response({'detail': f'این پیامک قبلاً «{log.get_status_display()}» شده است.'}, status=400)
        if action == 'discard':
            log.status, log.error = 'cancelled', 'کاربر نفرستاد'
            log.decided_by = request.user
            log.decided_at = timezone.now()
            log.save(update_fields=['status', 'error', 'decided_by', 'decided_at'])
            return Response(_pending_row(log) | {'status': log.status})
        if not sms_enabled():
            return Response({'detail': 'سامانه‌ی پیامک روی سرور خاموش است (SMS_ENABLED).'}, status=400)
        message = request.data.get('message')
        if message is not None and len(str(message)) > 600:
            return Response({'message': 'متن پیامک خیلی بلند است.'}, status=400)
        deliver(log, request.user, None if message is None else str(message))
        if log.status != 'sent':
            return Response({'detail': f'ارسال ناموفق بود: {log.error}', **_pending_row(log), 'status': log.status}, status=502)
        return Response(_pending_row(log) | {'status': log.status})
