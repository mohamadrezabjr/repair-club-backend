from config.permissions import AccountingPermission
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from accounting_app.models import Cheque
from accounting_app.serializers import ChequeSerializer
from accounting_app.views.transaction import valid_iso_date


class ChequeListCreateAPIView(ListCreateAPIView):
    serializer_class = ChequeSerializer
    permission_classes = [AccountingPermission]

    def get_queryset(self):
        qs = Cheque.objects.all().select_related('payment')
        params = self.request.query_params
        direction = params.get('direction')
        if direction in ('received', 'issued'):
            qs = qs.filter(direction=direction)
        status = params.get('status')
        if status:
            qs = qs.filter(status=status)
        # فیلتر بر اساس بازه‌ی تاریخ سررسید (برای «چک‌های این ماه»)
        due_from = valid_iso_date(params.get('due_from'))
        due_to = valid_iso_date(params.get('due_to'))
        # چک‌های پاس‌شده در یک بازه (مثلاً همین ماه)
        cleared_from = valid_iso_date(params.get('cleared_from'))
        cleared_to = valid_iso_date(params.get('cleared_to'))
        if cleared_from:
            qs = qs.filter(cleared_at__gte=cleared_from)
        if cleared_to:
            qs = qs.filter(cleared_at__lte=cleared_to)
        # چک‌های در جریانی که ظرف N روز آینده سررسید می‌شوند (یادآوری)
        due_within = params.get('due_within')
        if due_within and due_within.isdigit():
            from datetime import timedelta
            from django.utils import timezone
            today = timezone.localdate()
            qs = qs.filter(status='pending', due_date__gte=today,
                           due_date__lte=today + timedelta(days=int(due_within)))
        if due_from:
            qs = qs.filter(due_date__gte=due_from)
        if due_to:
            qs = qs.filter(due_date__lte=due_to)
        return qs


class ChequeRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = Cheque.objects.all()
    serializer_class = ChequeSerializer
    permission_classes = [AccountingPermission]
