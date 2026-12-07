from datetime import date

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics
from rest_framework.response import Response
from rest_framework.views import APIView

from config.permissions import AccountingPermission
from garage_app.models import Staff
from payroll_app import accounting
from payroll_app.models import Loan, LoanRepayment, PayItem, PayrollSettings, PayRun, PayRunLine, StaffPayProfile
from payroll_app.serializers import (
    LoanSerializer, PayItemSerializer, PayrollSettingsSerializer, PayRunLineSerializer, PayRunSerializer,
    StaffPayProfileSerializer,
)
from payroll_app.services import build_run_lines, compute_all, finalize_run, reopen_run


def _date(v, field):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        from rest_framework.exceptions import ValidationError
        raise ValidationError({field: 'تاریخ نامعتبر است.'})


class PayrollSettingsAPIView(generics.RetrieveUpdateAPIView):
    serializer_class = PayrollSettingsSerializer
    permission_classes = [AccountingPermission]

    def get_object(self):
        return PayrollSettings.get()


class StaffPayProfileListAPIView(generics.ListAPIView):
    serializer_class = StaffPayProfileSerializer
    permission_classes = [AccountingPermission]
    pagination_class = None

    def get_queryset(self):
        missing = Staff.objects.filter(pay_profile__isnull=True)
        # دو درخواست هم‌زمان ممکن است هر دو بخواهند پروفایل بسازند
        StaffPayProfile.objects.bulk_create([StaffPayProfile(staff=s) for s in missing], ignore_conflicts=True)
        qs = StaffPayProfile.objects.select_related('staff__role').order_by('-staff__is_active', 'staff__first_name')
        if self.request.query_params.get('active') == '1':
            qs = qs.filter(staff__is_active=True)
        return qs


class StaffPayProfileDetailAPIView(generics.RetrieveUpdateAPIView):
    serializer_class = StaffPayProfileSerializer
    permission_classes = [AccountingPermission]

    def get_object(self):
        staff = get_object_or_404(Staff, pk=self.kwargs['staff_id'])
        return StaffPayProfile.objects.get_or_create(staff=staff)[0]


class PayItemListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = PayItemSerializer
    permission_classes = [AccountingPermission]

    def get_queryset(self):
        qs = PayItem.objects.select_related('staff', 'run')
        p = self.request.query_params
        if p.get('staff'):
            qs = qs.filter(staff_id=p['staff'])
        if p.get('kind'):
            qs = qs.filter(kind__in=p['kind'].split(','))
        if p.get('open') == '1':
            qs = qs.filter(run__isnull=True)
        if p.get('date_from'):
            qs = qs.filter(date__gte=p['date_from'])
        if p.get('date_to'):
            qs = qs.filter(date__lte=p['date_to'])
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        item = serializer.save(created_by=self.request.user)
        if item.kind == 'advance' and PayrollSettings.get().record_in_accounting:
            item.transaction = accounting.record(
                'expense', accounting.CAT_ADVANCE, f'مساعده — {item.staff}', item.amount, item.date,
                item.payment_method, item.note,
            )
            item.save(update_fields=['transaction'])


class PayItemDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = PayItemSerializer
    permission_classes = [AccountingPermission]
    queryset = PayItem.objects.select_related('staff', 'run', 'transaction')

    @transaction.atomic
    def perform_update(self, serializer):
        item = serializer.save()
        if item.transaction:
            t = item.transaction
            t.amount, t.occurred_at = item.amount or 0, item.date
            t.payment_method = item.payment_method if item.payment_method in accounting.VALID_METHODS else 'cash'
            t.save(update_fields=['amount', 'occurred_at', 'payment_method'])

    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.run_id and instance.run.status != 'draft':
            from rest_framework.exceptions import ValidationError
            raise ValidationError('این مورد در فیش قطعی تسویه شده و قابل حذف نیست.')
        if instance.transaction:
            instance.transaction.delete()
        instance.delete()


class LoanListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = LoanSerializer
    permission_classes = [AccountingPermission]

    def get_queryset(self):
        qs = Loan.objects.select_related('staff').prefetch_related('repayments__run')
        if self.request.query_params.get('staff'):
            qs = qs.filter(staff_id=self.request.query_params['staff'])
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        loan = serializer.save()
        if PayrollSettings.get().record_in_accounting:
            loan.transaction = accounting.record(
                'expense', accounting.CAT_LOAN, f'وام — {loan.staff}', loan.amount, loan.date, loan.payment_method, loan.note,
            )
            loan.save(update_fields=['transaction'])


class LoanDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = LoanSerializer
    permission_classes = [AccountingPermission]
    queryset = Loan.objects.select_related('staff', 'transaction').prefetch_related('repayments')

    @transaction.atomic
    def perform_update(self, serializer):
        loan = serializer.save()
        if loan.transaction:
            loan.transaction.amount, loan.transaction.occurred_at = loan.amount, loan.date
            loan.transaction.save(update_fields=['amount', 'occurred_at'])

    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.repayments.exists():
            from rest_framework.exceptions import ValidationError
            raise ValidationError('برای این وام قسط ثبت شده و قابل حذف نیست.')
        if instance.transaction:
            instance.transaction.delete()
        instance.delete()


class LoanRepayAPIView(APIView):
    """بازپرداخت دستی (نقدی) خارج از فیش حقوقی."""
    permission_classes = [AccountingPermission]

    @transaction.atomic
    def post(self, request, pk):
        loan = get_object_or_404(Loan, pk=pk)
        try:
            amount = int(request.data.get('amount') or 0)
        except (TypeError, ValueError):
            amount = 0
        if amount <= 0 or amount > loan.remaining:
            return Response({'amount': f'مبلغ باید بین ۱ و {loan.remaining:,} باشد.'}, status=400)
        day = _date(request.data.get('date') or timezone.localdate(), 'date')
        LoanRepayment.objects.create(loan=loan, amount=amount, date=day, note=request.data.get('note') or 'بازپرداخت دستی')
        if PayrollSettings.get().record_in_accounting:
            accounting.record('income', accounting.CAT_LOAN_REPAY, f'بازپرداخت وام — {loan.staff}', amount, day,
                              request.data.get('payment_method') or 'cash')
        return Response(LoanSerializer(Loan.objects.prefetch_related('repayments').get(pk=pk)).data)


class PayrollPreviewAPIView(APIView):
    """پیش‌نمایش حقوق یک دوره بدون ذخیره. ?date_from=&date_to=&staff=1,2"""
    permission_classes = [AccountingPermission]

    def get(self, request):
        start = _date(request.query_params.get('date_from'), 'date_from')
        end = _date(request.query_params.get('date_to'), 'date_to')
        staff = [int(x) for x in (request.query_params.get('staff') or '').split(',') if x.isdigit()] or None
        rows = compute_all(start, end, staff)
        return Response({
            'period_start': start, 'period_end': end, 'rows': rows,
            'totals': {k: sum(r[k] for r in rows) for k in ('gross', 'deductions_total', 'net')},
        })


class PayRunListCreateAPIView(generics.ListCreateAPIView):
    serializer_class = PayRunSerializer
    permission_classes = [AccountingPermission]
    queryset = PayRun.objects.prefetch_related('lines')

    @transaction.atomic
    def perform_create(self, serializer):
        staff_ids = serializer.validated_data.pop('staff_ids', None) or None
        run = serializer.save()
        build_run_lines(run, staff_ids)


class PayRunDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = PayRunSerializer
    permission_classes = [AccountingPermission]
    queryset = PayRun.objects.prefetch_related('lines')

    def perform_update(self, serializer):
        if serializer.instance.status != 'draft' and (
            'period_start' in serializer.validated_data or 'period_end' in serializer.validated_data
        ):
            from rest_framework.exceptions import ValidationError
            raise ValidationError('دوره‌ی فیش قطعی را نمی‌توان عوض کرد.')
        run = serializer.save()
        if run.status == 'draft':
            build_run_lines(run)

    def perform_destroy(self, instance):
        if instance.status != 'draft':
            from rest_framework.exceptions import ValidationError
            raise ValidationError('فقط فیش پیش‌نویس حذف می‌شود؛ ابتدا آن را به پیش‌نویس برگردانید.')
        instance.delete()


class PayRunActionAPIView(APIView):
    """
    POST payroll/runs/<pk>/<action>/
      recalculate | finalize | reopen
      pay   {line_ids?: [], method, paid_at}
      unpay {line_ids: []}
    """
    permission_classes = [AccountingPermission]

    @transaction.atomic
    def post(self, request, pk, action):
        run = get_object_or_404(PayRun.objects.select_for_update(), pk=pk)
        if action == 'recalculate':
            if run.status != 'draft':
                return Response({'detail': 'فقط فیش پیش‌نویس دوباره محاسبه می‌شود.'}, status=400)
            build_run_lines(run)
        elif action == 'finalize':
            finalize_run(run)
        elif action == 'reopen':
            try:
                reopen_run(run)
            except ValueError as e:
                return Response({'detail': str(e)}, status=400)
        elif action in ('pay', 'unpay'):
            if run.status == 'draft':
                return Response({'detail': 'ابتدا فیش را قطعی کنید.'}, status=400)
            ids = request.data.get('line_ids')
            lines = run.lines.all() if not ids else run.lines.filter(id__in=ids)
            if action == 'pay':
                method = request.data.get('method') or 'transfer'
                day = _date(request.data.get('paid_at') or timezone.localdate(), 'paid_at')
                record = PayrollSettings.get().record_in_accounting
                for line in lines.filter(paid=False):
                    if record and line.net > 0:
                        line.transaction = accounting.record(
                            'expense', accounting.CAT_SALARY, f'حقوق {run.title} — {line.staff_name}',
                            line.net, day, method,
                        )
                    line.paid, line.paid_at, line.payment_method = True, day, method
                    line.save()
            else:
                for line in lines.filter(paid=True):
                    if line.transaction:
                        line.transaction.delete()
                    line.transaction = None
                    line.paid, line.paid_at, line.payment_method = False, None, ''
                    line.save()
            all_paid = not run.lines.filter(paid=False, net__gt=0).exists()
            run.status = 'paid' if all_paid else 'finalized'
            run.save(update_fields=['status'])
        else:
            return Response({'detail': 'عملیات نامعتبر'}, status=404)
        return Response(PayRunSerializer(PayRun.objects.prefetch_related('lines').get(pk=run.pk)).data)


class PayRunLineListAPIView(generics.ListAPIView):
    """سابقه‌ی فیش‌های یک نفر: ?staff="""
    serializer_class = PayRunLineSerializer
    permission_classes = [AccountingPermission]

    def get_queryset(self):
        qs = PayRunLine.objects.select_related('run').exclude(run__status='draft')
        if self.request.query_params.get('staff'):
            qs = qs.filter(staff_id=self.request.query_params['staff'])
        return qs.order_by('-run__period_start')

    def list(self, request, *args, **kwargs):
        data = []
        for line in self.get_queryset():
            row = PayRunLineSerializer(line).data
            row['run'] = {'id': line.run.id, 'title': line.run.title, 'status': line.run.status,
                          'period_start': line.run.period_start, 'period_end': line.run.period_end}
            data.append(row)
        return Response(data)
