from rest_framework import status
from rest_framework.response import Response


class ReadSerializerResponseMixin:
    """
    ورودی با سریالایزر «نوشتن» اعتبارسنجی و ذخیره می‌شود، ولی پاسخ با سریالایزر
    «خواندن» برگردانده می‌شود تا فرانت همان شکلی را بگیرد که در GET می‌گیرد
    (مثلاً total_price، plate_number، staff به‌صورت آبجکت و ...).

    کلاس view باید `read_serializer_class` را تعریف کند.
    """

    read_serializer_class = None

    def _read_response(self, instance, status_code=status.HTTP_200_OK):
        # شیء را دوباره از queryset می‌خوانیم تا کش prefetch قدیمی نماند.
        fresh = self.get_queryset().model._default_manager.get(pk=instance.pk)
        data = self.read_serializer_class(fresh, context=self.get_serializer_context()).data
        return Response(data, status=status_code)

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        return self._read_response(instance, status.HTTP_201_CREATED)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        instance = serializer.save()
        return self._read_response(instance)


from rest_framework.pagination import PageNumberPagination  # noqa: E402


class OptionalPageNumberPagination(PageNumberPagination):
    """
    صفحه‌بندی اختیاری: فقط وقتی ?page= ارسال شود فعال است، تا کلاینت‌های قبلی
    (که آرایه‌ی کامل انتظار دارند) نشکنند. ?page_size= حداکثر ۲۰۰.
    """
    page_size = 30
    page_size_query_param = 'page_size'
    max_page_size = 200

    def paginate_queryset(self, queryset, request, view=None):
        if 'page' not in request.query_params:
            return None
        return super().paginate_queryset(queryset, request, view)
