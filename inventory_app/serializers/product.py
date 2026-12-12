from rest_framework import serializers
from inventory_app.models import Product, ProductType, ProductOrder, StockAdjustment
from django.db import transaction

class ProductTypeSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    class Meta:
        model = ProductType
        fields = '__all__'

    def get_or_create_product_type(self, validated_data):
        id = validated_data.get('id')
        if id:
            try:
                product_type = ProductType.objects.get(id=id)
                return product_type
            except ProductType.DoesNotExist:
                raise serializers.ValidationError(f"product_type with id {id} does not exist.")
        # دسته‌ی هم‌نام موجود دوباره ساخته نمی‌شود (ی/ک عربی و فاصله‌ها یکسان‌سازی می‌شوند)
        from inventory_app.categories import get_or_create_by_name
        return get_or_create_by_name(ProductType, validated_data.get('name'),
                                     description=validated_data.get('description'))
        
class ProductReadSerializer(serializers.ModelSerializer):
    product_type = ProductTypeSerializer(read_only=True)
    class Meta:
        model = Product
        fields = '__all__'

# ارقام فارسی/عربی → انگلیسی (ورود دستی بارکد با کیبورد فارسی)
_FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


class ProductWriteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    product_type = ProductTypeSerializer(required=False, allow_null=True)
    name = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    purchase_price = serializers.BigIntegerField(required=False, allow_null=True)
    selling_price = serializers.BigIntegerField(required=False, allow_null=True)
    stock = serializers.IntegerField(required=False, allow_null=True)
    # صریح تعریف شده تا بررسی یکتایی خودکار DRF (پیام انگلیسی) جای validate_barcode را نگیرد
    barcode = serializers.CharField(required=False, allow_blank=True, max_length=64)
    # علت تغییر موجودی هنگام ویرایش دستی (در کاردکس ثبت می‌شود)
    adjust_reason = serializers.CharField(required=False, allow_blank=True, write_only=True)
    adjust_note = serializers.CharField(required=False, allow_blank=True, write_only=True)

    class Meta:
        model = Product
        fields = '__all__'

    def validate_barcode(self, value):
        value = (value or '').strip().translate(_FA_DIGITS)
        if value:
            others = Product.objects.filter(barcode__iexact=value)
            if self.instance is not None:
                others = others.exclude(pk=self.instance.pk)
            other = others.first()
            if other is not None:
                raise serializers.ValidationError(f'این بارکد قبلاً به کالای «{other.name}» داده شده است.')
        return value

    @transaction.atomic
    def get_or_create_product(self, validated_data):
        id = validated_data.get('id')

        if id:
            try:
                product = Product.objects.select_for_update().get(id=id)
                return product
            except Product.DoesNotExist:
                raise serializers.ValidationError(f"product with id {id} does not exist.")

        product_type_data = validated_data.get('product_type')
        product_type_obj = None
        if product_type_data:
            product_type_obj = ProductTypeSerializer().get_or_create_product_type(product_type_data)

        validated_data['product_type'] = product_type_obj
        if not validated_data.get('name'):
            raise serializers.ValidationError({'name': 'نام کالا الزامی است.'})
        if validated_data.get('selling_price') is None:
            raise serializers.ValidationError({'selling_price': 'قیمت فروش کالا الزامی است.'})
        if validated_data.get('stock') is None:
            validated_data['stock'] = 0
        validated_data.pop('adjust_reason', None)
        validated_data.pop('adjust_note', None)
        return Product.objects.create(**validated_data)

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop('id', None)
        return self.get_or_create_product(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop('id', None)

        if 'product_type' in validated_data:
            product_type_data = validated_data.pop('product_type')
            if product_type_data:
                instance.product_type = ProductTypeSerializer().get_or_create_product_type(product_type_data)
            else:
                instance.product_type = None

        for attr in ('name', 'selling_price', 'purchase_price', 'description'):
            if attr in validated_data and validated_data[attr] is not None:
                setattr(instance, attr, validated_data[attr])
        for attr in ('code', 'location', 'barcode'):
            if attr in validated_data:
                setattr(instance, attr, (validated_data[attr] or '').strip())
        # حد سفارش را می‌توان خالی هم کرد (برگشت به آستانه‌ی پیش‌فرض)
        if 'reorder_level' in validated_data:
            instance.reorder_level = validated_data['reorder_level']

        instance.save()

        # تغییر دستی موجودی دیگر بی‌صدا بازنویسی نمی‌شود؛ به‌صورت اصلاحیه در کاردکس می‌آید.
        new_stock = validated_data.get('stock')
        if new_stock is not None and new_stock != instance.stock:
            from inventory_app.services import adjust_stock
            request = self.context.get('request')
            adjust_stock(
                instance,
                new_stock=new_stock,
                reason=validated_data.get('adjust_reason') or 'count',
                note=validated_data.get('adjust_note') or 'ویرایش کالا',
                user=getattr(request, 'user', None),
            )
            instance.refresh_from_db()
        return instance


class StockAdjustmentSerializer(serializers.ModelSerializer):
    reason_label = serializers.CharField(source='get_reason_display', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = StockAdjustment
        fields = ['id', 'product', 'product_name', 'delta', 'stock_after', 'reason', 'reason_label',
                  'note', 'created_by', 'created_by_name', 'created_at']
        read_only_fields = ['stock_after', 'created_by', 'created_at']

    def get_created_by_name(self, obj):
        u = obj.created_by
        if not u:
            return None
        prof = getattr(u, 'profile', None)
        name = ' '.join(filter(None, [getattr(prof, 'first_name', None), getattr(prof, 'last_name', None)]))
        return name or u.phone


class ProductOrderReadSerializer(serializers.ModelSerializer):
    product = ProductReadSerializer(read_only=True)
    total_price = serializers.BigIntegerField(read_only=True)
    class Meta:
        model = ProductOrder
        fields = '__all__'

class ProductOrderWriteSerializer(serializers.ModelSerializer):
    product = ProductWriteSerializer()

    class Meta:
        model = ProductOrder
        fields = '__all__'
        read_only_fields = ['unit_price', 'unit_purchase_price']

    def validate_quantity(self, value):
        if value is None or value <= 0:
            raise serializers.ValidationError('تعداد باید بزرگ‌تر از صفر باشد.')
        return value

    @transaction.atomic
    def create(self, validated_data):
        product_data = validated_data.get('product')
        quantity = validated_data.get('quantity')

        product = ProductWriteSerializer().get_or_create_product(product_data)

        if product.stock < quantity:
            raise serializers.ValidationError({'quantity': 'Not enough stock'})

        product.stock -= quantity
        product.save()

        validated_data['product'] = product
        validated_data['unit_price'] = product.selling_price
        validated_data['unit_purchase_price'] = product.purchase_price

        return super().create(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        # کالای یک سفارش بعد از ثبت عوض نمی‌شود؛ فقط تعداد.
        validated_data.pop('product', None)
        if instance.product is None or not instance.affects_stock:
            # سفارش بدون کالا یا سابقه‌ی قدیمی: فقط تعداد عوض می‌شود، انبار دست نمی‌خورد
            return super().update(instance, validated_data)
        product = Product.objects.select_for_update().get(pk=instance.product.pk)

        new_quantity = validated_data.get('quantity', instance.quantity)
        difference = new_quantity - instance.quantity

        if difference > product.stock:
            raise serializers.ValidationError({'quantity': 'Not enough stock'})

        product.stock -= difference
        product.save()

        return super().update(instance, validated_data)