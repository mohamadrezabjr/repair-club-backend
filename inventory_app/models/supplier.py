from django.db import models
from django.utils import timezone


class Supplier(models.Model):
    """تأمین‌کننده‌ی کالا."""
    name = models.CharField(max_length=150, unique=True, verbose_name="نام")
    phone = models.CharField(max_length=20, blank=True, null=True, verbose_name="تلفن")
    description = models.TextField(blank=True, null=True, verbose_name="توضیحات")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "تأمین‌کننده"
        verbose_name_plural = "تأمین‌کنندگان"
        ordering = ['name']

    def __str__(self):
        return self.name


class SupplierPayment(models.Model):
    """پرداخت به تأمین‌کننده (تسویه‌ی بدهیِ خرید)."""
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name='payments')
    amount = models.BigIntegerField(verbose_name="مبلغ (تومان)")
    method = models.CharField(max_length=20, default='cash', verbose_name="روش پرداخت")
    paid_at = models.DateField(default=timezone.localdate, verbose_name="تاریخ")
    description = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "پرداخت به تأمین‌کننده"
        verbose_name_plural = "پرداخت‌ها به تأمین‌کنندگان"
        ordering = ['-paid_at', '-created_at']
