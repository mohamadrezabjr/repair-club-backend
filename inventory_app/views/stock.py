from config.permissions import InventoryPermission, SupplierPaymentPermission
from rest_framework.generics import ListCreateAPIView, RetrieveDestroyAPIView
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from django.db import transaction
from config.drf import ReadSerializerResponseMixin
from datetime import timedelta

from django.db.models import Sum, Count, F, Value, IntegerField, OuterRef, Subquery, Q
from django.db.models.functions import Coalesce
from django.utils import timezone

from inventory_app.models import Product, ProductOrder, StockEntry
from inventory_app.serializers.stock import (
    StockEntryReadSerializer,
    StockEntryWriteSerializer,
)

LOW_STOCK_DEFAULT = 5


class StockEntryListCreateAPIView(ReadSerializerResponseMixin, ListCreateAPIView):
    read_serializer_class = StockEntryReadSerializer
    permission_classes = [InventoryPermission]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return StockEntryWriteSerializer
        return StockEntryReadSerializer

    def get_queryset(self):
        qs = StockEntry.objects.all().select_related('product')
        product = self.request.query_params.get('product')
        if product:
            qs = qs.filter(product_id=product)
        return qs


class StockEntryRetrieveDestroyAPIView(RetrieveDestroyAPIView):
    queryset = StockEntry.objects.all().select_related('product')
    serializer_class = StockEntryReadSerializer
    permission_classes = [InventoryPermission]

    @transaction.atomic
    def perform_destroy(self, instance):
        product = Product.objects.select_for_update().get(pk=instance.product.pk)
        product.stock = max(0, product.stock - instance.quantity)
        product.save(update_fields=['stock', 'updated_at'])
        instance.delete()


class InventoryReportAPIView(APIView):
    """
    گزارش کلی انبار: تعداد کالاها، مجموع واحدهای موجود، ارزش ریالی موجودی،
    و فهرست کالاهای رو به اتمام. ?threshold=<n>
    """
    permission_classes = [InventoryPermission]

    def get(self, request):
        try:
            threshold = int(request.query_params.get('threshold', LOW_STOCK_DEFAULT))
        except (TypeError, ValueError):
            threshold = LOW_STOCK_DEFAULT

        try:
            slow_days = max(7, int(request.query_params.get('slow_days', 90)))
        except (TypeError, ValueError):
            slow_days = 90

        products = Product.objects.all().annotate(
            effective_reorder=Coalesce(F('reorder_level'), Value(threshold)),
        )
        in_stock = products.filter(stock__gt=0)
        agg = in_stock.aggregate(
            total_units=Coalesce(Sum('stock'), Value(0)),
            total_value=Coalesce(
                Sum(F('stock') * F('selling_price'), output_field=IntegerField()),
                Value(0),
            ),
            purchase_value=Coalesce(
                Sum(F('stock') * F('purchase_price'), output_field=IntegerField()),
                Value(0),
            ),
        )
        missing_purchase = in_stock.filter(purchase_price__isnull=True).count()

        # آخرین خرید هر کالا (تأمین‌کننده و قیمت) برای «لیست خرید»
        last_entry = StockEntry.objects.filter(product=OuterRef('pk')).order_by('-created_at')
        low_qs = (
            # کالاهای «فقط سوابق» (در انبار نگه‌داری نمی‌شوند) در لیست خرید نمی‌آیند
            products.filter(stocked=True, stock__lte=F('effective_reorder'))
            .annotate(
                last_supplier=Subquery(last_entry.values('supplier')[:1]),
                last_supplier_id=Subquery(last_entry.values('supplier_ref')[:1]),
                last_purchase_at=Subquery(last_entry.values('created_at')[:1]),
            )
            .order_by('stock', 'name')
        )
        low_stock = []
        for p in low_qs:
            target = max(p.effective_reorder * 2, p.effective_reorder + 1)
            low_stock.append({
                'id': p.id, 'name': p.name, 'code': p.code, 'location': p.location,
                'stock': p.stock, 'selling_price': p.selling_price,
                'purchase_price': p.purchase_price, 'reorder_level': p.reorder_level,
                'suggested_qty': max(target - p.stock, 1),
                'last_supplier': p.last_supplier, 'last_supplier_id': p.last_supplier_id,
                'last_purchase_at': p.last_purchase_at,
            })
        out_of_stock = products.filter(stocked=True, stock__lte=0).count()

        # کالاهای کم‌گردش: موجودی دارند ولی در N روز اخیر فروش نرفته‌اند
        since = timezone.now() - timedelta(days=slow_days)
        last_sale = (
            ProductOrder.objects.filter(product=OuterRef('pk'), affects_stock=True)
            .exclude(visits__status='cancelled')
            .order_by('-created_at').values('created_at')[:1]
        )
        slow_qs = (
            in_stock.annotate(last_sale=Subquery(last_sale))
            .filter(Q(last_sale__lt=since) | Q(last_sale__isnull=True, created_at__lt=since))
        )
        slow_moving = []
        for p in slow_qs:
            unit = p.purchase_price if p.purchase_price is not None else p.selling_price
            slow_moving.append({
                'id': p.id, 'name': p.name, 'code': p.code, 'stock': p.stock,
                'last_sale': p.last_sale, 'tied_value': unit * p.stock,
            })
        slow_moving.sort(key=lambda r: -r['tied_value'])

        return Response({
            'product_count': products.count(),
            'total_units': agg['total_units'],
            'total_value': agg['total_value'],
            'purchase_value': agg['purchase_value'],
            'potential_margin': agg['total_value'] - agg['purchase_value'] if not missing_purchase else None,
            'missing_purchase_price_count': missing_purchase,
            'out_of_stock_count': out_of_stock,
            'low_stock_threshold': threshold,
            'low_stock': low_stock,
            'slow_days': slow_days,
            'slow_moving': slow_moving[:100],
            'slow_moving_count': len(slow_moving),
            'slow_moving_value': sum(r['tied_value'] for r in slow_moving),
        })


# ─── تأمین‌کنندگان ──────────────────────────────────────────────────────────
from django.db.models import OuterRef, Subquery  # noqa: E402
from rest_framework.generics import RetrieveUpdateDestroyAPIView, DestroyAPIView  # noqa: E402

from inventory_app.models import Supplier, SupplierPayment  # noqa: E402
from inventory_app.serializers.stock import SupplierPaymentSerializer, SupplierSerializer  # noqa: E402


def supplier_queryset():
    purchases = (
        StockEntry.objects.filter(supplier_ref=OuterRef('pk')).values('supplier_ref')
        .annotate(t=Sum(F('quantity') * F('unit_purchase_price'))).values('t')
    )
    paid = (
        SupplierPayment.objects.filter(supplier=OuterRef('pk')).values('supplier')
        .annotate(t=Sum('amount')).values('t')
    )
    return Supplier.objects.annotate(
        total_purchases=Coalesce(Subquery(purchases), Value(0)),
        total_paid=Coalesce(Subquery(paid), Value(0)),
    ).annotate(balance=F('total_purchases') - F('total_paid'))


class SupplierListCreateAPIView(ListCreateAPIView):
    serializer_class = SupplierSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        qs = supplier_queryset()
        name = self.request.query_params.get('name', '').strip()
        if name:
            qs = qs.filter(name__icontains=name)
        return qs


class SupplierDetailAPIView(RetrieveUpdateDestroyAPIView):
    serializer_class = SupplierSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        return supplier_queryset()


class SupplierPaymentListCreateAPIView(ListCreateAPIView):
    serializer_class = SupplierPaymentSerializer
    permission_classes = [SupplierPaymentPermission]

    def get_queryset(self):
        qs = SupplierPayment.objects.all()
        supplier = self.request.query_params.get('supplier')
        if supplier:
            qs = qs.filter(supplier_id=supplier)
        return qs


class SupplierPaymentDestroyAPIView(DestroyAPIView):
    serializer_class = SupplierPaymentSerializer
    permission_classes = [SupplierPaymentPermission]
    queryset = SupplierPayment.objects.all()
