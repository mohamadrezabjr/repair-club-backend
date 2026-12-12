from django.db import models

class ProductType(models.Model):
    """دسته‌بندی کالا (مثلاً «فیلتر روغن»)؛ چند کالا زیر یک دسته."""
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, null=True)
    def __str__(self):
        return self.name

class Product(models.Model):
    name = models.CharField(max_length=100)
    # کد فنی / پارت‌نامبر کالا؛ برای جستجوی سریع
    code = models.CharField(max_length=60, blank=True, default='', db_index=True, verbose_name="کد کالا")
    # بارکد کارخانه‌ای روی بسته‌بندی (EAN/UPC/Code128…)؛ با اسکن دوربین یا بارکدخوان ثبت می‌شود.
    # خالی = ندارد؛ اگر پر باشد یکتاست تا هر اسکن دقیقاً به یک کالا برسد.
    barcode = models.CharField(max_length=64, blank=True, default='', db_index=True, verbose_name="بارکد")
    # محل نگهداری در انبار (قفسه / ردیف)
    location = models.CharField(max_length=60, blank=True, default='', verbose_name="محل نگهداری")
    description = models.TextField(blank=True, null=True)
    selling_price = models.BigIntegerField()
    purchase_price = models.BigIntegerField(blank=True, null=True)
    product_type = models.ForeignKey(ProductType, on_delete=models.SET_NULL, null=True, related_name='products')
    stock = models.IntegerField()
    # حد سفارش؛ اگر خالی باشد آستانه‌ی پیش‌فرض گزارش انبار استفاده می‌شود
    reorder_level = models.PositiveIntegerField(null=True, blank=True, verbose_name="حد سفارش")
    # False = فقط برای سوابق قبلی تعریف شده و در انبار نگه‌داری نمی‌شود: در «رو به اتمام / لیست خرید» نمی‌آید.
    # با اولین ورود موجودی (stock > 0) خودکار کالای انبار می‌شود.
    stocked = models.BooleanField(default=True, verbose_name="کالای انبار")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['barcode'], condition=~models.Q(barcode=''), name='uniq_product_barcode'),
        ]

    def save(self, *args, **kwargs):
        # کالایی که موجودی گرفت (ورود کالا، اصلاح، ویرایش) دیگر «فقط سوابق» نیست
        if self.stock and self.stock > 0 and not self.stocked:
            self.stocked = True
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and 'stocked' not in update_fields:
                kwargs['update_fields'] = [*update_fields, 'stocked']
        super().save(*args, **kwargs)

class ProductOrder(models.Model):
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True)
    # نام آزاد قطعه؛ برای سوابق قدیمی که کالای متناظر در انبار تعریف نشده
    title = models.CharField(max_length=150, blank=True, null=True)
    # سفارش‌های سوابق قدیمی از موجودی فعلی کم نشده‌اند و نباید برگشت بخورند
    affects_stock = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    quantity = models.IntegerField()
    # قیمت فروش واحد در لحظه‌ی ثبت سفارش؛ تا تغییر قیمت کالا در آینده
    # مبلغ فاکتورهای قبلی و گزارش‌های مالی را عوض نکند.
    unit_price = models.BigIntegerField(null=True, blank=True)
    # بهای خرید واحد در لحظه‌ی فروش؛ برای محاسبه‌ی بهای تمام‌شده و سود واقعی کالا
    unit_purchase_price = models.BigIntegerField(null=True, blank=True)

    @property
    def effective_unit_price(self):
        if self.unit_price is not None:
            return self.unit_price
        return self.product.selling_price if self.product else 0

    @property
    def total_cost(self):
        unit = self.unit_purchase_price
        if unit is None and self.product:
            unit = self.product.purchase_price
        return (unit or 0) * (self.quantity or 0)

    @property
    def total_price(self):
        return self.effective_unit_price * (self.quantity or 0)


class StockAdjustment(models.Model):
    """
    اصلاح موجودی با ذکر علت (انبارگردانی، خرابی، مفقودی، مرجوعی…).
    به‌جای بازنویسی بی‌صدای عدد موجودی، هر تغییر دستی اینجا ثبت می‌شود
    تا در کاردکس کالا دیده شود.
    """
    REASON_CHOICES = [
        ('count', 'انبارگردانی'),
        ('damaged', 'خراب / ضایعات'),
        ('lost', 'مفقودی'),
        ('returned', 'مرجوعی از مشتری'),
        ('supplier_return', 'برگشت به تأمین‌کننده'),
        ('internal', 'مصرف داخلی'),
        ('other', 'سایر'),
    ]
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='adjustments')
    delta = models.IntegerField(verbose_name="تغییر موجودی")
    stock_after = models.IntegerField(verbose_name="موجودی پس از اصلاح")
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default='count')
    note = models.CharField(max_length=255, blank=True, default='')
    created_by = models.ForeignKey('auth_app.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.product.name} {self.delta:+d}"
