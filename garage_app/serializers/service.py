from django.utils import timezone
from django.db import transaction
from rest_framework import serializers
from garage_app.models import Service, ServiceCategory, ServiceOrder, Staff
from garage_app.serializers.car import CarModelReadSerializer
from garage_app.serializers.staff import StaffReadSerializer
from inventory_app.serializers.product import ProductTypeSerializer


class ServiceCategorySerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=100)

    class Meta:
        model = ServiceCategory
        fields = ['id', 'name']


def resolve_service_category(data):
    """{id} ← دسته‌ی موجود، {name} ← دسته‌ی هم‌نام یا جدید، null/خالی ← بدون دسته."""
    from inventory_app.categories import get_or_create_by_name
    if not data:
        return None
    if data.get('id'):
        try:
            return ServiceCategory.objects.get(pk=data['id'])
        except ServiceCategory.DoesNotExist:
            raise serializers.ValidationError({'category': 'دسته‌ی سرویس پیدا نشد.'})
    return get_or_create_by_name(ServiceCategory, data.get('name'))


class ServiceWriteSerializer(serializers.ModelSerializer):
    """ Serializer for creating and updating services. """
    id = serializers.IntegerField(allow_null=True, required=False)
    title = serializers.CharField(max_length=100, required=False, allow_null=True)
    products_needed = ProductTypeSerializer(many=True, required=False, allow_null=True)
    category = ServiceCategorySerializer(required=False, allow_null=True)

    @transaction.atomic
    def get_or_create_service(self, validated_data):

        service_id = validated_data.get('id')
        if service_id:
            try:
                return Service.objects.get(id=service_id)
            except Service.DoesNotExist:
                raise serializers.ValidationError("Service does not exist")
                
        validated_data.pop('id', None)
        validated_data['category'] = resolve_service_category(validated_data.pop('category', None))
        products_needed_data = validated_data.pop('products_needed', None) or []
        products_needed_to_add = []

        for product_data in products_needed_data:
            products_needed_to_add.append(ProductTypeSerializer().get_or_create_product_type(product_data))
            
        service = Service.objects.create(**validated_data)
        if products_needed_to_add:
            service.products_needed.set(products_needed_to_add)
        return service

    def create(self, validated_data):
        validated_data.pop('id', None)
        return self.get_or_create_service(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop('id', None)
        if 'category' in validated_data:
            validated_data['category'] = resolve_service_category(validated_data.pop('category'))
        products_needed_data = validated_data.pop('products_needed', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if products_needed_data is not None:
            instance.products_needed.set([
                ProductTypeSerializer().get_or_create_product_type(p) for p in products_needed_data
            ])
        return instance

    class Meta:
        model = Service
        fields = '__all__'

class ServiceReadSerializer(serializers.ModelSerializer):
    """ Serializer for retrieving service information. """
    car_model = CarModelReadSerializer(read_only=True)
    products_needed = ProductTypeSerializer(read_only=True, many=True)
    category = ServiceCategorySerializer(read_only=True)
    # تعداد دفعات استفاده (فقط در فهرست سرویس‌ها)
    order_count = serializers.IntegerField(read_only=True)
    class Meta:
        model = Service
        fields = '__all__'

class ServiceOrderReadSerializer(serializers.ModelSerializer):
    service = ServiceReadSerializer(read_only=True)
    staff = StaffReadSerializer(many=True, read_only=True)
    class Meta:
        model = ServiceOrder
        fields = '__all__'

def stamp_service_status(order, new_status):
    """زمان شروع/پایان هر سرویس؛ برای «هر کار واقعاً چقدر طول می‌کشد»."""
    now = timezone.now()
    if new_status == 'in-progress':
        order.started_at = order.started_at or now
        order.finished_at = None
    elif new_status == 'done':
        order.finished_at = now
    else:
        order.started_at = None
        order.finished_at = None


class ServiceOrderWriteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(allow_null=True, required=False)
    service = ServiceWriteSerializer()
    staff = serializers.PrimaryKeyRelatedField(queryset=Staff.objects.all(), many=True, required=False, allow_null=True)

    def validate_price(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError('مبلغ نمی‌تواند منفی باشد.')
        return value

    @transaction.atomic
    def save_nested(self, validated_data):

        service_order_id = validated_data.get('id')
        staff_data = validated_data.pop('staff', [])
        if service_order_id:
            try:
                service_order = ServiceOrder.objects.get(id=service_order_id)
            except ServiceOrder.DoesNotExist:
                raise serializers.ValidationError("Service order does not exist")
        else:
            service_data = validated_data.pop('service')
            service = ServiceWriteSerializer().get_or_create_service(service_data)
            service_order = ServiceOrder(service=service, **validated_data)
            if service_order.status != 'pending':
                stamp_service_status(service_order, service_order.status)
            service_order.save()

        if staff_data:
            service_order.staff.set(staff_data)
        return service_order

    def create(self, validated_data):
        validated_data.pop('id', None)
        return self.save_nested(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        # سرویسِ پایه‌ی یک سفارش بعد از ثبت عوض نمی‌شود؛ فقط فیلدهای خود سفارش.
        validated_data.pop('id', None)
        validated_data.pop('service', None)
        staff_data = validated_data.pop('staff', None)
        new_status = validated_data.get('status', instance.status)
        if new_status != instance.status:
            stamp_service_status(instance, new_status)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if staff_data is not None:
            instance.staff.set(staff_data)
        return instance

    class Meta:
        model = ServiceOrder
        fields = '__all__'
