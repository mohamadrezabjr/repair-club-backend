"""
محاسبات گزارش‌های مالی.

مبنای «سود» تعهدی است: فروش (سرویس + کالا − تخفیف) منهای بهای تمام‌شده‌ی کالای
فروخته‌شده و هزینه‌های دستی. خرید انبار دیگر مستقیم هزینه حساب نمی‌شود (چون کالا
هنوز در انبار است)، ولی در بخش «نقدی» و گزارش‌ها نمایش داده می‌شود.
مالیات بر ارزش افزوده بدهیِ مالیاتی است و جزو سود حساب نمی‌شود.
"""
from collections import defaultdict
from datetime import date

from django.db.models import Count, F, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounting_app.models import Cheque, ChequeDirection, ChequeStatus, Payment, Transaction


def parse_date(value, default=None):
    if not value:
        return default
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return default


def _sum(qs, expr):
    return qs.aggregate(t=Coalesce(Sum(expr), Value(0)))['t']


def active_service_orders(date_from, date_to):
    from garage_app.models import ServiceOrder
    return ServiceOrder.objects.filter(
        created_at__date__gte=date_from, created_at__date__lte=date_to,
    ).exclude(visits__status='cancelled')


def active_product_orders(date_from, date_to):
    from inventory_app.models import ProductOrder
    return ProductOrder.objects.filter(
        created_at__date__gte=date_from, created_at__date__lte=date_to,
    ).exclude(visits__status='cancelled')


SALE_EXPR = F('quantity') * Coalesce(F('unit_price'), F('product__selling_price'), Value(0))
COST_EXPR = F('quantity') * Coalesce(F('unit_purchase_price'), F('product__purchase_price'), Value(0))


def compute_summary(date_from, date_to):
    from garage_app.models import Visit
    from inventory_app.models import StockEntry

    today = timezone.localdate()

    # ── فروش (تعهدی) ──
    services = _sum(active_service_orders(date_from, date_to), 'price')
    product_orders = active_product_orders(date_from, date_to)
    products = _sum(product_orders, SALE_EXPR)
    cogs = _sum(product_orders, COST_EXPR)

    visits_in_range = Visit.objects.filter(
        created_at__date__gte=date_from, created_at__date__lte=date_to,
    ).exclude(status='cancelled').prefetch_related('service_orders', 'product_orders__product')
    discounts = 0
    tax = 0
    for v in visits_in_range:
        discounts += v.discount or 0
        tax += v.tax_amount

    other_income = _sum(
        Transaction.objects.filter(kind='income', occurred_at__gte=date_from, occurred_at__lte=date_to),
        'amount',
    )
    income_total = services + products - discounts + tax + other_income

    # ── هزینه‌ها ──
    manual_qs = Transaction.objects.filter(kind='expense', occurred_at__gte=date_from, occurred_at__lte=date_to)
    manual = _sum(manual_qs, 'amount')
    by_category = [
        {'category': row['category__name'] or 'بدون دسته', 'amount': row['amount']}
        for row in manual_qs.values('category__name')
        .annotate(amount=Coalesce(Sum('amount'), Value(0)))
        .order_by('-amount')
    ]
    purchases = _sum(
        StockEntry.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to),
        F('quantity') * F('unit_purchase_price'),
    )
    expense_total = cogs + manual

    gross_profit = services + products - discounts - cogs
    profit = gross_profit + other_income - manual

    # ── نقدی (دریافت/پرداخت واقعی) ──
    payments = Payment.objects.filter(paid_at__gte=date_from, paid_at__lte=date_to)
    received_by_method = {
        row['method']: row['amount']
        for row in payments.values('method').annotate(amount=Coalesce(Sum('amount'), Value(0)))
    }
    received = sum(received_by_method.values())
    supplier_paid = 0
    try:
        from inventory_app.models import SupplierPayment
        supplier_paid = _sum(
            SupplierPayment.objects.filter(paid_at__gte=date_from, paid_at__lte=date_to), 'amount'
        )
    except ImportError:
        pass
    cash_in = received + other_income
    cash_out = manual + supplier_paid

    # ── چک‌ها ──
    def cheque_stats(qs):
        agg = qs.aggregate(count=Count('id'), amount=Coalesce(Sum('amount'), Value(0)))
        return {'count': agg['count'], 'amount': agg['amount']}

    pending = Cheque.objects.filter(status=ChequeStatus.PENDING)

    return {
        'date_from': date_from,
        'date_to': date_to,
        'income': {
            'services': services,
            'products': products,
            'discounts': discounts,
            'tax': tax,
            'other': other_income,
            'total': income_total,
        },
        'expense': {
            'cogs': cogs,
            'manual': manual,
            'purchases': purchases,
            'by_category': by_category,
            'total': expense_total,
        },
        'gross_profit': gross_profit,
        'profit': profit,
        'cash': {
            'received': received,
            'received_by_method': received_by_method,
            'other_income': other_income,
            'supplier_paid': supplier_paid,
            'manual_expenses': manual,
            'cash_in': cash_in,
            'cash_out': cash_out,
            'net': cash_in - cash_out,
        },
        'receivables': receivables_summary(),
        'cheques': {
            'due': cheque_stats(pending.filter(due_date__gte=date_from, due_date__lte=date_to)),
            'cleared': cheque_stats(
                Cheque.objects.filter(status=ChequeStatus.CLEARED).filter(
                    Q(cleared_at__gte=date_from, cleared_at__lte=date_to)
                    | Q(cleared_at__isnull=True, due_date__gte=date_from, due_date__lte=date_to)
                )
            ),
            'overdue': cheque_stats(pending.filter(due_date__lt=today)),
            'received_pending': cheque_stats(pending.filter(direction=ChequeDirection.RECEIVED)),
            'issued_pending': cheque_stats(pending.filter(direction=ChequeDirection.ISSUED)),
        },
    }


def debtor_visits():
    """ویزیت‌های غیرلغوشده‌ای که مانده‌ی حساب دارند."""
    from garage_app.views.visit import visit_queryset
    visits = visit_queryset().exclude(status='cancelled').exclude(service_orders=None, product_orders=None)
    return [v for v in visits if v.balance > 0]


def receivables_summary():
    debtors = debtor_visits()
    return {'count': len(debtors), 'amount': sum(v.balance for v in debtors)}


UNCATEGORIZED = 'بدون دسته'


def top_items(date_from, date_to, limit=10):
    services = defaultdict(lambda: {'count': 0, 'revenue': 0})
    for so in active_service_orders(date_from, date_to).select_related('service'):
        title = so.title or (so.service.title if so.service else 'سرویس بدون عنوان')
        services[title]['count'] += 1
        services[title]['revenue'] += so.price or 0

    products = (
        active_product_orders(date_from, date_to)
        .values('product_id', 'product__name', 'title')
        .annotate(revenue=Sum(SALE_EXPR), cost=Sum(COST_EXPR), qty=Coalesce(Sum('quantity'), Value(0)))
        .order_by('-revenue')[:limit]
    )
    # فروش به تفکیک دسته (مبلغ ردیف‌ها، قبل از تخفیف کل فاکتور)
    svc_cats = defaultdict(lambda: {'count': 0, 'revenue': 0})
    for so in active_service_orders(date_from, date_to).select_related('service__category'):
        cat = so.service.category if so.service else None
        key = (cat.id, cat.name) if cat else (None, UNCATEGORIZED)
        svc_cats[key]['count'] += 1
        svc_cats[key]['revenue'] += so.price or 0
    prod_cats = (
        active_product_orders(date_from, date_to)
        .values('product__product_type_id', 'product__product_type__name')
        .annotate(revenue=Sum(SALE_EXPR), cost=Sum(COST_EXPR), qty=Coalesce(Sum('quantity'), Value(0)))
    )
    return {
        'service_categories': sorted(
            ({'category_id': k[0], 'name': k[1], **v} for k, v in svc_cats.items()), key=lambda r: -r['revenue']
        ),
        'product_categories': sorted(
            (
                {
                    'category_id': c['product__product_type_id'],
                    'name': c['product__product_type__name'] or UNCATEGORIZED,
                    'quantity': c['qty'],
                    'revenue': c['revenue'] or 0,
                    'cost': c['cost'] or 0,
                    'profit': (c['revenue'] or 0) - (c['cost'] or 0),
                }
                for c in prod_cats
            ),
            key=lambda r: -r['revenue'],
        ),
        'services': sorted(
            ({'title': t, **v} for t, v in services.items()), key=lambda r: -r['revenue']
        )[:limit],
        'products': [
            {
                'product_id': p['product_id'],
                'name': p['product__name'] or p['title'] or 'کالای حذف‌شده',
                'quantity': p['qty'],
                'revenue': p['revenue'] or 0,
                'cost': p['cost'] or 0,
                'profit': (p['revenue'] or 0) - (p['cost'] or 0),
            }
            for p in products
        ],
    }


def staff_performance(date_from, date_to):
    """کارکرد سرویس‌کارها: مبلغ هر سرویس بین سرویس‌کارانش تقسیم می‌شود."""
    from garage_app.models import Staff
    rows = {}
    orders = active_service_orders(date_from, date_to).prefetch_related('staff')
    for so in orders:
        staff = list(so.staff.all())
        if not staff:
            continue
        share = (so.price or 0) // len(staff)
        for s in staff:
            r = rows.setdefault(s.id, {'staff_id': s.id, 'name': str(s), 'orders': 0, 'done': 0, 'revenue': 0,
                                       'commission_percent': s.commission_percent})
            r['orders'] += 1
            r['done'] += 1 if so.status == 'done' else 0
            r['revenue'] += share
    # کمیسیون با همان قواعد بخش «حقوق و دستمزد» (مبنا، تقسیم، تخفیف) تا عددها یکی باشند
    from payroll_app.models import PayrollSettings
    from payroll_app.services import commission_bases
    bases = commission_bases(date_from, date_to, PayrollSettings.get())
    for r in rows.values():
        base = bases.get(r['staff_id'], {}).get('services', 0)
        r['commission'] = int(base * r['commission_percent'] / 100)
    # سرویس‌کاران فعال بدون کار هم نمایش داده شوند
    for s in Staff.objects.filter(is_active=True).exclude(id__in=rows.keys()):
        rows[s.id] = {'staff_id': s.id, 'name': str(s), 'orders': 0, 'done': 0, 'revenue': 0,
                      'commission_percent': s.commission_percent, 'commission': 0}
    return sorted(rows.values(), key=lambda r: -r['revenue'])


def _plate_display(car):
    return f'{car.plate_first:02d} {car.plate_letter} {car.plate_second:03d} - {car.plate_region:02d}'


def daily_report(day):
    from accounting_app.models import CashClosing
    payments = Payment.objects.filter(paid_at=day).select_related('visit__car')
    by_method = defaultdict(int)
    for p in payments:
        by_method[p.method] += p.amount
    income_tx = Transaction.objects.filter(kind='income', occurred_at=day)
    expense_tx = Transaction.objects.filter(kind='expense', occurred_at=day)
    cash_income = by_method.get('cash', 0) + _sum(income_tx.filter(payment_method='cash'), 'amount')
    cash_expense = _sum(expense_tx.filter(payment_method='cash'), 'amount')
    supplier_cash = 0
    try:
        from inventory_app.models import SupplierPayment
        supplier_cash = _sum(SupplierPayment.objects.filter(paid_at=day, method='cash'), 'amount')
    except ImportError:
        pass
    closing = CashClosing.objects.filter(date=day).first()
    return {
        'date': day,
        'payments_by_method': dict(by_method),
        'payments_total': sum(by_method.values()),
        'other_income': _sum(income_tx, 'amount'),
        'expenses': _sum(expense_tx, 'amount'),
        'expected_cash': cash_income - cash_expense - supplier_cash,
        'payments': [
            {
                'id': p.id, 'visit': p.visit_id, 'amount': p.amount, 'method': p.method,
                'method_display': p.get_method_display(),
                'plate': _plate_display(p.visit.car) if p.visit and p.visit.car else None,
            }
            for p in payments
        ],
        'closing': (
            {'id': closing.id, 'counted_cash': closing.counted_cash, 'expected_cash': closing.expected_cash,
             'difference': closing.difference, 'note': closing.note}
            if closing else None
        ),
    }
