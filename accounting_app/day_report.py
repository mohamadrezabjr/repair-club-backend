"""
گزارش کامل یک روز: چه فروختیم، چه سرویس‌هایی انجام شد، چه خودروهایی آمدند و رفتند، چه پولی
آمد و رفت.

اعداد اصلی (فروش، تخفیف، مالیات، بهای کالا، هزینه، سود، دریافتی) از همان compute_summary ماهانه
برای بازه‌ی یک‌روزه می‌آیند، پس جمع گزارش‌های روزانه با خلاصه‌ی ماه یکی است:
  - فروش سرویس و کالا در روزی حساب می‌شود که ثبت شده‌اند (نه روز تحویل یا پرداخت)
  - تخفیف و مالیات در روز پذیرش ویزیت
  - دریافتی‌ها در روز پرداخت
"""
from collections import defaultdict

from django.db.models import F, Value
from django.db.models.functions import Coalesce

from accounting_app.models import Cheque, ChequeStatus, Payment, Transaction
from accounting_app.reports import (
    COST_EXPR, SALE_EXPR, _plate_display, active_product_orders, active_service_orders, compute_summary,
)


def _visit_row(v):
    owner = v.owner  # مالک خودرو یا مشتریِ فروش مستقیم
    p = getattr(owner, 'profile', None) if owner else None
    name = ' '.join(filter(None, [getattr(p, 'first_name', None), getattr(p, 'last_name', None)])) or None
    phone = owner.phone if owner else None
    return {
        'visit_id': v.id,
        'invoice_number': v.invoice_number,
        'status': v.status,
        'plate': _plate_display(v.car) if v.car else None,
        'car_model': (' '.join(filter(None, [v.car.model.make, v.car.model.model])) or None) if v.car and v.car.model_id else None,
        'customer': name,
        'phone': phone,
        'created_at': v.created_at,
        'delivered_at': v.delivered_at,
        'items': [so.title or (so.service.title if so.service_id and so.service else 'سرویس') for so in v.service_orders.all()]
        + [po.title or (po.product.name if po.product_id and po.product else 'قطعه') for po in v.product_orders.all()],
        'total': v.total_amount,
        'paid': v.paid_amount,
        'balance': v.balance,
    }


def _staff_name(s):
    return ' '.join(filter(None, [s.first_name, s.last_name])) or f'#{s.id}'


def day_report(day):
    from garage_app.views.visit import visit_queryset
    from inventory_app.models import StockEntry

    summary = compute_summary(day, day)

    # ── خودروها ──
    all_visits = visit_queryset().select_related('car__owner__profile', 'car__model', 'customer__profile')
    visits = all_visits.filter(kind='service')
    admitted = [_visit_row(v) for v in visits.filter(created_at__date=day).exclude(status='cancelled').order_by('created_at')]
    delivered_qs = visits.filter(delivered_at__date=day, status='delivered').order_by('delivered_at')
    delivered = [_visit_row(v) for v in delivered_qs]
    # فروش مستقیم (پیشخوان) جدا از خودروها
    counter = [_visit_row(v) for v in all_visits.filter(kind='counter', created_at__date=day)
               .exclude(status='cancelled').order_by('created_at')]

    # ── سرویس‌ها (گروه‌بندی بر اساس عنوان) و کار هر سرویس‌کار ──
    svc_groups = defaultdict(lambda: {'count': 0, 'revenue': 0, 'staff': set()})
    staff = defaultdict(lambda: {'services': 0, 'revenue': 0})
    service_rows = []
    so_qs = (active_service_orders(day, day).select_related('service')
             .prefetch_related('staff', 'visits__car').order_by('created_at'))
    for so in so_qs:
        title = so.title or (so.service.title if so.service_id and so.service else 'سرویس')
        names = [_staff_name(s) for s in so.staff.all()]
        g = svc_groups[title]
        g['count'] += 1
        g['revenue'] += so.price or 0
        g['staff'].update(names)
        # مبلغ سرویس چندنفره بین سرویس‌کاران تقسیم می‌شود
        for n in names:
            staff[n]['services'] += 1
            staff[n]['revenue'] += (so.price or 0) // len(names)
        v = next(iter(so.visits.all()), None)
        service_rows.append({
            'title': title, 'price': so.price or 0, 'status': so.status, 'staff': names,
            'visit_id': v.id if v else None, 'plate': _plate_display(v.car) if v and v.car else None,
        })
    services = sorted(
        ({'title': t, 'count': g['count'], 'revenue': g['revenue'], 'staff': sorted(g['staff'])} for t, g in svc_groups.items()),
        key=lambda r: -r['revenue'],
    )

    # ── قطعات فروخته‌شده ──
    prod_groups = defaultdict(lambda: {'quantity': 0, 'revenue': 0, 'cost': 0})
    po_qs = active_product_orders(day, day).select_related('product').annotate(
        sale=SALE_EXPR, cost_total=COST_EXPR,
    )
    for po in po_qs:
        name = po.title or (po.product.name if po.product_id and po.product else 'قطعه')
        g = prod_groups[name]
        g['quantity'] += po.quantity or 0
        g['revenue'] += po.sale or 0
        g['cost'] += po.cost_total or 0
    products = sorted(
        ({'title': t, **g, 'profit': g['revenue'] - g['cost']} for t, g in prod_groups.items()),
        key=lambda r: -r['revenue'],
    )

    # ── پول ──
    payments = (Payment.objects.filter(paid_at=day)
                .select_related('visit__car__owner__profile', 'visit__customer__profile').order_by('created_at'))
    payment_rows = []
    for p in payments:
        car = p.visit.car if p.visit_id else None
        owner = p.visit.owner if p.visit_id else None
        prof = getattr(owner, 'profile', None) if owner else None
        name = ' '.join(filter(None, [getattr(prof, 'first_name', None), getattr(prof, 'last_name', None)])) or None
        payment_rows.append({
            'id': p.id, 'visit_id': p.visit_id, 'amount': p.amount, 'method': p.method,
            'plate': _plate_display(car) if car else ('فروش مستقیم' if p.visit_id and p.visit.kind == 'counter' else None),
            'customer': name,
        })
    tx = Transaction.objects.filter(occurred_at=day).select_related('category').order_by('id')
    tx_row = lambda t: {  # noqa: E731
        'id': t.id, 'title': t.title, 'amount': t.amount, 'category': t.category.name if t.category_id else None,
        'method': t.payment_method, 'description': t.description,
    }
    expenses = [tx_row(t) for t in tx if t.kind == 'expense']
    other_income = [tx_row(t) for t in tx if t.kind == 'income']

    supplier_payments, purchases = [], []
    try:
        from inventory_app.models import SupplierPayment
        supplier_payments = [
            {'supplier': sp.supplier.name, 'amount': sp.amount, 'method': sp.method}
            for sp in SupplierPayment.objects.filter(paid_at=day).select_related('supplier')
        ]
    except ImportError:
        pass
    for e in StockEntry.objects.filter(created_at__date=day).select_related('product', 'supplier_ref'):
        purchases.append({
            'product': e.product.name if e.product_id else None, 'quantity': e.quantity,
            'unit_price': e.unit_purchase_price, 'total': e.quantity * e.unit_purchase_price,
            'supplier': e.supplier_ref.name if e.supplier_ref_id else (e.supplier or None),
        })

    # ── چک‌ها ──
    cheque_row = lambda c: {  # noqa: E731
        'id': c.id, 'direction': c.direction, 'amount': c.amount, 'counterparty': c.counterparty,
        'cheque_number': c.cheque_number, 'bank_name': c.bank_name, 'status': c.status,
    }
    cheques_due = [cheque_row(c) for c in Cheque.objects.filter(due_date=day, status=ChequeStatus.PENDING)]
    cheques_cleared = [cheque_row(c) for c in Cheque.objects.filter(status=ChequeStatus.CLEARED, cleared_at=day)]

    income = summary['income']
    sales = income['services'] + income['products'] - income['discounts'] + income['tax']
    return {
        'date': day,
        'totals': {
            'sales': sales,                                   # فروش روز (سرویس + قطعه − تخفیف + مالیات)
            'services': income['services'],
            'products': income['products'],
            'discounts': income['discounts'],
            'tax': income['tax'],
            'cogs': summary['expense']['cogs'],
            'other_income': income['other'],
            'expenses': summary['expense']['manual'],
            'gross_profit': summary['gross_profit'],
            'profit': summary['profit'],
            'received': summary['cash']['received'],
            'received_by_method': summary['cash']['received_by_method'],
            'supplier_paid': summary['cash']['supplier_paid'],
            'purchases': summary['expense']['purchases'],
            # مانده‌ی فاکتورهایی که امروز تحویل شدند (بدهی تازه‌ی مشتریان)
            'new_debt': sum(r['balance'] for r in delivered + counter if r['balance'] > 0),
            'counter_sales': len(counter),
            'counter_amount': sum(r['total'] for r in counter),
            'admitted': len(admitted),
            'delivered': len(delivered),
        },
        'admitted': admitted,
        'delivered': delivered,
        'counter_sales': counter,
        'services': services,
        'service_rows': service_rows,
        'staff': sorted(({'name': n, **s} for n, s in staff.items()), key=lambda r: -r['revenue']),
        'products': products,
        'payments': payment_rows,
        'other_income': other_income,
        'expenses': expenses,
        'supplier_payments': supplier_payments,
        'purchases': purchases,
        'cheques_due': cheques_due,
        'cheques_cleared': cheques_cleared,
    }
