from django.conf import settings
from django.db import models
from django.utils import timezone

from accounting_app.models.transaction import PaymentMethod


class Payment(models.Model):
    """دریافتِ پول از مشتری بابت یک ویزیت (می‌تواند چندمرحله‌ای باشد)."""
    visit = models.ForeignKey(
        "garage_app.Visit",
        on_delete=models.CASCADE,
        related_name='payments',
        verbose_name="ویزیت",
    )
    amount = models.BigIntegerField(verbose_name="مبلغ (تومان)")
    method = models.CharField(
        choices=PaymentMethod.choices,
        max_length=20,
        default=PaymentMethod.CASH,
        verbose_name="روش پرداخت",
    )
    paid_at = models.DateField(default=timezone.localdate, verbose_name="تاریخ پرداخت")
    # اگر پرداخت با چک باشد، چک دریافتی مرتبط اینجا ثبت می‌شود
    cheque = models.OneToOneField(
        "accounting_app.Cheque",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='payment',
    )
    description = models.TextField(blank=True, null=True, verbose_name="توضیحات")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "پرداخت مشتری"
        verbose_name_plural = "پرداخت‌های مشتری"
        ordering = ['-paid_at', '-created_at']

    def __str__(self):
        return f"{self.amount:,} تومان — ویزیت #{self.visit_id}"


class CashClosing(models.Model):
    """بستن صندوق روزانه: نقدِ مورد انتظار در برابر نقدِ شمرده‌شده."""
    date = models.DateField(unique=True, verbose_name="تاریخ")
    expected_cash = models.BigIntegerField(verbose_name="نقد مورد انتظار")
    counted_cash = models.BigIntegerField(verbose_name="نقد شمرده‌شده")
    note = models.TextField(blank=True, null=True, verbose_name="یادداشت")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "بستن صندوق"
        verbose_name_plural = "بستن صندوق‌ها"
        ordering = ['-date']

    @property
    def difference(self):
        return self.counted_cash - self.expected_cash
