from rest_framework import serializers
from django.db import transaction
from inventory_app.models import Product, StockEntry, Supplier, SupplierPayment
from inventory_app.serializers.product import ProductReadSerializer


class StockEntryReadSerializer(serializers.ModelSerializer):
    product = ProductReadSerializer(read_only=True)
    total_cost = serializers.IntegerField(read_only=True)

    class Meta:
        model = StockEntry
        fields = '__all__'


class StockEntryWriteSerializer(serializers.ModelSerializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    supplier_ref = serializers.PrimaryKeyRelatedField(queryset=Supplier.objects.all(), required=False, allow_null=True)
    # قیمت اختیاری است؛ اگر وارد نشود قیمت فعلی کالا حفظ می‌شود
    unit_selling_price = serializers.BigIntegerField(required=False, allow_null=True)
    unit_purchase_price = serializers.BigIntegerField(required=False, allow_null=True)
    class Meta:
        model = StockEntry
        fields = [
            'id',
            'product',
            'quantity',
            'unit_purchase_price',
            'unit_selling_price',
            'supplier',
            'supplier_ref',
            'description'
        ]

    def validate_quantity(self, value):
        if value <= 0:
            raise serializers.ValidationError("تعداد باید بزرگ‌تر از صفر باشد.")
        return value

    @transaction.atomic
    def create(self, validated_data):
        product = Product.objects.select_for_update().get(pk=validated_data['product'].pk)

        new_selling_price = validated_data.get('unit_selling_price')
        new_purchase_price = validated_data.get('unit_purchase_price')

        update_fields = ['stock', 'updated_at']

        if new_selling_price:
            product.selling_price = new_selling_price
            update_fields.append('selling_price')
        else:
            validated_data['unit_selling_price'] = product.selling_price

        if new_purchase_price:
            product.purchase_price = new_purchase_price
            update_fields.append('purchase_price')
        elif product.purchase_price is not None:
            validated_data['unit_purchase_price'] = product.purchase_price
        else:
            # کالا هنوز قیمت خرید ندارد؛ بدون آن هزینه‌ی خرید در حسابداری صفر ثبت می‌شد.
            raise serializers.ValidationError(
                {'unit_purchase_price': 'برای این کالا هنوز قیمت خرید ثبت نشده؛ قیمت خرید را وارد کنید.'}
            )

        if validated_data.get('supplier_ref') and not validated_data.get('supplier'):
            validated_data['supplier'] = validated_data['supplier_ref'].name
        entry = StockEntry.objects.create(**validated_data)
        product.stock += entry.quantity
        product.save(update_fields=update_fields)
        return entry


class SupplierSerializer(serializers.ModelSerializer):
    total_purchases = serializers.IntegerField(read_only=True)
    total_paid = serializers.IntegerField(read_only=True)
    balance = serializers.IntegerField(read_only=True)

    class Meta:
        model = Supplier
        fields = ['id', 'name', 'phone', 'description', 'is_active', 'created_at',
                  'total_purchases', 'total_paid', 'balance']


class SupplierPaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupplierPayment
        fields = '__all__'

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError('مبلغ باید بزرگ‌تر از صفر باشد.')
        return value
