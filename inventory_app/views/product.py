import re
from config.permissions import InventoryOrderPermission, InventoryPermission
from rest_framework.generics import RetrieveUpdateDestroyAPIView, ListCreateAPIView
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from django.db import transaction
from django.db.models import Q
from config.drf import ReadSerializerResponseMixin
from inventory_app.models import Product, ProductType, ProductOrder
from inventory_app.serializers.product import ProductReadSerializer, ProductWriteSerializer, ProductTypeSerializer, \
    ProductOrderWriteSerializer, ProductOrderReadSerializer


def barcode_variants(code):
    """EAN-13 با صفر اول همان UPC-A است (و برعکس)؛ هر دو شکل جستجو می‌شوند."""
    out = {code}
    if re.fullmatch(r'0\d{12}', code):
        out.add(code[1:])
    if re.fullmatch(r'\d{12}', code):
        out.add('0' + code)
    return out


def find_by_barcode(code, qs=None):
    """
    کالای یک اسکن، به ترتیب: بارکد کارخانه‌ای ← کد کالا ← برچسب «RC-<شناسه>» که برنامه چاپ می‌کند.
    """
    qs = Product.objects.all() if qs is None else qs
    code = (code or '').strip()
    if not code:
        return []
    variants = barcode_variants(code)
    q_barcode = Q()
    q_code = Q()
    for v in variants:
        q_barcode |= Q(barcode__iexact=v)
        q_code |= Q(code__iexact=v)
    for q in (q_barcode, q_code):
        found = list(qs.filter(q))
        if found:
            return found
    m = re.fullmatch(r'RC-?(\d+)', code, re.IGNORECASE)
    return list(qs.filter(pk=int(m.group(1)))) if m else []


class ProductListCreateAPIView(ReadSerializerResponseMixin, ListCreateAPIView):
    read_serializer_class = ProductReadSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        qs = Product.objects.all().select_related('product_type').order_by('name', 'id')
        barcode = (self.request.query_params.get('barcode') or '').strip()
        if barcode:
            return qs.filter(pk__in=[p.pk for p in find_by_barcode(barcode, qs)])
        q = (self.request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(code__icontains=q) | Q(barcode__icontains=q) | Q(location__icontains=q)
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
        queryset = ProductType.objects.all().order_by('name')
        name = self.request.query_params.get('name', '').strip()
        qs = queryset.filter(name__icontains=name)
        return qs

    def create(self, request, *args, **kwargs):
        # دسته‌ی هم‌نام دوباره ساخته نمی‌شود
        from inventory_app.categories import get_or_create_by_name
        obj = get_or_create_by_name(ProductType, request.data.get('name'), description=request.data.get('description'))
        if obj is None:
            return Response({'name': ['نام دسته خالی است.']}, status=400)
        return Response(ProductTypeSerializer(obj).data, status=201)

class ProductTypeRetrieveUpdateDestroyAPIView(RetrieveUpdateDestroyAPIView):
    """تغییر نام دسته؛ اگر نام دسته‌ی دیگری باشد، دو دسته ادغام می‌شوند. حذف: کالاها بدون دسته می‌شوند."""
    queryset = ProductType.objects.all()
    serializer_class = ProductTypeSerializer
    permission_classes = [InventoryPermission]

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        from inventory_app.categories import find_by_name, rename_or_merge
        obj = self.get_object()
        if 'name' not in request.data:
            return super().update(request, *args, **kwargs)
        target = find_by_name(ProductType, request.data.get('name'), exclude_pk=obj.pk)
        if target is not None:
            # سرویس‌هایی که به این دسته نیاز داشتند، به دسته‌ی ادغام‌شده نیاز پیدا می‌کنند
            for svc in obj.services.all():
                svc.products_needed.add(target)
        try:
            result, merged = rename_or_merge(obj, request.data.get('name'), 'products')
        except ValueError as e:
            return Response({'name': [str(e)]}, status=400)
        if 'description' in request.data and not merged:
            result.description = request.data.get('description') or None
            result.save(update_fields=['description'])
        return Response({**ProductTypeSerializer(result).data, 'merged': merged})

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

class ProductSetCategoryAPIView(APIView):
    """
    POST inventory/products/set-category/
    {"product_ids": [1, 2], "category": {"id": 3} | {"name": "فیلتر روغن"} | null}
    چند کالا را یک‌جا به یک دسته می‌برد (نام = دسته‌ی هم‌نام یا جدید؛ null = بدون دسته).
    """
    permission_classes = [InventoryPermission]

    @transaction.atomic
    def post(self, request):
        from inventory_app.categories import get_or_create_by_name
        ids = request.data.get('product_ids')
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) for i in ids):
            return Response({'product_ids': ['دست‌کم یک کالا انتخاب کنید.']}, status=400)
        ref = request.data.get('category')
        if ref is None:
            category = None
        elif isinstance(ref, dict) and ref.get('id'):
            category = ProductType.objects.filter(pk=ref['id']).first()
            if category is None:
                return Response({'category': ['دسته پیدا نشد.']}, status=400)
        elif isinstance(ref, dict) and str(ref.get('name') or '').strip():
            category = get_or_create_by_name(ProductType, ref['name'])
        else:
            return Response({'category': ['دسته نامعتبر است.']}, status=400)
        updated = Product.objects.filter(pk__in=ids).update(product_type=category)
        return Response({
            'updated': updated,
            'category': ProductTypeSerializer(category).data if category else None,
        })
