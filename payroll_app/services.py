"""
محاسبه‌ی حقوق یک دوره برای هر سرویس‌کار.

قاعده‌ی رویدادها (مساعده، پاداش، …): هر رویدادی که تاریخش تا پایان دوره است و هنوز در
هیچ فیش قطعی‌ای تسویه نشده، در فیش این دوره می‌آید؛ با قطعی‌شدن فیش به آن گره می‌خورد.
"""
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from garage_app.models import ServiceOrder, Staff, Visit
from payroll_app.models import Loan, LoanRepayment, PayItem, PayrollSettings, PayRun, PayRunLine, StaffPayProfile

D = Decimal


def _int(x):
    return int(D(x).quantize(D('1'), rounding=ROUND_HALF_UP))


def _visit_discount_factor(visit):
    """سهم سرویس از تخفیف فاکتور: مبلغ × (۱ − تخفیف/جمع)."""
    subtotal = visit.subtotal
    if not visit.discount or subtotal <= 0:
        return D(1)
    return max(D(0), D(1) - D(visit.discount) / D(subtotal))


def commission_bases(start, end, cfg):
    """
    مبنای کمیسیون هر سرویس‌کار در دوره.
    خروجی: {staff_id: {'services': مبلغ, 'count': تعداد, 'parts': مبلغ}}
    """
    out = defaultdict(lambda: {'services': D(0), 'count': 0, 'parts': D(0)})

    if cfg.count_on == 'delivered':
        orders = ServiceOrder.objects.filter(
            visits__status='delivered', visits__delivered_at__date__gte=start, visits__delivered_at__date__lte=end,
        )
    else:
        orders = ServiceOrder.objects.filter(created_at__date__gte=start, created_at__date__lte=end) \
            .exclude(visits__status='cancelled')
    if cfg.only_done_services:
        orders = orders.filter(status='done')
    orders = orders.exclude(visits__is_imported=True).prefetch_related(
        'staff', 'visits__service_orders', 'visits__product_orders__product',
    ).distinct()

    for so in orders:
        staff = list(so.staff.all())
        if not staff:
            continue
        amount = D(so.price or 0)
        if cfg.commission_basis == 'after_discount':
            visit = next(iter(so.visits.all()), None)
            if visit:
                amount *= _visit_discount_factor(visit)
        share = amount / len(staff) if cfg.split_mode == 'equal' else amount
        for s in staff:
            out[s.id]['services'] += share
            out[s.id]['count'] += 1

    if cfg.parts_commission_enabled:
        if cfg.count_on == 'delivered':
            visits = Visit.objects.filter(status='delivered', delivered_at__date__gte=start, delivered_at__date__lte=end)
        else:
            visits = Visit.objects.filter(created_at__date__gte=start, created_at__date__lte=end).exclude(status='cancelled')
        visits = visits.filter(is_imported=False).prefetch_related('staff', 'product_orders__product')
        for v in visits:
            staff = list(v.staff.all())
            if not staff:
                continue
            base = D(0)
            for po in v.product_orders.all():
                sale = D(po.total_price)
                base += sale - D(po.total_cost) if cfg.parts_commission_basis == 'profit' else sale
            base = max(base, D(0))
            share = base / len(staff) if cfg.split_mode == 'equal' else base
            for s in staff:
                out[s.id]['parts'] += share
    return out


def _open_items(staff, end, run=None):
    q = Q(run__isnull=True, date__lte=end)
    if run is not None:
        q |= Q(run=run)
    return PayItem.objects.filter(q, staff=staff)


def _loan_installments(staff, end, run=None):
    rows = []
    loans = Loan.objects.filter(staff=staff).prefetch_related('repayments')
    for loan in loans:
        if (loan.first_installment_date or loan.date) > end:
            continue
        repaid_elsewhere = sum(r.amount for r in loan.repayments.all() if run is None or r.run_id != run.id)
        remaining = loan.amount - repaid_elsewhere
        if remaining <= 0:
            continue
        rows.append({'loan_id': loan.id, 'amount': min(loan.installment, remaining), 'remaining_after': remaining - min(loan.installment, remaining)})
    return rows


def compute_staff_pay(staff, start, end, cfg=None, bases=None, run=None):
    cfg = cfg or PayrollSettings.get()
    profile, _ = StaffPayProfile.objects.get_or_create(staff=staff)
    if bases is None:
        bases = commission_bases(start, end, cfg)
    b = bases.get(staff.id, {'services': D(0), 'count': 0, 'parts': D(0)})

    items = list(_open_items(staff, end, run))
    qty = defaultdict(D)
    amt = defaultdict(int)
    for it in items:
        qty[it.kind] += D(it.quantity or 0)
        amt[it.kind] += it.amount or 0

    earnings, deductions = [], []

    def add(lst, key, title, amount, detail=''):
        amount = _int(amount)
        if amount:
            lst.append({'key': key, 'title': title, 'amount': amount, 'detail': detail})

    wd = D(cfg.working_days_per_month or 30)
    absence_days = qty['absence']
    worked_days = None

    # ── پایه ──
    if profile.pay_type == 'monthly':
        add(earnings, 'base', 'حقوق پایه', profile.base_salary)
        daily_rate = D(profile.base_salary) / wd
        hourly = D(profile.base_salary) / D(cfg.monthly_hours or 220)
        if cfg.deduct_absence and absence_days:
            add(deductions, 'absence', 'کسر غیبت', daily_rate * absence_days, f'{absence_days.normalize()} روز')
        base_for_insurance = D(profile.base_salary)
    elif profile.pay_type == 'daily':
        worked_days = qty['workday'] if any(i.kind == 'workday' for i in items) else max(wd - absence_days, D(0))
        base_amount = D(profile.daily_wage) * worked_days
        add(earnings, 'base', 'دستمزد روزانه', base_amount, f'{worked_days.normalize()} روز × {profile.daily_wage:,}')
        hourly = D(profile.daily_wage) * wd / D(cfg.monthly_hours or 220)
        base_for_insurance = base_amount
    else:
        hourly = D(0)
        base_for_insurance = D(0)

    # ── مزایای ثابت ──
    allowance_total = D(0)
    for a in profile.allowances or []:
        try:
            v = D(str(a.get('amount') or 0))
        except Exception:
            continue
        allowance_total += v
        add(earnings, 'allowance', a.get('title') or 'مزایا', v)

    # ── کمیسیون ──
    services_commission = b['services'] * D(staff.commission_percent or 0) / 100
    add(earnings, 'commission', 'کمیسیون سرویس‌ها', services_commission,
        f"{b['count']} سرویس، مبنا {_int(b['services']):,} × {staff.commission_percent}٪")
    parts_commission = D(0)
    if cfg.parts_commission_enabled and profile.parts_commission_percent:
        parts_commission = b['parts'] * D(profile.parts_commission_percent) / 100
        add(earnings, 'parts_commission', 'کمیسیون قطعات', parts_commission,
            f"مبنا {_int(b['parts']):,} × {profile.parts_commission_percent.normalize()}٪")

    # ── اضافه‌کار، پاداش، سایر ──
    overtime_amount = D(0)
    for it in items:
        if it.kind == 'overtime':
            overtime_amount += D(it.amount) if it.amount else D(it.quantity or 0) * hourly * D(cfg.overtime_multiplier)
    add(earnings, 'overtime', 'اضافه‌کار', overtime_amount, f"{qty['overtime'].normalize()} ساعت" if qty['overtime'] else '')
    add(earnings, 'bonus', 'پاداش', amt['bonus'])
    add(earnings, 'other_income', 'سایر مزایا', amt['other_income'])

    gross = sum(e['amount'] for e in earnings)

    # ── کسورات ──
    insurance = 0
    if profile.insured:
        ins_base = D(profile.insurance_base) if profile.insurance_base else base_for_insurance + allowance_total
        if cfg.insurance_on_commission and not profile.insurance_base:
            ins_base += services_commission + parts_commission
        insurance = _int(ins_base * D(cfg.insurance_employee_percent) / 100)
        add(deductions, 'insurance', f'بیمه سهم کارگر ({cfg.insurance_employee_percent.normalize()}٪)', insurance)
    if cfg.tax_mode == 'percent' and not profile.tax_exempt:
        taxable = gross - insurance - cfg.tax_exempt_amount
        if taxable > 0:
            add(deductions, 'tax', f'مالیات ({cfg.tax_percent.normalize()}٪)', D(taxable) * D(cfg.tax_percent) / 100)
    for f in profile.fixed_deductions or []:
        try:
            add(deductions, 'fixed', f.get('title') or 'کسر ثابت', D(str(f.get('amount') or 0)))
        except Exception:
            continue
    add(deductions, 'advance', 'مساعده', amt['advance'])
    add(deductions, 'deduction', 'کسورات / جریمه', amt['deduction'])
    loans = _loan_installments(staff, end, run)
    for l in loans:
        add(deductions, 'loan', 'قسط وام', l['amount'], f"مانده پس از این قسط: {l['remaining_after']:,}")

    total_ded = sum(d['amount'] for d in deductions)
    net = gross - total_ded
    unit = cfg.rounding or 1
    if unit > 1 and net > 0 and net % unit:
        add(deductions, 'rounding', 'گرد کردن', net % unit)
        total_ded = sum(d['amount'] for d in deductions)
        net = gross - total_ded

    return {
        'staff_id': staff.id,
        'staff_name': str(staff),
        'pay_type': profile.pay_type,
        'earnings': earnings,
        'deductions': deductions,
        'gross': gross,
        'deductions_total': total_ded,
        'net': net,
        'info': {
            'services_count': b['count'],
            'commission_base': _int(b['services']),
            'parts_base': _int(b['parts']),
            'worked_days': float(worked_days) if worked_days is not None else None,
            'absence_days': float(absence_days),
            'overtime_hours': float(qty['overtime']),
            'item_ids': [i.id for i in items],
            'loans': loans,
            'bank_account': profile.bank_account,
        },
    }


def compute_all(start, end, staff_ids=None, run=None):
    cfg = PayrollSettings.get()
    bases = commission_bases(start, end, cfg)
    qs = Staff.objects.filter(is_active=True) if not staff_ids else Staff.objects.filter(id__in=staff_ids)
    return [compute_staff_pay(s, start, end, cfg, bases, run) for s in qs.order_by('first_name', 'last_name')]


@transaction.atomic
def build_run_lines(run, staff_ids=None):
    """خطوط فیش (پیش‌نویس) را از نو محاسبه و ذخیره می‌کند."""
    if staff_ids is None:
        staff_ids = list(run.lines.values_list('staff_id', flat=True)) or None
    run.lines.all().delete()
    for row in compute_all(run.period_start, run.period_end, staff_ids, run):
        PayRunLine.objects.create(
            run=run, staff_id=row['staff_id'], staff_name=row['staff_name'],
            breakdown={'earnings': row['earnings'], 'deductions': row['deductions'], 'info': row['info'],
                       'pay_type': row['pay_type']},
            gross=row['gross'], deductions_total=row['deductions_total'], net=row['net'],
        )


@transaction.atomic
def finalize_run(run):
    """قطعی‌کردن: محاسبه‌ی نهایی، گره‌زدن رویدادها و ثبت اقساط وام."""
    if run.status != 'draft':
        return run
    build_run_lines(run)
    for line in run.lines.all():
        info = line.breakdown.get('info', {})
        PayItem.objects.filter(id__in=info.get('item_ids', []), run__isnull=True).update(run=run)
        for l in info.get('loans', []):
            LoanRepayment.objects.create(loan_id=l['loan_id'], amount=l['amount'], date=run.period_end, run=run,
                                         note=f'قسط فیش «{run.title}»')
    run.status = 'finalized'
    run.finalized_at = timezone.now()
    run.save(update_fields=['status', 'finalized_at'])
    return run


@transaction.atomic
def reopen_run(run):
    """برگرداندن فیش قطعی به پیش‌نویس (فقط اگر هنوز هیچ پرداختی نشده)."""
    if run.lines.filter(paid=True).exists():
        raise ValueError('بخشی از این فیش پرداخت شده؛ ابتدا پرداخت‌ها را برگردانید.')
    run.items.update(run=None)
    run.loan_repayments.all().delete()
    run.status = 'draft'
    run.finalized_at = None
    run.save(update_fields=['status', 'finalized_at'])
    return run
