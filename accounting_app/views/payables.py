"""
بدهی‌های ما (پرداختنی‌ها): چقدر و به چه کسانی بابت چه چیزی بدهکاریم.

  - تأمین‌کنندگان: خریدهای انبار منهای پرداخت‌ها (با ریز خریدها و پرداخت‌ها)
  - چک‌های صادرشده‌ای که هنوز پاس نشده‌اند (با سررسید)
  - حقوقِ قطعی‌شده‌ای که هنوز پرداخت نشده

داده‌ی تازه‌ای ساخته نمی‌شود؛ همه از بخش‌های موجود (انبار، چک‌ها، حقوق) جمع می‌شود.
"""
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from config.permissions import AccountingPermission


def supplier_payables():
    from inventory_app.models import StockEntry, SupplierPayment
    from inventory_app.views.stock import supplier_queryset
    out = []
    for s in supplier_queryset().filter(balance__gt=0).order_by('-balance'):
        entries = StockEntry.objects.filter(supplier_ref=s).select_related('product').order_by('-created_at')[:50]
        payments = SupplierPayment.objects.filter(supplier=s).order_by('-paid_at', '-created_at')[:30]
        out.append({
            'id': s.id, 'name': s.name, 'phone': s.phone,
            'balance': s.balance, 'total_purchases': s.total_purchases, 'total_paid': s.total_paid,
            'last_purchase': entries[0].created_at if entries else None,
            'purchases': [{
                'date': e.created_at, 'product': e.product.name if e.product_id else None,
                'quantity': e.quantity, 'unit_price': e.unit_purchase_price, 'total': e.quantity * e.unit_purchase_price,
            } for e in entries],
            'payments': [{'date': p.paid_at, 'amount': p.amount, 'method': p.method, 'description': p.description} for p in payments],
        })
    return out


def cheque_payables():
    from accounting_app.models import Cheque
    today = timezone.localdate()
    return [{
        'id': c.id, 'amount': c.amount, 'due_date': c.due_date, 'days_left': (c.due_date - today).days,
        'counterparty': c.counterparty, 'cheque_number': c.cheque_number, 'bank_name': c.bank_name,
        'description': c.description,
    } for c in Cheque.objects.filter(direction='issued', status='pending').order_by('due_date')]


def salary_payables():
    from payroll_app.models import PayRunLine
    lines = (PayRunLine.objects.filter(run__status='finalized', paid=False, net__gt=0)
             .select_related('run').order_by('run__period_end', 'staff_name'))
    return [{
        'line_id': l.id, 'run_id': l.run_id, 'run_title': l.run.title, 'period_end': l.run.period_end,
        'staff_name': l.staff_name, 'net': l.net,
    } for l in lines]


class PayablesAPIView(APIView):
    """GET accounting/payables/"""
    permission_classes = [AccountingPermission]

    def get(self, request):
        suppliers, cheques, salaries = supplier_payables(), cheque_payables(), salary_payables()
        s_total = sum(x['balance'] for x in suppliers)
        c_total = sum(x['amount'] for x in cheques)
        p_total = sum(x['net'] for x in salaries)
        return Response({
            'summary': {
                'total': s_total + c_total + p_total,
                'suppliers': s_total, 'cheques': c_total, 'salaries': p_total,
                'overdue_cheques': sum(1 for x in cheques if x['days_left'] < 0),
            },
            'suppliers': suppliers,
            'cheques': cheques,
            'salaries': salaries,
        })
