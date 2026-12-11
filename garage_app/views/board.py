"""
آمار تابلوی تعمیرگاه: بار کاری هر سرویس‌کار و زمان واقعی کارها.
خود کارت‌ها از garage/visits/?status=queued,repairing,ready خوانده می‌شوند.
"""
from collections import defaultdict
from datetime import timedelta

from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from config.permissions import GaragePermission
from garage_app.models import ServiceOrder, Staff, Visit

ACTIVE = ('queued', 'repairing', 'ready')


def _minutes(a, b):
    return max(0, int((b - a).total_seconds() // 60))


def _avg(values):
    return round(sum(values) / len(values)) if values else None


class WorkshopBoardStatsAPIView(APIView):
    permission_classes = [GaragePermission]

    def get(self, request):
        now = timezone.now()
        today = timezone.localdate()
        since = now - timedelta(days=90)

        # ── بار کاری سرویس‌کاران ──
        load = {
            s.id: {'id': s.id, 'name': str(s), 'role': s.role.name if s.role else None,
                   'active_visits': 0, 'pending': 0, 'in_progress': 0, 'done_today': 0}
            for s in Staff.objects.filter(is_active=True).select_related('role')
        }
        active_visits = Visit.objects.filter(status__in=ACTIVE).prefetch_related('staff', 'service_orders__staff')
        for v in active_visits:
            seen = set()
            for s in v.staff.all():
                seen.add(s.id)
            for so in v.service_orders.all():
                for s in so.staff.all():
                    seen.add(s.id)
                    if s.id in load:
                        if so.status == 'pending':
                            load[s.id]['pending'] += 1
                        elif so.status == 'in-progress':
                            load[s.id]['in_progress'] += 1
            for sid in seen:
                if sid in load:
                    load[sid]['active_visits'] += 1
        for so in ServiceOrder.objects.filter(finished_at__date=today).prefetch_related('staff'):
            for s in so.staff.all():
                if s.id in load:
                    load[s.id]['done_today'] += 1

        # ── زمان واقعی هر نوع کار (۹۰ روز اخیر) ──
        durations = defaultdict(list)
        finished = (
            ServiceOrder.objects.filter(finished_at__gte=since, started_at__isnull=False)
            .exclude(visits__status='cancelled').select_related('service')
        )
        for so in finished:
            title = so.title or (so.service.title if so.service else 'سرویس')
            durations[title].append(_minutes(so.started_at, so.finished_at))
        by_title = sorted(
            ({'title': t, 'count': len(v), 'avg_minutes': _avg(v), 'max_minutes': max(v)} for t, v in durations.items()),
            key=lambda r: -r['count'],
        )[:30]

        # ── زمان انتظار و تعمیر ویزیت‌ها ──
        recent = Visit.objects.filter(kind='service', created_at__gte=since, is_imported=False).exclude(status='cancelled')
        waits = [_minutes(v.created_at, v.started_at) for v in recent if v.started_at]
        repairs = [_minutes(v.started_at, v.ready_at) for v in recent if v.started_at and v.ready_at]

        return Response({
            'staff': sorted(load.values(), key=lambda r: -(r['pending'] + r['in_progress'])),
            'durations': by_title,
            'avg_wait_minutes': _avg(waits),
            'avg_repair_minutes': _avg(repairs),
            'delivered_today': Visit.objects.filter(kind='service', delivered_at__date=today).count(),
            'received_today': Visit.objects.filter(kind='service', created_at__date=today, is_imported=False).count(),
        })
