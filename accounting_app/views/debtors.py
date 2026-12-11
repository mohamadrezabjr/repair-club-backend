"""
بدهکاران به تفکیک مشتری.

هر مشتری یک ردیف با جمع بدهی؛ داخلش ویزیت‌های تسویه‌نشده با ریز خدمات و قطعات.
بدهی فقط از ویزیت‌های تحویل‌شده حساب می‌شود (همان قاعده‌ی فهرست مشتریان)؛ خودرویی که هنوز در
تعمیرگاه است جدا نشان داده می‌شود و در جمع بدهی نمی‌آید.
"""
from collections import defaultdict

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting_app.models.transaction import PaymentMethod
from accounting_app.serializers.payment import PaymentSerializer
from config.permissions import AccountingPermission, PaymentPermission


def _plate(car):
    if not car:
        return None
    return {
        'plate_first': car.plate_first, 'plate_letter': car.plate_letter,
        'plate_second': car.plate_second, 'plate_region': car.plate_region,
        'model': (' '.join(filter(None, [car.model.make, car.model.model])) or None) if car.model_id else None,
    }


def _visit_row(v):
    return {
        'visit_id': v.id,
        'invoice_number': v.invoice_number,
        'status': v.status,
        'delivered': v.status == 'delivered',
        'created_at': v.created_at,
        'delivered_at': v.delivered_at,
        'car': _plate(v.car),
        'kind': v.kind,
        'services': [
            {'title': so.title or (so.service.title if so.service_id and so.service else None) or 'سرویس', 'price': so.price or 0}
            for so in v.service_orders.all()
        ],
        'products': [
            {
                'title': po.title or (po.product.name if po.product_id and po.product else None) or 'قطعه',
                'quantity': po.quantity or 0,
                'unit_price': po.effective_unit_price,
                'total': po.total_price,
            }
            for po in v.product_orders.all()
        ],
        'discount': v.discount or 0,
        'tax_amount': v.tax_amount,
        'total_amount': v.total_amount,
        'paid_amount': v.paid_amount,
        'balance': v.balance,
    }


def unpaid_visits_by_owner():
    """{owner_id: [ویزیت‌های تسویه‌نشده، قدیمی‌ترین اول]}"""
    from garage_app.views.visit import visit_queryset
    visits = (
        visit_queryset().exclude(status='cancelled')
        .exclude(service_orders=None, product_orders=None)
    )
    out = defaultdict(list)
    for v in visits:
        owner = v.owner  # مالک خودرو یا مشتریِ فروش مستقیم
        if v.balance > 0 and owner is not None:
            out[owner.id].append(v)
    for lst in out.values():
        lst.sort(key=lambda v: v.created_at)
    return out


class DebtorCustomersAPIView(APIView):
    """
    GET accounting/debtors/customers/
    {summary: {...}, customers: [{owner_id, name, phone, balance, visit_count, oldest_date, oldest_days, visits: [...]}]}
    """
    permission_classes = [AccountingPermission]

    def get(self, request):
        now = timezone.now()
        customers = []
        in_garage_amount = in_garage_visits = 0
        for owner_id, visits in unpaid_visits_by_owner().items():
            owner = visits[0].owner
            profile = getattr(owner, 'profile', None)
            delivered = [v for v in visits if v.status == 'delivered']
            open_ = [v for v in visits if v.status != 'delivered']
            in_garage_amount += sum(v.balance for v in open_)
            in_garage_visits += len(open_)
            if not delivered:
                continue
            oldest = min((v.delivered_at or v.created_at) for v in delivered)
            customers.append({
                'owner_id': str(owner_id),
                'name': ' '.join(filter(None, [getattr(profile, 'first_name', None), getattr(profile, 'last_name', None)])) or None,
                'phone': owner.phone,
                'balance': sum(v.balance for v in delivered),
                'total_amount': sum(v.total_amount for v in delivered),
                'paid_amount': sum(v.paid_amount for v in delivered),
                'visit_count': len(delivered),
                'oldest_date': oldest,
                'oldest_days': (now - oldest).days,
                # ویزیت‌های تحویل‌شده (بدهی) + ویزیت‌های هنوز در تعمیرگاه (فقط برای اطلاع)
                'visits': [_visit_row(v) for v in delivered] + [_visit_row(v) for v in open_],
            })
        customers.sort(key=lambda c: -c['balance'])
        return Response({
            'summary': {
                'amount': sum(c['balance'] for c in customers),
                'customers': len(customers),
                'visits': sum(c['visit_count'] for c in customers),
                'in_garage_amount': in_garage_amount,
                'in_garage_visits': in_garage_visits,
            },
            'customers': customers,
        })


class _PaySerializer(serializers.Serializer):
    amount = serializers.IntegerField(min_value=1)
    method = serializers.ChoiceField(choices=[PaymentMethod.CASH, PaymentMethod.CARD, PaymentMethod.TRANSFER])
    paid_at = serializers.DateField(required=False)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class DebtorCustomerPayAPIView(APIView):
    """
    POST accounting/debtors/customers/<owner_id>/pay/  {amount, method: cash|card|transfer, paid_at?, description?}
    دریافت یک‌جا از مشتری: از قدیمی‌ترین فاکتور تحویل‌شده شروع می‌شود و روی فاکتورها پخش می‌شود
    (برای هر فاکتور یک پرداخت جدا ثبت می‌شود تا ریز هر فاکتور درست بماند).
    پرداخت با چک یک‌جا ممکن نیست (چک به یک فاکتور وصل است)؛ برای چک از دریافتِ هر فاکتور استفاده شود.
    """
    permission_classes = [PaymentPermission]

    @transaction.atomic
    def post(self, request, owner_id):
        s = _PaySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        amount = s.validated_data['amount']
        visits = [v for v in unpaid_visits_by_owner().get(owner_id, []) if v.status == 'delivered']
        due = sum(v.balance for v in visits)
        if not visits:
            return Response({'detail': 'این مشتری بدهی ندارد.'}, status=status.HTTP_400_BAD_REQUEST)
        if amount > due:
            return Response({'amount': [f'مبلغ از کل بدهی ({due:,} تومان) بیشتر است.']}, status=status.HTTP_400_BAD_REQUEST)
        left, created = amount, []
        note = s.validated_data.get('description') or ''
        for v in visits:
            if left <= 0:
                break
            part = min(left, v.balance)
            ps = PaymentSerializer(data={
                'visit': v.id, 'amount': part, 'method': s.validated_data['method'],
                'paid_at': s.validated_data.get('paid_at') or timezone.localdate(),
                'description': ('دریافت یک‌جا از مشتری' + (f' — {note}' if note else '')),
            }, context={'request': request})
            ps.is_valid(raise_exception=True)
            ps.save()
            created.append({'visit_id': v.id, 'invoice_number': v.invoice_number, 'amount': part})
            left -= part
        return Response({'paid': amount, 'allocations': created, 'remaining_debt': due - amount}, status=status.HTTP_201_CREATED)

