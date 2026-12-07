from decimal import Decimal

from rest_framework import serializers

from garage_app.models import Staff
from payroll_app.models import Loan, LoanRepayment, PayItem, PayrollSettings, PayRun, PayRunLine, StaffPayProfile


class PayrollSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollSettings
        exclude = ['id']
        read_only_fields = ['updated_at']


def _validate_rows(value, label):
    if value in (None, ''):
        return []
    if not isinstance(value, list):
        raise serializers.ValidationError(f'{label} باید فهرست باشد.')
    rows = []
    for r in value:
        if not isinstance(r, dict):
            raise serializers.ValidationError(f'ردیف نامعتبر در {label}.')
        title = str(r.get('title') or '').strip()
        try:
            amount = int(r.get('amount') or 0)
        except (TypeError, ValueError):
            raise serializers.ValidationError(f'مبلغ «{title}» عدد نیست.')
        if not title and not amount:
            continue
        if amount < 0:
            raise serializers.ValidationError(f'مبلغ «{title}» نمی‌تواند منفی باشد.')
        rows.append({'title': title or label, 'amount': amount})
    return rows


class StaffPayProfileSerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source='staff.__str__', read_only=True)
    role = serializers.CharField(source='staff.role.name', read_only=True, default=None)
    is_active = serializers.BooleanField(source='staff.is_active', read_only=True)
    commission_percent = serializers.IntegerField(source='staff.commission_percent', min_value=0, max_value=100, required=False)

    class Meta:
        model = StaffPayProfile
        fields = ['staff', 'staff_name', 'role', 'is_active', 'pay_type', 'base_salary', 'daily_wage',
                  'commission_percent', 'parts_commission_percent', 'allowances', 'fixed_deductions',
                  'insured', 'insurance_base', 'tax_exempt', 'bank_account', 'start_date', 'note', 'updated_at']
        read_only_fields = ['staff', 'updated_at']

    def validate_allowances(self, v):
        return _validate_rows(v, 'مزایا')

    def validate_fixed_deductions(self, v):
        return _validate_rows(v, 'کسر ثابت')

    def validate(self, attrs):
        for f in ('base_salary', 'daily_wage'):
            if attrs.get(f) is not None and attrs[f] < 0:
                raise serializers.ValidationError({f: 'نمی‌تواند منفی باشد.'})
        return attrs

    def update(self, instance, validated_data):
        staff_data = validated_data.pop('staff', None)
        if staff_data and 'commission_percent' in staff_data:
            instance.staff.commission_percent = staff_data['commission_percent']
            instance.staff.save(update_fields=['commission_percent'])
        return super().update(instance, validated_data)


class PayItemSerializer(serializers.ModelSerializer):
    kind_label = serializers.CharField(source='get_kind_display', read_only=True)
    staff_name = serializers.CharField(source='staff.__str__', read_only=True)
    run_title = serializers.CharField(source='run.title', read_only=True, default=None)
    settled = serializers.SerializerMethodField()

    class Meta:
        model = PayItem
        fields = ['id', 'staff', 'staff_name', 'kind', 'kind_label', 'amount', 'quantity', 'date', 'note',
                  'payment_method', 'run', 'run_title', 'settled', 'transaction', 'created_at']
        read_only_fields = ['run', 'transaction', 'created_at']

    def get_settled(self, obj):
        return bool(obj.run_id and obj.run.status != 'draft')

    def validate(self, attrs):
        kind = attrs.get('kind', getattr(self.instance, 'kind', None))
        amount = attrs.get('amount', getattr(self.instance, 'amount', None))
        quantity = attrs.get('quantity', getattr(self.instance, 'quantity', None))
        if kind in ('absence', 'workday'):
            if not quantity or quantity <= 0:
                raise serializers.ValidationError({'quantity': 'تعداد روز را وارد کنید.'})
        elif kind == 'overtime':
            if (not quantity or quantity <= 0) and (not amount or amount <= 0):
                raise serializers.ValidationError({'quantity': 'ساعت اضافه‌کار یا مبلغ آن را وارد کنید.'})
        elif not amount or amount <= 0:
            raise serializers.ValidationError({'amount': 'مبلغ را وارد کنید.'})
        if self.instance and self.instance.run_id and self.instance.run.status != 'draft':
            raise serializers.ValidationError('این مورد در فیش قطعی تسویه شده و قابل ویرایش نیست.')
        return attrs


class LoanRepaymentSerializer(serializers.ModelSerializer):
    run_title = serializers.CharField(source='run.title', read_only=True, default=None)

    class Meta:
        model = LoanRepayment
        fields = ['id', 'amount', 'date', 'note', 'run', 'run_title']


class LoanSerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source='staff.__str__', read_only=True)
    repaid = serializers.IntegerField(read_only=True)
    remaining = serializers.IntegerField(read_only=True)
    repayments = LoanRepaymentSerializer(many=True, read_only=True)

    class Meta:
        model = Loan
        fields = ['id', 'staff', 'staff_name', 'amount', 'installment', 'date', 'first_installment_date', 'note',
                  'payment_method', 'repaid', 'remaining', 'repayments', 'transaction', 'created_at']
        read_only_fields = ['transaction', 'created_at']

    def validate(self, attrs):
        amount = attrs.get('amount', getattr(self.instance, 'amount', 0))
        inst = attrs.get('installment', getattr(self.instance, 'installment', 0))
        if amount <= 0:
            raise serializers.ValidationError({'amount': 'مبلغ وام را وارد کنید.'})
        if inst <= 0 or inst > amount:
            raise serializers.ValidationError({'installment': 'قسط باید بیشتر از صفر و حداکثر برابر مبلغ وام باشد.'})
        if self.instance and 'amount' in attrs and attrs['amount'] < self.instance.repaid:
            raise serializers.ValidationError({'amount': 'مبلغ وام از مبلغ بازپرداخت‌شده کمتر است.'})
        return attrs


class PayRunLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayRunLine
        fields = ['id', 'staff', 'staff_name', 'breakdown', 'gross', 'deductions_total', 'net',
                  'paid', 'paid_at', 'payment_method']


class PayRunSerializer(serializers.ModelSerializer):
    lines = PayRunLineSerializer(many=True, read_only=True)
    status_label = serializers.CharField(source='get_status_display', read_only=True)
    totals = serializers.SerializerMethodField()
    staff_ids = serializers.ListField(child=serializers.IntegerField(), write_only=True, required=False)

    class Meta:
        model = PayRun
        fields = ['id', 'title', 'period_start', 'period_end', 'status', 'status_label', 'note',
                  'created_at', 'finalized_at', 'lines', 'totals', 'staff_ids']
        read_only_fields = ['status', 'created_at', 'finalized_at']

    def get_totals(self, obj):
        lines = list(obj.lines.all())
        return {
            'gross': sum(l.gross for l in lines),
            'deductions': sum(l.deductions_total for l in lines),
            'net': sum(l.net for l in lines),
            'paid': sum(l.net for l in lines if l.paid),
            'unpaid': sum(l.net for l in lines if not l.paid and l.net > 0),
            'staff_count': len(lines),
        }

    def validate(self, attrs):
        s = attrs.get('period_start', getattr(self.instance, 'period_start', None))
        e = attrs.get('period_end', getattr(self.instance, 'period_end', None))
        if s and e and s > e:
            raise serializers.ValidationError({'period_end': 'پایان دوره قبل از شروع است.'})
        return attrs
