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
