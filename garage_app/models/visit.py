from django.db import models
from django.utils import timezone
from garage_app.models.car import Car
from garage_app.models.service import ServiceOrder
from garage_app.models.staff import Staff

class Visit(models.Model):
    VISIT_STATUS_CHOICES = [
        ('ready', "آماده تحویل"),
        ('queued', "در نوبت"),
        ('repairing', 'درحال تعمیر'),
        ('delivered', 'تحویل داده شده'),
        ('cancelled', 'لغو شده'),
    ]
    KIND_CHOICES = [
        ('service', 'پذیرش خودرو'),
        # فروش مستقیم کالای انبار (بدون خودرو)؛ مثل فروش یک ضدیخ به مشتری. از انبار کم می‌شود،
        # فاکتور و پرداخت و گزارش‌ها همان سازوکار ویزیت را دارند. درآمدهای غیرانباری در «ثبت تراکنش» می‌مانند.
        ('counter', 'فروش مستقیم'),
    ]
    kind = models.CharField(choices=KIND_CHOICES, max_length=10, default='service', db_index=True, verbose_name="نوع")
    car = models.ForeignKey(Car, on_delete=models.SET_NULL, null=True, related_name='visits')
    # مشتریِ فروش مستقیم (اختیاری؛ برای فروش نسیه لازم است). در پذیرش خودرو مشتری همان مالک خودرو است.
    customer = models.ForeignKey(
        "auth_app.User", on_delete=models.SET_NULL, null=True, blank=True, related_name='counter_visits',
        verbose_name="مشتری (فروش مستقیم)",
    )
    service_orders = models.ManyToManyField(ServiceOrder, blank=True, related_name='visits')
    product_orders = models.ManyToManyField("inventory_app.ProductOrder", blank=True, related_name='visits')
    status = models.CharField(choices=VISIT_STATUS_CHOICES, max_length=30, default='queued')
    staff = models.ManyToManyField(Staff, blank=True, related_name='visits', verbose_name="سرویس‌کاران")
    current_mileage = models.PositiveIntegerField(null=True, blank=True, verbose_name="کیلومتر فعلی")
    next_mileage = models.PositiveIntegerField(null=True, blank=True, verbose_name="کیلومتر بعدی")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    description = models.TextField(null=True, blank=True)

    # ── تاریخ‌های مهم ──
    delivered_at = models.DateTimeField(null=True, blank=True, verbose_name="زمان تحویل")
    # برای تابلوی تعمیرگاه و محاسبه‌ی زمان واقعی کارها
    started_at = models.DateTimeField(null=True, blank=True, verbose_name="شروع تعمیر")
    ready_at = models.DateTimeField(null=True, blank=True, verbose_name="آماده‌شدن")
    next_service_date = models.DateField(null=True, blank=True, verbose_name="تاریخ سرویس بعدی")

    # ── فاکتور ──
    discount = models.BigIntegerField(default=0, verbose_name="تخفیف (تومان)")
    tax_percent = models.PositiveSmallIntegerField(default=0, verbose_name="درصد مالیات")
    invoice_number = models.PositiveIntegerField(null=True, blank=True, unique=True, verbose_name="شماره فاکتور")

    # ── پیش‌فاکتور و تأیید مشتری ──
    APPROVAL_CHOICES = [
        ('none', 'بدون پیش‌فاکتور'),
        ('pending', 'در انتظار تأیید'),
        ('approved', 'تأیید شده'),
        ('rejected', 'رد شده'),
    ]
    approval_status = models.CharField(choices=APPROVAL_CHOICES, max_length=10, default='none')
    approved_at = models.DateTimeField(null=True, blank=True)

    # ── پذیرش (چک‌لیست) ──
    fuel_level = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="سطح سوخت (٪)")
    checklist = models.JSONField(default=dict, blank=True, verbose_name="چک‌لیست پذیرش")
    intake_notes = models.TextField(null=True, blank=True, verbose_name="یادداشت پذیرش")

    # سابقه‌ی قدیمی که بعداً وارد سیستم شده (روی موجودی انبار اثر نگذاشته، پیامک نفرستاده)
    is_imported = models.BooleanField(default=False, db_index=True, verbose_name="ورود سوابق قبلی")

    # ── محاسبات فاکتور (از داده‌های prefetch شده استفاده می‌کند) ──
    @property
    def services_total(self):
        return sum(so.price or 0 for so in self.service_orders.all())

    @property
    def products_total(self):
        return sum(po.total_price for po in self.product_orders.all())

    @property
    def subtotal(self):
        return self.services_total + self.products_total

    @property
    def tax_amount(self):
        taxable = max(self.subtotal - (self.discount or 0), 0)
        return taxable * (self.tax_percent or 0) // 100

    @property
    def total_amount(self):
        return max(self.subtotal - (self.discount or 0), 0) + self.tax_amount

    @property
    def paid_amount(self):
        # پرداخت با چکِ برگشتی یا باطل‌شده، پرداخت حساب نمی‌شود
        return sum(
            p.amount for p in self.payments.all()
            if not (p.cheque_id and p.cheque.status in ('bounced', 'cancelled'))
        )

    @property
    def balance(self):
        return self.total_amount - self.paid_amount

    @property
    def owner(self):
        """صاحب حساب این فاکتور: مالک خودرو، یا مشتریِ فروش مستقیم"""
        if self.car_id and self.car and self.car.owner_id:
            return self.car.owner
        return self.customer

    def assign_invoice_number(self):
        """شماره‌ی فاکتور ترتیبی؛ فقط یک‌بار تخصیص داده می‌شود."""
        if self.invoice_number:
            return self.invoice_number
        last = Visit.objects.select_for_update().exclude(invoice_number=None).order_by('-invoice_number').first()
        self.invoice_number = (last.invoice_number if last else 1000) + 1
        self.save(update_fields=['invoice_number'])
        return self.invoice_number

    @property
    def is_ready(self):
        """ Check if all services are done. """
        return not self.service_orders.exclude(status='done').exists()

def visit_photo_path(instance, filename):
    return f"visits/{instance.visit_id}/{filename}"


class VisitPhoto(models.Model):
    """عکس‌های پذیرش خودرو (خط و خش، داشبورد، ...)."""
    visit = models.ForeignKey(Visit, on_delete=models.CASCADE, related_name='photos')
    file = models.FileField(upload_to=visit_photo_path)
    caption = models.CharField(max_length=200, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
