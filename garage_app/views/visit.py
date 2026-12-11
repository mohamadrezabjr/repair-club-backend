from config.permissions import GaragePermission
from rest_framework.generics import ListCreateAPIView, RetrieveUpdateDestroyAPIView, CreateAPIView, ListAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status
from django.db import transaction
from django.db.models import Q
from config.drf import ReadSerializerResponseMixin
from garage_app.models import Visit
from inventory_app.models import Product
from garage_app.serializers.visit import VisitReadSerializer, VisitWriteSerializer, VisitAddOrdersSerializer

VISIT_PREFETCH = (
    'payments__cheque',
    'photos',
    'staff__role',
    'service_orders__staff__role',
    'service_orders__service__car_model',
    'service_orders__service__products_needed',
    'product_orders__product__product_type',
)


def visit_queryset():
    return (
        Visit.objects.all()
        .select_related('car__owner__profile', 'car__model', 'customer__profile')
        .prefetch_related(*VISIT_PREFETCH)
        .order_by('-created_at')
    )


def _by_kind(qs, request):
    """فهرست‌های تعمیرگاه فقط پذیرش خودرو؛ ‎?kind=counter فروش‌های مستقیم، ‎?kind=all همه"""
    kind = request.query_params.get('kind', 'service')
    return qs if kind == 'all' else qs.filter(kind=kind)


class VisitListCreateAPIView(ReadSerializerResponseMixin, ListCreateAPIView):
    """
    ?status=queued,repairing,ready  فیلتر وضعیت (با کاما)
    ?ordering=created_at|-created_at
    ?page=&page_size=  صفحه‌بندی اختیاری
    """
    read_serializer_class = VisitReadSerializer

    def get_queryset(self):
        qs = _by_kind(visit_queryset(), self.request)
        status = self.request.query_params.get('status')
        if status:
            qs = qs.filter(status__in=[s for s in status.split(',') if s])
        if self.request.query_params.get('ordering') == 'created_at':
            qs = qs.order_by('created_at')
        return qs

    permission_classes = [GaragePermission]
    def get_serializer_class(self):
        if self.request.method == 'POST':
            return VisitWriteSerializer
        return VisitReadSerializer

class VistRetrieveUpdateDestroyAPIView(ReadSerializerResponseMixin, RetrieveUpdateDestroyAPIView):
    read_serializer_class = VisitReadSerializer

    def get_queryset(self):
        return visit_queryset()

    @transaction.atomic
    def perform_destroy(self, instance):
        # با حذف ویزیت، سفارش‌هایش هم حذف می‌شوند تا در گزارش درآمد باقی نمانند،
        # و کالاها (اگر ویزیت لغو نشده بود) به انبار برمی‌گردند.
        for order in instance.product_orders.all():
            if instance.status != 'cancelled' and order.product_id and order.affects_stock:
                product = Product.objects.select_for_update().get(pk=order.product_id)
                product.stock += order.quantity
                product.save(update_fields=['stock', 'updated_at'])
            order.delete()
        instance.service_orders.all().delete()
        instance.delete()
    permission_classes = [GaragePermission]
    def get_serializer_class(self):
        if self.request.method in ['PUT', 'PATCH']:
            return VisitWriteSerializer
        return VisitReadSerializer

class VisitAddOrdersAPIView(CreateAPIView):
    serializer_class = VisitAddOrdersSerializer
    permission_classes = [GaragePermission]

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        visit = serializer.save(visit_id=self.kwargs.get('visit_id'))
        # پاسخ را با سریالایزر خواندن برمی‌گردانیم تا شامل total_price و
        # شکل کامل و یکدست ویزیت باشد (سریالایزر نوشتن total_price ندارد).
        visit = visit_queryset().get(pk=visit.pk)
        read = VisitReadSerializer(visit, context=self.get_serializer_context())
        return Response(read.data, status=status.HTTP_201_CREATED)

class VisitSearchAPIView(ListAPIView):
    serializer_class = VisitReadSerializer
    permission_classes = [GaragePermission]

    def get_queryset(self):
        qs = _by_kind(visit_queryset(), self.request)

        plate_first = self.request.query_params.get('plate_first', '').strip()
        plate_letter = self.request.query_params.get('plate_letter', '').strip()
        plate_second = self.request.query_params.get('plate_second', '').strip()
        plate_region = self.request.query_params.get('plate_region', '').strip()
        phone = self.request.query_params.get('phone', '').strip()
        date_from = self.request.query_params.get('date_from', '').strip()
        date_to = self.request.query_params.get('date_to', '').strip()

        filters = Q()

        # Search by plate number (individual fields)
        if plate_first:
            filters &= Q(car__plate_first__icontains=plate_first)
        if plate_letter:
            filters &= Q(car__plate_letter__icontains=plate_letter)
        if plate_second:
            filters &= Q(car__plate_second__icontains=plate_second)
        if plate_region:
            filters &= Q(car__plate_region__icontains=plate_region)

        # Search by owner phone number (مالک خودرو یا مشتریِ فروش مستقیم)
        if phone:
            filters &= Q(car__owner__phone__icontains=phone) | Q(customer__phone__icontains=phone)

        # Filter by date range
        if date_from:
            filters &= Q(created_at__date__gte=date_from)
        if date_to:
            filters &= Q(created_at__date__lte=date_to)

        return qs.filter(filters).order_by('-created_at')


class VisitIssueInvoiceAPIView(APIView):
    """تخصیص شماره‌ی فاکتور (برای چاپ فاکتور قبل از تحویل)."""
    permission_classes = [GaragePermission]

    @transaction.atomic
    def post(self, request, pk):
        visit = Visit.objects.select_for_update().get(pk=pk)
        if visit.status == 'cancelled':
            return Response({'detail': 'برای ویزیت لغوشده فاکتور صادر نمی‌شود.'}, status=400)
        visit.assign_invoice_number()
        fresh = visit_queryset().get(pk=pk)
        return Response(VisitReadSerializer(fresh, context={'request': request}).data)


class VisitPhotoUploadAPIView(APIView):
    """آپلود عکس پذیرش (multipart: file, caption)."""
    permission_classes = [GaragePermission]

    MAX_SIZE = 8 * 1024 * 1024
    ALLOWED = ('image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif')

    def post(self, request, pk):
        from garage_app.models import VisitPhoto
        visit = Visit.objects.filter(pk=pk).first()
        if visit is None:
            return Response({'detail': 'ویزیت پیدا نشد.'}, status=404)
        files = request.FILES.getlist('file')
        if not files:
            return Response({'file': 'فایلی ارسال نشده است.'}, status=400)
        for f in files:
            if f.size > self.MAX_SIZE:
                return Response({'file': 'حجم هر عکس حداکثر ۸ مگابایت است.'}, status=400)
            if f.content_type not in self.ALLOWED:
                return Response({'file': 'فقط فایل تصویری مجاز است.'}, status=400)
        for f in files:
            VisitPhoto.objects.create(visit=visit, file=f, caption=request.data.get('caption') or None)
        fresh = visit_queryset().get(pk=pk)
        return Response(VisitReadSerializer(fresh, context={'request': request}).data, status=201)


class VisitPhotoDeleteAPIView(APIView):
    permission_classes = [GaragePermission]

    def delete(self, request, pk):
        from garage_app.models import VisitPhoto
        photo = VisitPhoto.objects.filter(pk=pk).first()
        if photo is None:
            return Response(status=404)
        photo.file.delete(save=False)
        photo.delete()
        return Response(status=204)
