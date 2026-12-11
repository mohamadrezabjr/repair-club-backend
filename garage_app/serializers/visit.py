from rest_framework import serializers
from django.db import transaction
from django.utils import timezone
from garage_app.models import Visit, Staff
from inventory_app.models import Product
from garage_app.serializers.car import CarReadSerializer, CarWriteSerializer
from garage_app.serializers.service import ServiceOrderReadSerializer, ServiceOrderWriteSerializer
from garage_app.serializers.staff import StaffReadSerializer
from inventory_app.serializers.product import ProductOrderReadSerializer, ProductOrderWriteSerializer

INACTIVE_VISIT_STATUSES = ('delivered', 'cancelled')


def sync_car_from_visit(visit):
    """تاریخ آخرین مراجعه و کیلومتر خودرو را از روی ویزیت به‌روز می‌کند."""
    car = visit.car
    if car is None:
        return
    update_fields = []
    if car.last_visit_date is None or visit.created_at > car.last_visit_date:
        car.last_visit_date = visit.created_at
        update_fields.append('last_visit_date')
    if visit.current_mileage and (car.last_mileage or 0) < visit.current_mileage:
        car.last_mileage = visit.current_mileage
        update_fields.append('last_mileage')
    if update_fields:
        car.save(update_fields=update_fields)


def stamp_visit_status(visit, old_status, new_status):
    """زمان شروع تعمیر / آماده‌شدن / تحویل را با تغییر وضعیت ثبت می‌کند (برای تابلوی تعمیرگاه)."""
    now = timezone.now()
    if new_status == 'queued':
        visit.started_at = None
        visit.ready_at = None
    elif new_status == 'repairing':
        visit.started_at = visit.started_at or now
        visit.ready_at = None
    elif new_status == 'ready':
        visit.started_at = visit.started_at or visit.created_at
        visit.ready_at = now
    elif new_status == 'delivered':
        visit.started_at = visit.started_at or visit.created_at
        visit.ready_at = visit.ready_at or now
        visit.delivered_at = now
    if old_status == 'delivered' and new_status != 'delivered':
        visit.delivered_at = None


def restock_visit_products(visit, direction):
    """
    direction=+1: برگرداندن کالاهای ویزیت به انبار (لغو ویزیت)
    direction=-1: کسر دوباره از انبار (برگشت از حالت لغو)
    """
    for order in visit.product_orders.all():
        if not order.product_id or not order.affects_stock:
            continue
        product = Product.objects.select_for_update().get(pk=order.product_id)
        if direction < 0 and product.stock < order.quantity:
            raise serializers.ValidationError(
                {'status': f'موجودی «{product.name}» برای فعال‌کردن دوباره‌ی ویزیت کافی نیست.'}
            )
        product.stock += direction * order.quantity
        product.save(update_fields=['stock', 'updated_at'])


class VisitWriteSerializer(serializers.ModelSerializer):
    service_orders = ServiceOrderWriteSerializer(many=True, allow_null=True, required=False)
    product_orders = ProductOrderWriteSerializer(many=True, allow_null=True, required=False)
    car = CarWriteSerializer()
    staff = serializers.PrimaryKeyRelatedField(queryset=Staff.objects.all(), many=True, required=False, allow_null=True)

    class Meta:
        model = Visit
        fields = '__all__'
        read_only_fields = ['invoice_number', 'delivered_at', 'approved_at']

    def validate_discount(self, value):
        if value is not None and value < 0:
            raise serializers.ValidationError('تخفیف نمی‌تواند منفی باشد.')
        return value

    def validate_tax_percent(self, value):
        if value is not None and value > 100:
            raise serializers.ValidationError('درصد مالیات حداکثر ۱۰۰ است.')
        return value

    def validate_fuel_level(self, value):
        if value is not None and value > 100:
            raise serializers.ValidationError('سطح سوخت بین ۰ تا ۱۰۰ است.')
        return value

    def validate_checklist(self, value):
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError('چک‌لیست باید یک شیء کلید/مقدار باشد.')
        return value
        
    @transaction.atomic
    def create(self, validated_data):
        service_orders_data = validated_data.pop('service_orders', [])
        product_orders_data = validated_data.pop('product_orders', [])
        staff_data = validated_data.pop('staff', [])

        car_data = validated_data.pop('car')
        car_obj = CarWriteSerializer().get_or_create_car(car_data)
        
        if car_obj.is_in_garage():
            raise serializers.ValidationError({'car': 'Car is in garage.'})

        visit = Visit(car=car_obj, **validated_data)
        if visit.status != 'queued':
            stamp_visit_status(visit, 'queued', visit.status)
        visit.save()
        
        service_orders_to_add = []
        product_orders_to_add = []
        
        for service_order_data in service_orders_data:
            service_order = ServiceOrderWriteSerializer().save_nested(service_order_data)
            service_orders_to_add.append(service_order)
            
        for product_order_data in product_orders_data:
            serializer = ProductOrderWriteSerializer(data=product_order_data)   
            serializer.is_valid(raise_exception=True)
            product_order = serializer.save()
            product_orders_to_add.append(product_order)
            
        if service_orders_to_add:
            visit.service_orders.set(service_orders_to_add)
        if product_orders_to_add:
            visit.product_orders.set(product_orders_to_add)
        if staff_data:
            visit.staff.set(staff_data)

        sync_car_from_visit(visit)

        from notifications_app.events import notify_visit_checked_in
        notify_visit_checked_in(visit)
        return visit

    @transaction.atomic
    def update(self, instance, validated_data):
        # خودرو و سفارش‌ها از این مسیر عوض نمی‌شوند (برای سفارش‌ها endpoint جدا داریم).
        validated_data.pop('car', None)
        validated_data.pop('service_orders', None)
        validated_data.pop('product_orders', None)
        staff_data = validated_data.pop('staff', None)

        old_status = instance.status
        new_status = validated_data.get('status', old_status)

        if old_status != new_status:
            if new_status == 'cancelled':
                restock_visit_products(instance, +1)
            elif old_status == 'cancelled':
                restock_visit_products(instance, -1)

            reactivating = old_status in INACTIVE_VISIT_STATUSES and new_status not in INACTIVE_VISIT_STATUSES
            if reactivating and instance.car_id and Visit.objects.filter(car_id=instance.car_id).exclude(
                pk=instance.pk).exclude(status__in=INACTIVE_VISIT_STATUSES).exists():
                raise serializers.ValidationError({'status': 'این خودرو ویزیت فعال دیگری دارد.'})

        if old_status != new_status:
            stamp_visit_status(instance, old_status, new_status)

        new_approval = validated_data.get('approval_status')
        if new_approval and new_approval != instance.approval_status:
            instance.approved_at = timezone.now() if new_approval == 'approved' else None

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        if staff_data is not None:
            instance.staff.set(staff_data)

        if new_status == 'delivered':
            instance.assign_invoice_number()

        sync_car_from_visit(instance)

        if old_status != new_status:
            from notifications_app.events import notify_visit_status_changed
            notify_visit_status_changed(instance, old_status, new_status)
        return instance


class VisitPaymentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    amount = serializers.IntegerField()
    method = serializers.CharField()
    method_display = serializers.CharField(source='get_method_display')
    paid_at = serializers.DateField()
    description = serializers.CharField(allow_null=True)
    cheque = serializers.IntegerField(source='cheque_id', allow_null=True)


class VisitReadSerializer(serializers.ModelSerializer):
    car = CarReadSerializer(read_only=True)
    service_orders = ServiceOrderReadSerializer(many=True, read_only=True)
    product_orders = ProductOrderReadSerializer(many=True, read_only=True)
    staff = StaffReadSerializer(many=True, read_only=True)
    payments = VisitPaymentSerializer(many=True, read_only=True)
    photos = serializers.SerializerMethodField()
    # مشتریِ فروش مستقیم (در پذیرش خودرو مشتری مالک خودرو است)
    customer = serializers.SerializerMethodField()

    def get_customer(self, obj):
        u = obj.customer
        if u is None:
            return None
        p = getattr(u, 'profile', None)
        return {'id': str(u.id), 'phone': u.phone,
                'name': ' '.join(filter(None, [getattr(p, 'first_name', None), getattr(p, 'last_name', None)])) or None}

    # ── جمع‌های فاکتور ──
    services_total = serializers.IntegerField(read_only=True)
    products_total = serializers.IntegerField(read_only=True)
    subtotal = serializers.IntegerField(read_only=True)
    tax_amount = serializers.IntegerField(read_only=True)
    total_amount = serializers.IntegerField(read_only=True)
    paid_amount = serializers.IntegerField(read_only=True)
    balance = serializers.IntegerField(read_only=True)

    def get_photos(self, obj):
        request = self.context.get('request')
        out = []
        for p in obj.photos.all():
            url = p.file.url if p.file else None
            if url and request is not None:
                url = request.build_absolute_uri(url)
            out.append({'id': p.id, 'url': url, 'caption': p.caption, 'created_at': p.created_at})
        return out

    class Meta:
        model = Visit
        fields = '__all__'

class VisitAddOrdersSerializer(serializers.Serializer):
    service_orders = ServiceOrderWriteSerializer(many=True, required=False)
    product_orders = ProductOrderWriteSerializer(many=True, required=False)
    staff = serializers.PrimaryKeyRelatedField(queryset=Staff.objects.all(), many=True, required=False, allow_null=True)

    def create(self, validated_data):
        visit_id = validated_data.get('visit_id')
        try:
            with transaction.atomic():
                visit = Visit.objects.get(id=visit_id)
                if visit.status in ('cancelled', 'delivered'):
                    raise serializers.ValidationError('به ویزیت لغوشده یا تحویل‌شده نمی‌توان سفارش اضافه کرد.')
                service_orders = validated_data.get('service_orders', [])
                service_orders_to_add = []

                for service_order in service_orders:
                    service_order_obj = ServiceOrderWriteSerializer().save_nested(service_order)
                    service_orders_to_add.append(service_order_obj)

                visit.service_orders.add(*service_orders_to_add)

                product_orders = validated_data.get('product_orders', [])
                product_orders_to_add = []
        
                for product_order in product_orders:
                    serializer = ProductOrderWriteSerializer(data=product_order)
                    serializer.is_valid(raise_exception=True)
                    product_order_obj = serializer.save()
                    product_orders_to_add.append(product_order_obj)
        
                visit.product_orders.add(*product_orders_to_add)

                staff_data = validated_data.get('staff', [])
                if staff_data:
                    visit.staff.add(*staff_data)
        except Visit.DoesNotExist:
            raise serializers.ValidationError("Visit not found")
        return visit
