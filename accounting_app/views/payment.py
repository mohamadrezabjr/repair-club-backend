from config.permissions import AccountingPermission, PaymentPermission
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.generics import DestroyAPIView, ListCreateAPIView, RetrieveUpdateDestroyAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response

from accounting_app import reports
from accounting_app.models import CashClosing, ChequeStatus, Payment
from accounting_app.serializers import CashClosingSerializer, PaymentSerializer


class PaymentListCreateAPIView(ListCreateAPIView):
    serializer_class = PaymentSerializer
    permission_classes = [PaymentPermission]

    def get_queryset(self):
        qs = Payment.objects.all().select_related('cheque')
        p = self.request.query_params
        if p.get('visit'):
            qs = qs.filter(visit_id=p['visit'])
        df, dt = reports.parse_date(p.get('date_from')), reports.parse_date(p.get('date_to'))
        if df:
            qs = qs.filter(paid_at__gte=df)
        if dt:
            qs = qs.filter(paid_at__lte=dt)
        return qs


class PaymentDestroyAPIView(DestroyAPIView):
    queryset = Payment.objects.all().select_related('cheque')
    serializer_class = PaymentSerializer
    permission_classes = [PaymentPermission]

    @transaction.atomic
    def perform_destroy(self, instance):
        cheque = instance.cheque
        instance.delete()
        # چکی که فقط برای این پرداخت ساخته شده و هنوز پاس نشده هم حذف می‌شود
        if cheque is not None and cheque.status == ChequeStatus.PENDING:
            cheque.delete()


class CashClosingListCreateAPIView(ListCreateAPIView):
    serializer_class = CashClosingSerializer
    permission_classes = [AccountingPermission]
    queryset = CashClosing.objects.all()

    def perform_create(self, serializer):
        day = serializer.validated_data.get('date') or timezone.localdate()
        expected = reports.daily_report(day)['expected_cash']
        serializer.save(expected_cash=expected, closed_by=self.request.user)


class CashClosingDetailAPIView(RetrieveUpdateDestroyAPIView):
    serializer_class = CashClosingSerializer
    permission_classes = [AccountingPermission]
    queryset = CashClosing.objects.all()
