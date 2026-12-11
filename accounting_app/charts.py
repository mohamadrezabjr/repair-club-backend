"""
داده‌ی نمودارهای حسابداری (یک درخواست برای همه):
فروش روزانه، شلوغی روز هفته × ساعت، سن بدهی‌ها، چک‌های هفته‌های آینده،
درآمد و سود بر اساس مدل خودرو و دسته‌ی مشتری.
"""
from collections import defaultdict
from datetime import timedelta

from django.db.models import F, Sum, Value
from django.db.models.functions import Coalesce, TruncDate
from django.utils import timezone

from accounting_app.models import Cheque, Payment
from accounting_app.reports import SALE_EXPR, active_product_orders, active_service_orders, debtor_visits

# شنبه = ۰ … جمعه = ۶  (Python: دوشنبه = ۰)
WEEKDAYS_FA = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']
HOURS = list(range(7, 22))
AGING_BUCKETS = [(0, 30, '۰ تا ۳۰ روز'), (31, 60, '۳۱ تا ۶۰ روز'), (61, 90, '۶۱ تا ۹۰ روز'), (91, None, 'بیش از ۹۰ روز')]


def _persian_weekday(d):
    return (d.weekday() + 2) % 7


def daily_sales(date_from, date_to):
    from garage_app.models import Visit
    days = {}
    d = date_from
    while d <= date_to:
        days[d] = {'date': d, 'sales': 0, 'visits': 0, 'received': 0}
        d += timedelta(days=1)
    for row in (active_service_orders(date_from, date_to).annotate(day=TruncDate('created_at'))
                .values('day').annotate(t=Coalesce(Sum('price'), Value(0)))):
        if row['day'] in days:
            days[row['day']]['sales'] += row['t']
    for row in (active_product_orders(date_from, date_to).annotate(day=TruncDate('created_at'))
                .values('day').annotate(t=Coalesce(Sum(SALE_EXPR), Value(0)))):
        if row['day'] in days:
            days[row['day']]['sales'] += row['t']
    for row in (Visit.objects.filter(kind='service', created_at__date__gte=date_from, created_at__date__lte=date_to)
                .exclude(status='cancelled').annotate(day=TruncDate('created_at')).values('day')
                .annotate(n=Sum(Value(1)))):
        if row['day'] in days:
            days[row['day']]['visits'] += row['n']
    for row in (Payment.objects.filter(paid_at__gte=date_from, paid_at__lte=date_to)
                .values('paid_at').annotate(t=Sum('amount'))):
        if row['paid_at'] in days:
            days[row['paid_at']]['received'] += row['t']
    return list(days.values())


def busy_heatmap(days=90):
    """مراجعه‌ها بر اساس روز هفته × ساعت پذیرش (سوابق واردشده‌ی قدیمی حساب نمی‌شوند)."""
    from garage_app.models import Visit
    since = timezone.now() - timedelta(days=days)
    grid = [[0] * len(HOURS) for _ in range(7)]
    totals = [0] * 7
    for created in (Visit.objects.filter(kind='service', created_at__gte=since, is_imported=False)
                    .exclude(status='cancelled').values_list('created_at', flat=True)):
        local = timezone.localtime(created)
        wd = _persian_weekday(local.date())
        totals[wd] += 1
        h = min(max(local.hour, HOURS[0]), HOURS[-1])
        grid[wd][h - HOURS[0]] += 1
    return {'days': days, 'weekdays': WEEKDAYS_FA, 'hours': HOURS, 'grid': grid, 'weekday_totals': totals}


def debt_aging():
    today = timezone.localdate()
    buckets = [{'label': label, 'min': lo, 'max': hi, 'amount': 0, 'count': 0} for lo, hi, label in AGING_BUCKETS]
    for v in debtor_visits():
        if v.status != 'delivered':
            continue  # خودرو هنوز در تعمیرگاه است؛ بدهی قطعی نشده
        start = timezone.localtime(v.delivered_at).date() if v.delivered_at else timezone.localtime(v.created_at).date()
        age = (today - start).days
        for b in buckets:
            if age >= b['min'] and (b['max'] is None or age <= b['max']):
                b['amount'] += v.balance
                b['count'] += 1
                break
    return buckets


def cheque_weeks(weeks=12):
    """چک‌های در جریان در ۱۲ هفته‌ی آینده (هفته از شنبه) + سررسیدگذشته‌ها."""
    today = timezone.localdate()
    week_start = today - timedelta(days=_persian_weekday(today))
    rows = [{'start': week_start + timedelta(weeks=i), 'end': week_start + timedelta(weeks=i, days=6),
             'received': 0, 'issued': 0, 'received_count': 0, 'issued_count': 0} for i in range(weeks)]
    overdue = {'received': 0, 'issued': 0, 'received_count': 0, 'issued_count': 0}
    pending = Cheque.objects.filter(status='pending', due_date__lte=rows[-1]['end'])
    for c in pending:
        key = 'received' if c.direction == 'received' else 'issued'
        if c.due_date < today:
            overdue[key] += c.amount
            overdue[key + '_count'] += 1
            continue
        idx = (c.due_date - week_start).days // 7
        if 0 <= idx < weeks:
            rows[idx][key] += c.amount
            rows[idx][key + '_count'] += 1
    return {'weeks': rows, 'overdue': overdue}


def by_car_model(date_from, date_to, limit=8):
    from garage_app.views.visit import visit_queryset
    agg = defaultdict(lambda: {'revenue': 0, 'cost': 0, 'visits': 0})
    for v in visit_queryset().filter(created_at__date__gte=date_from, created_at__date__lte=date_to).exclude(status='cancelled'):
        m = v.car.model if v.car else None
        name = 'فروش مستقیم' if v.kind == 'counter' else (' '.join(filter(None, [m.make, m.model])) if m else 'مدل نامشخص')
        revenue = max(v.subtotal - (v.discount or 0), 0)
        agg[name]['revenue'] += revenue
        agg[name]['cost'] += sum(po.total_cost for po in v.product_orders.all())
        agg[name]['visits'] += 1
    rows = sorted(({'name': k, **val, 'profit': val['revenue'] - val['cost']} for k, val in agg.items()),
                  key=lambda r: -r['revenue'])
    if len(rows) > limit:
        rest = rows[limit:]
        rows = rows[:limit] + [{
            'name': 'سایر', 'revenue': sum(r['revenue'] for r in rest), 'cost': sum(r['cost'] for r in rest),
            'visits': sum(r['visits'] for r in rest), 'profit': sum(r['profit'] for r in rest),
        }]
    return rows


def by_customer_segment(date_from, date_to):
    from garage_app.views.customer import SEGMENT_LABEL, customer_rows, visit_money_rows
    seg_of = {r['id']: r['segment'] for r in customer_rows()}
    totals = defaultdict(lambda: {'revenue': 0, 'visits': 0})
    from django.db.models import Q
    for v in visit_money_rows(Q(created_at__date__gte=date_from, created_at__date__lte=date_to)):
        seg = seg_of.get(str(v['owner_id']), 'regular')
        totals[seg]['revenue'] += v['total']
        totals[seg]['visits'] += 1
    order = ['vip', 'loyal', 'regular', 'new', 'at_risk', 'lost']
    return [{'segment': s, 'label': SEGMENT_LABEL[s], **totals[s]} for s in order if totals[s]['visits']]


def chart_data(date_from, date_to):
    return {
        'date_from': date_from,
        'date_to': date_to,
        'daily': daily_sales(date_from, date_to),
        'heatmap': busy_heatmap(),
        'aging': debt_aging(),
        'cheques': cheque_weeks(),
        'by_model': by_car_model(date_from, date_to),
        'by_segment': by_customer_segment(date_from, date_to),
    }
