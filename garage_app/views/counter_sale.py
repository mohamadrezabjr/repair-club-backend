"""
فروش مستقیم (پیشخوان): فروش کالای انبار بدون پذیرش خودرو، مثلاً یک ضدیخ.

یک ویزیت از نوع «counter» بدون خودرو ساخته می‌شود؛ پس فاکتور، شماره‌ی فاکتور، پرداخت (نقد، کارت،
انتقال، چک)، لغو با برگشت به انبار، خلاصه‌ی ماه، گزارش روز، بهای تمام‌شده و بدهکاران همه همان
سازوکار ویزیت را دارند. درآمدهایی که کالای انبار نیستند در «ثبت تراکنش» حسابداری ثبت می‌شوند.

  POST garage/counter-sales/            ثبت فروش (همه‌چیز یک‌جا و اتمی؛ کمبود موجودی = هیچ‌چیز ثبت نمی‌شود)
  GET  garage/counter-sales/?date=      فروش‌های مستقیم یک روز (پیش‌فرض امروز)
  POST garage/counter-sales/<id>/cancel/  لغو: پرداخت‌ها برمی‌گردند و کالاها به انبار
"""
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting_app.models.transaction import PaymentMethod
from auth_app.models import Profile, User, valid_phone_ir
from config.permissions import PaymentPermission
from garage_app.models import Visit
from garage_app.serializers.visit import VisitReadSerializer, restock_visit_products
from inventory_app.models import Product, ProductOrder


class _Item(serializers.Serializer):
    product = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)
    # قیمت فروش واحد؛ اگر نیاید قیمت فروش کالا
    unit_price = serializers.IntegerField(min_value=0, required=False, allow_null=True)


class _Customer(serializers.Serializer):
    phone = serializers.CharField(validators=[valid_phone_ir])
    first_name = serializers.CharField(max_length=30, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=30, required=False, allow_blank=True)


class _Payment(serializers.Serializer):
    amount = serializers.IntegerField(min_value=0)
    method = serializers.ChoiceField(choices=PaymentMethod.choices)
    due_date = serializers.DateField(required=False, allow_null=True)
    cheque_number = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    bank_name = serializers.CharField(required=False, allow_blank=True, allow_null=True)


class CounterSaleSerializer(serializers.Serializer):
    items = _Item(many=True)
    customer = _Customer(required=False, allow_null=True)
    discount = serializers.IntegerField(min_value=0, required=False, default=0)
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    payment = _Payment(required=False, allow_null=True)

    def validate_items(self, items):
        if not items:
            raise serializers.ValidationError('دست‌کم یک کالا انتخاب کنید.')
        ids = [i['product'] for i in items]
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError('هر کالا یک بار؛ تعداد را زیاد کنید.')
        return items


def _customer_user(data):
    """مشتری را با شماره پیدا یا (بدون رمز قابل ورود) می‌سازد؛ نام خالی پر می‌شود، چیزی رونویسی نمی‌شود."""
    if not data:
        return None
    user = User.objects.filter(phone=data['phone']).first()
    if user is None:
        user = User(phone=data['phone'])
        user.set_unusable_password()
        user.save()
    profile, _ = Profile.objects.get_or_create(user=user)
    changed = False
    for f in ('first_name', 'last_name'):
        v = (data.get(f) or '').strip()
        if v and not getattr(profile, f):
            setattr(profile, f, v)
            changed = True
    if changed:
        profile.save()
    return user


class CounterSaleAPIView(APIView):
    permission_classes = [PaymentPermission]

    def get(self, request):
        from accounting_app.reports import parse_date
        from garage_app.views.visit import visit_queryset
        day = parse_date(request.query_params.get('date'), timezone.localdate())
        qs = visit_queryset().filter(kind='counter', created_at__date=day).select_related('customer__profile')
        return Response(VisitReadSerializer(qs, many=True, context={'request': request}).data)

    @transaction.atomic
    def post(self, request):
        s = CounterSaleSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = s.validated_data

        # ── کالاها: قفل ردیف‌ها، بررسی موجودی و قیمت ──
        products = {p.id: p for p in Product.objects.select_for_update().filter(pk__in=[i['product'] for i in data['items']])}
        lines, errors = [], []
        for item in data['items']:
            p = products.get(item['product'])
            if p is None:
                errors.append('کالای انتخاب‌شده پیدا نشد.')
                continue
            if p.stock < item['quantity']:
                errors.append(f'موجودی «{p.name}» کافی نیست (موجود: {p.stock}).')
                continue
            price = item.get('unit_price')
            lines.append((p, item['quantity'], p.selling_price if price is None else price))
        if errors:
            return Response({'items': errors}, status=status.HTTP_400_BAD_REQUEST)

        subtotal = sum(q * price for _, q, price in lines)
        discount = data.get('discount') or 0
        if discount > subtotal:
            return Response({'discount': ['تخفیف از جمع فاکتور بیشتر است.']}, status=status.HTTP_400_BAD_REQUEST)
        total = subtotal - discount

        pay = data.get('payment') or None
        paid = pay['amount'] if pay else 0
        if paid > total:
            return Response({'payment': ['مبلغ دریافتی از جمع فاکتور بیشتر است.']}, status=status.HTTP_400_BAD_REQUEST)
        if paid < total and not data.get('customer'):
            # بدهی باید صاحب داشته باشد تا در «بدهکاران» پیگیری شود
            return Response({'customer': ['برای فروش نسیه (کمتر از کل مبلغ) مشتری را مشخص کنید.']},
                            status=status.HTTP_400_BAD_REQUEST)

        customer = _customer_user(data.get('customer'))
        now = timezone.now()
        visit = Visit.objects.create(
            kind='counter', status='delivered', delivered_at=now, discount=discount,
            description=(data.get('description') or None), customer=customer,
        )
        orders = []
        for p, qty, price in lines:
            p.stock -= qty
            p.save(update_fields=['stock', 'updated_at'])
            orders.append(ProductOrder.objects.create(
                product=p, quantity=qty, unit_price=price, unit_purchase_price=p.purchase_price, affects_stock=True,
            ))
        visit.product_orders.add(*orders)
        visit.assign_invoice_number()

        if pay and paid > 0:
            from accounting_app.serializers.payment import PaymentSerializer
            ps = PaymentSerializer(data={
                'visit': visit.id, 'amount': paid, 'method': pay['method'], 'paid_at': timezone.localdate(),
                'description': 'فروش مستقیم',
                **({'due_date': pay.get('due_date'), 'cheque_number': pay.get('cheque_number'),
                    'bank_name': pay.get('bank_name')} if pay['method'] == PaymentMethod.CHEQUE else {}),
            }, context={'request': request})
            ps.is_valid(raise_exception=True)
            ps.save()

        from garage_app.views.visit import visit_queryset
        fresh = visit_queryset().select_related('customer__profile').get(pk=visit.pk)
        return Response(VisitReadSerializer(fresh, context={'request': request}).data, status=status.HTTP_201_CREATED)


class CounterSaleCancelAPIView(APIView):
    """لغو فروش مستقیم: پرداخت‌ها حذف (پول برگردانده شده) و کالاها به انبار برمی‌گردند."""
    permission_classes = [PaymentPermission]

    @transaction.atomic
    def post(self, request, pk):
        from accounting_app.models import ChequeStatus
        visit = Visit.objects.select_for_update().filter(pk=pk, kind='counter').first()
        if visit is None:
            return Response({'detail': 'فروش پیدا نشد.'}, status=status.HTTP_404_NOT_FOUND)
        if visit.status == 'cancelled':
            return Response({'detail': 'این فروش قبلاً لغو شده است.'}, status=status.HTTP_400_BAD_REQUEST)
        refunded = 0
        for p in visit.payments.select_related('cheque'):
            refunded += p.amount
            cheque = p.cheque
            p.delete()
            if cheque is not None and cheque.status == ChequeStatus.PENDING:
                cheque.delete()
        restock_visit_products(visit, +1)
        visit.status = 'cancelled'
        visit.save(update_fields=['status', 'updated_at'])
        return Response({'cancelled': True, 'refunded': refunded})
