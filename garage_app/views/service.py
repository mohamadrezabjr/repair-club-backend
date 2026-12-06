from config.permissions import GaragePermission
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated, IsAdminUser
from garage_app.models import Service, ServiceOrder
from config.drf import ReadSerializerResponseMixin
from garage_app.serializers.service import ServiceWriteSerializer, ServiceReadSerializer, ServiceOrderWriteSerializer, ServiceOrderReadSerializer

class ServiceListCreateAPIView(ReadSerializerResponseMixin, generics.ListCreateAPIView):
    read_serializer_class = ServiceReadSerializer
    queryset = Service.objects.all().select_related('car_model')
    permission_classes = [GaragePermission]

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return ServiceWriteSerializer
        return ServiceReadSerializer

class ServiceRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, generics.RetrieveUpdateDestroyAPIView):
    read_serializer_class = ServiceReadSerializer
    queryset = Service.objects.all().select_related('car_model')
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