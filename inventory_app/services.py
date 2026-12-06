"""منطق مشترک انبار: اصلاح موجودی با ثبت سابقه."""
from django.db import transaction
from rest_framework import serializers

from inventory_app.models import Product, StockAdjustment

REASON_KEYS = {k for k, _ in StockAdjustment.REASON_CHOICES}


@transaction.atomic
def adjust_stock(product, *, new_stock=None, delta=None, reason='count', note='', user=None):
    """
    موجودی کالا را به `new_stock` می‌رساند یا به اندازه‌ی `delta` تغییر می‌دهد و
    یک StockAdjustment ثبت می‌کند. اگر تغییری نباشد None برمی‌گرداند.
    """
    product = Product.objects.select_for_update().get(pk=product.pk)
    if new_stock is not None:
        delta = int(new_stock) - product.stock
    delta = int(delta or 0)
    if delta == 0:
        return None
    if product.stock + delta < 0:
        raise serializers.ValidationError({'delta': f'موجودی «{product.name}» نمی‌تواند منفی شود.'})
    if reason not in REASON_KEYS:
        reason = 'other'
    product.stock += delta
    product.save(update_fields=['stock', 'updated_at'])
    return StockAdjustment.objects.create(
        product=product,
        delta=delta,
        stock_after=product.stock,
        reason=reason,
        note=(note or '')[:255],
        created_by=user if (user and user.is_authenticated) else None,
    )
