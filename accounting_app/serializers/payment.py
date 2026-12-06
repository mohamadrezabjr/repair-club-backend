from django.db import transaction
from rest_framework import serializers

from accounting_app.models import CashClosing, Cheque, ChequeDirection, Payment, PaymentMethod


class PaymentSerializer(serializers.ModelSerializer):
    method_display = serializers.CharField(source='get_method_display', read_only=True)
    # برای پرداخت با چک: مشخصات چک دریافتی (فقط نوشتنی)
    cheque_number = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)
    bank_name = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)
    due_date = serializers.DateField(write_only=True, required=False, allow_null=True)

    class Meta:
        model = Payment
        fields = [
            'id', 'visit', 'amount', 'method', 'method_display', 'paid_at', 'description',
            'cheque', 'cheque_number', 'bank_name', 'due_date', 'created_at',
        ]
        read_only_fields = ['cheque', 'created_at']

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError('مبلغ باید بزرگ‌تر از صفر باشد.')
        return value

    def validate(self, attrs):
        visit = attrs.get('visit')
        if visit is not None:
            if visit.status == 'cancelled':
                raise serializers.ValidationError({'visit': 'برای ویزیت لغوشده نمی‌توان پرداخت ثبت کرد.'})
            from garage_app.views.visit import visit_queryset
            fresh = visit_queryset().get(pk=visit.pk)
            if attrs['amount'] > fresh.balance:
                raise serializers.ValidationError(
                    {'amount': f'مبلغ از مانده‌ی حساب ({fresh.balance:,} تومان) بیشتر است.'}
                )
        if attrs.get('method') == PaymentMethod.CHEQUE and not attrs.get('due_date'):
            raise serializers.ValidationError({'due_date': 'برای پرداخت با چک، تاریخ سررسید لازم است.'})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        cheque_number = validated_data.pop('cheque_number', None)
        bank_name = validated_data.pop('bank_name', None)
        due_date = validated_data.pop('due_date', None)

        if validated_data.get('method') == PaymentMethod.CHEQUE:
            visit = validated_data['visit']
            owner = visit.car.owner if visit.car else None
            counterparty = None
            if owner is not None:
                profile = getattr(owner, 'profile', None)
                full = ' '.join(filter(None, [getattr(profile, 'first_name', None), getattr(profile, 'last_name', None)]))
                counterparty = f'{full} ({owner.phone})' if full else owner.phone
            validated_data['cheque'] = Cheque.objects.create(
                direction=ChequeDirection.RECEIVED,
                amount=validated_data['amount'],
                cheque_number=cheque_number or None,
                bank_name=bank_name or None,
                counterparty=counterparty,
                issue_date=validated_data.get('paid_at'),
                due_date=due_date,
                description=f'بابت ویزیت #{visit.id}',
            )

        request = self.context.get('request')
        if request is not None and request.user.is_authenticated:
            validated_data['created_by'] = request.user
        return super().create(validated_data)


class CashClosingSerializer(serializers.ModelSerializer):
    difference = serializers.IntegerField(read_only=True)

    class Meta:
        model = CashClosing
        fields = ['id', 'date', 'expected_cash', 'counted_cash', 'difference', 'note', 'created_at']
        read_only_fields = ['expected_cash', 'created_at']
