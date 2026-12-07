"""
حقوق و دستمزد کارکنان (سرویس‌کاران).

- PayrollSettings: تنظیمات کلی محاسبه (یک ردیف)
- StaffPayProfile: قرارداد هر نفر (ماهانه / روزمزد / فقط کمیسیون، مزایا، بیمه، …)
- PayItem: رویدادهای دوره (مساعده، پاداش، اضافه‌کار، غیبت، روز کارکرد، کسورات)
- Loan / LoanRepayment: وام و اقساط
- PayRun / PayRunLine: فیش حقوقی یک دوره با جزئیات ثابت‌شده (snapshot)
"""
from decimal import Decimal

from django.conf import settings
from django.db import models


class PayrollSettings(models.Model):
    COMMISSION_BASIS = [
        ('service_price', 'مبلغ کامل سرویس'),
        ('after_discount', 'مبلغ سرویس پس از کسر سهم تخفیف فاکتور'),
    ]
    COUNT_ON = [
        ('service_date', 'تاریخ ثبت سرویس'),
        ('delivered', 'تاریخ تحویل خودرو (فقط ویزیت‌های تحویل‌شده)'),
    ]
    SPLIT = [
        ('equal', 'تقسیم مساوی بین سرویس‌کاران آن سرویس'),
        ('full', 'هر سرویس‌کار کمیسیون کامل می‌گیرد'),
    ]
    PARTS_BASIS = [('profit', 'سود قطعه (فروش منهای خرید)'), ('sale', 'مبلغ فروش قطعه')]
    TAX_MODE = [('none', 'بدون مالیات'), ('percent', 'درصد ثابت مازاد بر معافیت')]
    ROUNDING = [(1, 'بدون گرد کردن'), (1000, 'هزار تومان'), (10000, 'ده هزار تومان'), (100000, 'صد هزار تومان')]

    commission_basis = models.CharField(max_length=20, choices=COMMISSION_BASIS, default='service_price')
    count_on = models.CharField(max_length=20, choices=COUNT_ON, default='service_date')
    split_mode = models.CharField(max_length=10, choices=SPLIT, default='equal')
    only_done_services = models.BooleanField(default=False, verbose_name="فقط سرویس‌های «انجام‌شده»")
    parts_commission_enabled = models.BooleanField(default=False)
    parts_commission_basis = models.CharField(max_length=10, choices=PARTS_BASIS, default='profit')

    working_days_per_month = models.PositiveSmallIntegerField(default=30)
    monthly_hours = models.PositiveSmallIntegerField(default=220, verbose_name="ساعت کار ماهانه (برای نرخ ساعتی)")
    overtime_multiplier = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal('1.40'))
    deduct_absence = models.BooleanField(default=True)

    insurance_employee_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('7'))
    insurance_on_commission = models.BooleanField(default=False)

    tax_mode = models.CharField(max_length=10, choices=TAX_MODE, default='none')
    tax_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('10'))
    tax_exempt_amount = models.BigIntegerField(default=0, verbose_name="سقف معافیت ماهانه")

    rounding = models.PositiveIntegerField(choices=ROUNDING, default=1000)
    record_in_accounting = models.BooleanField(default=True, verbose_name="ثبت پرداخت‌ها در هزینه‌های حسابداری")
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class StaffPayProfile(models.Model):
    PAY_TYPES = [
        ('monthly', 'حقوق ماهانه'),
        ('daily', 'روزمزد'),
        ('commission', 'فقط کمیسیون'),
    ]
    staff = models.OneToOneField('garage_app.Staff', on_delete=models.CASCADE, related_name='pay_profile')
    pay_type = models.CharField(max_length=12, choices=PAY_TYPES, default='commission')
    base_salary = models.BigIntegerField(default=0, verbose_name="حقوق پایه ماهانه")
    daily_wage = models.BigIntegerField(default=0, verbose_name="دستمزد روزانه")
    parts_commission_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal('0'))
    # [{"title": "حق مسکن", "amount": 900000}, ...]
    allowances = models.JSONField(default=list, blank=True)
    fixed_deductions = models.JSONField(default=list, blank=True)
    insured = models.BooleanField(default=False)
    insurance_base = models.BigIntegerField(null=True, blank=True, verbose_name="مبنای بیمه (خالی = حقوق + مزایا)")
    tax_exempt = models.BooleanField(default=False)
    bank_account = models.CharField(max_length=40, blank=True, default='', verbose_name="شماره کارت / شبا")
    start_date = models.DateField(null=True, blank=True)
    note = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)


class PayItem(models.Model):
    KINDS = [
        ('advance', 'مساعده'),
        ('bonus', 'پاداش'),
        ('overtime', 'اضافه‌کار (ساعت)'),
        ('absence', 'غیبت (روز)'),
        ('workday', 'روز کارکرد (روزمزد)'),
        ('deduction', 'کسورات / جریمه'),
        ('other_income', 'سایر مزایا'),
    ]
    # کدام نوع مقدار (ساعت/روز) دارد و کدام مبلغ
    QUANTITY_KINDS = {'overtime', 'absence', 'workday'}

    staff = models.ForeignKey('garage_app.Staff', on_delete=models.CASCADE, related_name='pay_items')
    kind = models.CharField(max_length=15, choices=KINDS)
    amount = models.BigIntegerField(null=True, blank=True)
    quantity = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True)
    date = models.DateField()
    note = models.CharField(max_length=255, blank=True, default='')
    payment_method = models.CharField(max_length=20, default='cash')
    transaction = models.OneToOneField(
        'accounting_app.Transaction', on_delete=models.SET_NULL, null=True, blank=True, related_name='pay_item'
    )
    run = models.ForeignKey('PayRun', on_delete=models.SET_NULL, null=True, blank=True, related_name='items')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']


class Loan(models.Model):
    staff = models.ForeignKey('garage_app.Staff', on_delete=models.CASCADE, related_name='loans')
    amount = models.BigIntegerField()
    installment = models.BigIntegerField(verbose_name="قسط ماهانه")
    date = models.DateField(verbose_name="تاریخ پرداخت وام")
    first_installment_date = models.DateField(null=True, blank=True, verbose_name="شروع کسر اقساط")
    note = models.CharField(max_length=255, blank=True, default='')
    payment_method = models.CharField(max_length=20, default='cash')
    transaction = models.OneToOneField(
        'accounting_app.Transaction', on_delete=models.SET_NULL, null=True, blank=True, related_name='loan'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']

    @property
    def repaid(self):
        return sum(r.amount for r in self.repayments.all())

    @property
    def remaining(self):
        return max(self.amount - self.repaid, 0)


class LoanRepayment(models.Model):
    loan = models.ForeignKey(Loan, on_delete=models.CASCADE, related_name='repayments')
    amount = models.BigIntegerField()
    date = models.DateField()
    run = models.ForeignKey('PayRun', on_delete=models.CASCADE, null=True, blank=True, related_name='loan_repayments')
    note = models.CharField(max_length=255, blank=True, default='')


class PayRun(models.Model):
    STATUS = [('draft', 'پیش‌نویس'), ('finalized', 'قطعی'), ('paid', 'پرداخت‌شده')]
    title = models.CharField(max_length=60)
    period_start = models.DateField()
    period_end = models.DateField()
    status = models.CharField(max_length=10, choices=STATUS, default='draft')
    note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    finalized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-period_start', '-id']


class PayRunLine(models.Model):
    run = models.ForeignKey(PayRun, on_delete=models.CASCADE, related_name='lines')
    staff = models.ForeignKey('garage_app.Staff', on_delete=models.PROTECT, related_name='pay_lines')
    staff_name = models.CharField(max_length=110)
    # {"earnings": [{key,title,amount,detail}], "deductions": [...], "info": {...}}
    breakdown = models.JSONField(default=dict)
    gross = models.BigIntegerField(default=0)
    deductions_total = models.BigIntegerField(default=0)
    net = models.BigIntegerField(default=0)
    paid = models.BooleanField(default=False)
    paid_at = models.DateField(null=True, blank=True)
    payment_method = models.CharField(max_length=20, blank=True, default='')
    transaction = models.OneToOneField(
        'accounting_app.Transaction', on_delete=models.SET_NULL, null=True, blank=True, related_name='pay_line'
    )

    class Meta:
        ordering = ['staff_name']
        constraints = [models.UniqueConstraint(fields=['run', 'staff'], name='unique_staff_per_payrun')]
