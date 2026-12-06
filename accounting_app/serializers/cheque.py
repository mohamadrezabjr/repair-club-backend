from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from accounting_app.models import Cheque, ChequeDirection, ChequeStatus, Transaction, TransactionKind, PaymentMethod


class ChequeSerializer(serializers.ModelSerializer):
    is_overdue = serializers.BooleanField(read_only=True)
    visit = serializers.SerializerMethodField()
    direction_display = serializers.CharField(source='get_direction_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Cheque
        fields = '__all__'
        read_only_fields = ['transaction']

    def get_visit(self, obj):
        payment = getattr(obj, 'payment', None)
        return payment.visit_id if payment else None

    def validate_amount(self, value):
        if value <= 0:
            raise serializers.ValidationError("مبلغ باید بزرگ‌تر از صفر باشد.")
        return value

    def validate(self, attrs):
        status = attrs.get('status', getattr(self.instance, 'status', None))
        cleared_at = attrs.get('cleared_at', getattr(self.instance, 'cleared_at', None))
        # وقتی چک «پاس شده» می‌شود و تاریخ پاس شدن وارد نشده، امروز ثبت می‌شود.
        if status == ChequeStatus.CLEARED and not cleared_at:
            attrs['cleared_at'] = timezone.localdate()
        # اگر از حالت پاس‌شده خارج شد، تاریخ پاس شدن پاک می‌شود.
        elif status != ChequeStatus.CLEARED and cleared_at and 'status' in attrs:
            attrs['cleared_at'] = None
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        cheque = super().create(validated_data)
        sync_cheque_transaction(cheque)
        return cheque

    @transaction.atomic
    def update(self, instance, validated_data):
        cheque = super().update(instance, validated_data)
        sync_cheque_transaction(cheque)
        return cheque


def sync_cheque_transaction(cheque):
    """
    چکِ پاس‌شده‌ای که به پرداختِ یک ویزیت وصل نیست، یک تراکنش درآمد/هزینه می‌سازد
    (چک‌های ویزیت قبلاً به‌عنوان پرداخت ثبت شده‌اند و نباید دوبار حساب شوند).
    اگر چک از حالت پاس‌شده خارج شود، آن تراکنش حذف می‌شود.
    """
    linked_to_visit = getattr(cheque, 'payment', None) is not None
    should_have = cheque.status == ChequeStatus.CLEARED and not linked_to_visit

    if should_have and cheque.transaction is None:
        is_received = cheque.direction == ChequeDirection.RECEIVED
        cheque.transaction = Transaction.objects.create(
            kind=TransactionKind.INCOME if is_received else TransactionKind.EXPENSE,
            title=f'چک پاس‌شده{" — " + cheque.counterparty if cheque.counterparty else ""}',
            amount=cheque.amount,
            payment_method=PaymentMethod.CHEQUE,
            occurred_at=cheque.cleared_at or timezone.localdate(),
            description=f'خودکار از چک شماره‌ی {cheque.cheque_number or "—"}',
        )
        cheque.save(update_fields=['transaction'])
    elif not should_have and cheque.transaction is not None:
        tx = cheque.transaction
        cheque.transaction = None
        cheque.save(update_fields=['transaction'])
        tx.delete()
