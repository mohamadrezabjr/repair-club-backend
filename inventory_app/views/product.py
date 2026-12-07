import re
from config.permissions import InventoryOrderPermission, InventoryPermission
from rest_framework.generics import RetrieveUpdateDestroyAPIView, ListCreateAPIView
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from django.db import transaction
from django.db.models import Q
from config.drf import ReadSerializerResponseMixin
from inventory_app.models import Product, ProductType, ProductOrder
from inventory_app.serializers.product import ProductReadSerializer, ProductWriteSerializer, ProductTypeSerializer, \
    ProductOrderWriteSerializer, ProductOrderReadSerializer


class ProductListCreateAPIView(ReadSerializerResponseMixin, ListCreateAPIView):
    read_serializer_class = ProductReadSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        qs = Product.objects.all().select_related('product_type').order_by('name', 'id')
        barcode = (self.request.query_params.get('barcode') or '').strip()
        if barcode:
            # برچسب کالا: کد کالا، یا «RC-<شناسه>» برای کالاهای بدون کد
            m = re.fullmatch(r'RC-?(\d+)', barcode, re.IGNORECASE)
            return qs.filter(Q(code__iexact=barcode) | Q(pk=int(m.group(1)) if m else -1))
        q = (self.request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(code__icontains=q) | Q(location__icontains=q)
                | Q(product_type__name__icontains=q)
            )
        return qs

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ProductWriteSerializer
        return ProductReadSerializer

class ProductRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, RetrieveUpdateDestroyAPIView):
    read_serializer_class = ProductReadSerializer
    queryset = Product.objects.all().prefetch_related('product_type')
    permission_classes = [InventoryPermission]
    def get_serializer_class(self):
        if self.request.method in  ['PUT', 'PATCH']:
            return ProductWriteSerializer
        return ProductReadSerializer

class ProductTypeListCreateAPIView(ListCreateAPIView):
    serializer_class = ProductTypeSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        queryset = ProductType.objects.all()
        name = self.request.query_params.get('name', '').strip()
        qs = queryset.filter(name__icontains=name)
        return qs

class ProductTypeRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    queryset = ProductType.objects.all()
    serializer_class = ProductTypeSerializer
    permission_classes = [InventoryPermission]

class ProductOrderListCreateAPIView(ReadSerializerResponseMixin, ListCreateAPIView):
    read_serializer_class = ProductOrderReadSerializer
    queryset = ProductOrder.objects.all().select_related('product')
    permission_classes = [InventoryOrderPermission]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ProductOrderWriteSerializer
        return ProductOrderReadSerializer

class ProductOrderRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, RetrieveUpdateDestroyAPIView):
    read_serializer_class = ProductOrderReadSerializer
    queryset = ProductOrder.objects.all().select_related('product')
    permission_classes = [InventoryOrderPermission]

    def get_serializer_class(self):
        if self.request.method in ['PUT', 'PATCH']:
            return ProductOrderWriteSerializer
        return ProductOrderReadSerializer
        
    @transaction.atomic
    def perform_destroy(self, instance):
        if instance.product_id and instance.affects_stock:
            product = Product.objects.select_for_update().get(pk=instance.product_id)
            product.stock += instance.quantity
            product.save()
        instance.delete()
        return None