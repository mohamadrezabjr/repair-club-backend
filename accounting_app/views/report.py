from config.permissions import AccountingPermission
import csv

from django.http import HttpResponse
from django.utils import timezone
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting_app import reports
from accounting_app.models import Payment, Transaction


def _range(request):
    today = timezone.localdate()
    date_from = reports.parse_date(request.query_params.get('date_from'), today.replace(day=1))
    date_to = reports.parse_date(request.query_params.get('date_to'), today)
    return date_from, date_to


class AccountingSummaryAPIView(APIView):
    """خلاصه‌ی مالی یک بازه. ?date_from=YYYY-MM-DD&date_to=YYYY-MM-DD"""
    permission_classes = [AccountingPermission]

    def get(self, request):
        return Response(reports.compute_summary(*_range(request)))


class AccountingChartsAPIView(APIView):
    """داده‌ی نمودارهای حسابداری. ?date_from=&date_to="""
    permission_classes = [AccountingPermission]

    def get(self, request):
        from accounting_app.charts import chart_data
        return Response(chart_data(*_range(request)))


class AccountingTrendAPIView(APIView):
    """
    روند چند بازه (مثلاً ۱۲ ماه شمسی که فرانت حساب می‌کند).
    ?ranges=2026-03-21:2026-04-20,2026-04-21:2026-05-21
    """
    permission_classes = [AccountingPermission]

    def get(self, request):
        out = []
        for chunk in (request.query_params.get('ranges') or '').split(',')[:24]:
            if ':' not in chunk:
                continue
            a, b = chunk.split(':', 1)
            df, dt = reports.parse_date(a), reports.parse_date(b)
            if not df or not dt:
                continue
            s = reports.compute_summary(df, dt)
            out.append({
                'date_from': df, 'date_to': dt,
                'income': s['income']['total'] - s['income']['tax'],
                'expense': s['expense']['total'],
                'profit': s['profit'],
                'received': s['cash']['received'],
            })
        return Response(out)


class TopItemsAPIView(APIView):
    permission_classes = [AccountingPermission]

    def get(self, request):
        return Response(reports.top_items(*_range(request)))


class StaffPerformanceAPIView(APIView):
    permission_classes = [AccountingPermission]

    def get(self, request):
        return Response(reports.staff_performance(*_range(request)))


class DailyReportAPIView(APIView):
    permission_classes = [AccountingPermission]

    def get(self, request):
        day = reports.parse_date(request.query_params.get('date'), timezone.localdate())
        return Response(reports.daily_report(day))


class DayReportAPIView(APIView):
    """گزارش کامل یک روز. ?date=YYYY-MM-DD (پیش‌فرض امروز)"""
    permission_classes = [AccountingPermission]

    def get(self, request):
        from accounting_app.day_report import day_report
        day = reports.parse_date(request.query_params.get('date'), timezone.localdate())
        return Response(day_report(day))


class DebtorsAPIView(APIView):
    """فهرست بدهکاران: ویزیت‌هایی که مانده‌ی حساب دارند."""
    permission_classes = [AccountingPermission]

    def get(self, request):
        rows = []
        for v in reports.debtor_visits():
            car = v.car
            owner = car.owner if car else None
            profile = getattr(owner, 'profile', None) if owner else None
            rows.append({
                'visit_id': v.id,
                'status': v.status,
                'created_at': v.created_at,
                'invoice_number': v.invoice_number,
                'plate_number': car.plate_number if car else None,
                'car': {
                    'plate_first': car.plate_first, 'plate_letter': car.plate_letter,
                    'plate_second': car.plate_second, 'plate_region': car.plate_region,
                } if car else None,
                'owner_name': ' '.join(filter(None, [getattr(profile, 'first_name', None),
                                                     getattr(profile, 'last_name', None)])) or None,
                'owner_phone': owner.phone if owner else None,
                'total_amount': v.total_amount,
                'paid_amount': v.paid_amount,
                'balance': v.balance,
            })
        rows.sort(key=lambda r: -r['balance'])
        return Response(rows)


def _csv_response(filename, header, rows):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{filename}"'
    resp.write('﻿')  # BOM تا اکسل فارسی را درست نشان دهد
    writer = csv.writer(resp)
    writer.writerow(header)
    writer.writerows(rows)
    return resp


class ExportCSVAPIView(APIView):
    """
    خروجی CSV (قابل باز شدن در اکسل).
    /accounting/export/<kind>/?date_from&date_to — kind: transactions | payments | sales
    """
    permission_classes = [AccountingPermission]

    def get(self, request, kind):
        date_from, date_to = _range(request)
        suffix = f'{date_from}_{date_to}'
        if kind == 'transactions':
            qs = Transaction.objects.filter(occurred_at__gte=date_from, occurred_at__lte=date_to).select_related('category')
            return _csv_response(
                f'transactions_{suffix}.csv',
                ['تاریخ', 'نوع', 'عنوان', 'دسته', 'روش پرداخت', 'مبلغ (تومان)', 'توضیحات'],
                [[t.occurred_at, t.get_kind_display(), t.title, t.category.name if t.category else '',
                  t.get_payment_method_display(), t.amount, t.description or ''] for t in qs],
            )
        if kind == 'payments':
            qs = Payment.objects.filter(paid_at__gte=date_from, paid_at__lte=date_to).select_related('visit__car')
            return _csv_response(
                f'payments_{suffix}.csv',
                ['تاریخ', 'ویزیت', 'پلاک', 'روش', 'مبلغ (تومان)', 'توضیحات'],
                [[p.paid_at, p.visit_id, p.visit.car.plate_number if p.visit.car else '',
                  p.get_method_display(), p.amount, p.description or ''] for p in qs],
            )
        if kind == 'sales':
            from garage_app.views.visit import visit_queryset
            qs = visit_queryset().filter(created_at__date__gte=date_from, created_at__date__lte=date_to)
            return _csv_response(
                f'sales_{suffix}.csv',
                ['تاریخ', 'ویزیت', 'شماره فاکتور', 'پلاک', 'وضعیت', 'سرویس‌ها', 'کالاها', 'تخفیف',
                 'مالیات', 'جمع کل', 'پرداخت‌شده', 'مانده'],
                [[timezone.localtime(v.created_at).date(), v.id, v.invoice_number or '',
                  v.car.plate_number if v.car else ('فروش مستقیم' if v.kind == 'counter' else ''), v.get_status_display(), v.services_total,
                  v.products_total, v.discount, v.tax_amount, v.total_amount, v.paid_amount, v.balance]
                 for v in qs],
            )
        return Response({'detail': 'نوع خروجی نامعتبر است.'}, status=400)
