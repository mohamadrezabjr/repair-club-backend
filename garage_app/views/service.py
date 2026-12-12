from config.permissions import GaragePermission
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from django.db import transaction
from django.db.models import Count
from rest_framework.response import Response
from garage_app.models import Service, ServiceCategory, ServiceOrder
from config.drf import ReadSerializerResponseMixin
from garage_app.serializers.service import ServiceWriteSerializer, ServiceReadSerializer, ServiceOrderWriteSerializer, ServiceOrderReadSerializer, \
    ServiceCategorySerializer


class ServiceCategoryListCreateAPIView(generics.ListCreateAPIView):
    """دسته‌های سرویس. POST {name}: دسته‌ی هم‌نام دوباره ساخته نمی‌شود."""
    serializer_class = ServiceCategorySerializer
    permission_classes = [GaragePermission]

    def get_queryset(self):
        return ServiceCategory.objects.all().order_by('name')

    def create(self, request, *args, **kwargs):
        from inventory_app.categories import get_or_create_by_name
        obj = get_or_create_by_name(ServiceCategory, request.data.get('name'))
        if obj is None:
            return Response({'name': ['نام دسته خالی است.']}, status=400)
        return Response(ServiceCategorySerializer(obj).data, status=201)


class ServiceCategoryDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    """تغییر نام (نام دسته‌ی دیگر = ادغام)؛ حذف: سرویس‌ها بدون دسته می‌شوند."""
    serializer_class = ServiceCategorySerializer
    permission_classes = [GaragePermission]
    queryset = ServiceCategory.objects.all()

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        from inventory_app.categories import rename_or_merge
        try:
            result, merged = rename_or_merge(self.get_object(), request.data.get('name'), 'services')
        except ValueError as e:
            return Response({'name': [str(e)]}, status=400)
        return Response({**ServiceCategorySerializer(result).data, 'merged': merged})

class ServiceListCreateAPIView(ReadSerializerResponseMixin, generics.ListCreateAPIView):
    read_serializer_class = ServiceReadSerializer
    queryset = Service.objects.all().select_related('car_model', 'category').prefetch_related('products_needed') \
        .annotate(order_count=Count('serviceorder')).order_by('title')
    permission_classes = [GaragePermission]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ServiceWriteSerializer
        return ServiceReadSerializer

class ServiceRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, generics.RetrieveUpdateDestroyAPIView):
    read_serializer_class = ServiceReadSerializer
    queryset = Service.objects.all().select_related('car_model', 'category')
    permission_classes = [GaragePermission]

    def get_serializer_class(self):
        if self.request.method in ['PATCH', "PUT"]:
            return ServiceWriteSerializer
        return ServiceReadSerializer

class ServiceOrderListCreateAPIView(ReadSerializerResponseMixin, generics.ListCreateAPIView):
    read_serializer_class = ServiceOrderReadSerializer
    queryset = ServiceOrder.objects.all().select_related('service__car_model').prefetch_related('staff__role', 'service__products_needed')
    permission_classes = [GaragePermission]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ServiceOrderWriteSerializer
        return ServiceOrderReadSerializer

class ServiceOrderRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, generics.RetrieveUpdateDestroyAPIView):
    read_serializer_class = ServiceOrderReadSerializer
    queryset = ServiceOrder.objects.all().select_related('service__car_model').prefetch_related('staff__role', 'service__products_needed')
    permission_classes = [GaragePermission]

    def get_serializer_class(self):
        if self.request.method in ['PATCH', 'PUT']:
            return ServiceOrderWriteSerializer
        return ServiceOrderReadSerializer