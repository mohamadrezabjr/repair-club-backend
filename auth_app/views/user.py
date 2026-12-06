from rest_framework import status, permissions
from config.permissions import GaragePermission, AdminOnly
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from auth_app.models import User
from auth_app.serializers.user import UserTempCreateSerializer, UserSerializer


class UserTempCreateAPIView(generics.CreateAPIView):
    serializer_class = UserTempCreateSerializer
    queryset = User.objects.all()
    permission_classes = [GaragePermission]

@api_view(['GET'])
@permission_classes([permissions.AllowAny])
def auth_me(request):
    if request.user.is_authenticated:
        data = UserSerializer(request.user).data
        return Response(data, status=status.HTTP_200_OK)
    return Response(status=status.HTTP_401_UNAUTHORIZED)

class SearchUserAPIView(generics.ListAPIView):
    serializer_class = UserSerializer
    queryset = User.objects.all().select_related('profile')
    permission_classes = [GaragePermission]
    def get_queryset(self):
        queryset = super().get_queryset()
        q = self.kwargs.get('phone')
        if q:
            queryset = queryset.filter(phone__icontains=q)
        # پیشنهادهای هنگام تایپ: حداکثر ۱۰ نتیجه
        return queryset.order_by('phone')[:10]

from django.db.models import Q  # noqa: E402
from auth_app.serializers.staff_user import StaffUserSerializer  # noqa: E402
from config.permissions import ASSIGNABLE_ROLES  # noqa: E402


class StaffUserListCreateAPIView(generics.ListCreateAPIView):
    """کاربران پنل: مدیرها و کاربرانی که نقش پذیرش/حسابدار دارند."""
    serializer_class = StaffUserSerializer
    permission_classes = [AdminOnly]

    def get_queryset(self):
        return (
            User.objects.filter(Q(is_staff=True) | Q(is_superuser=True) | Q(groups__name__in=ASSIGNABLE_ROLES))
            .distinct().select_related('profile').order_by('phone')
        )


class StaffUserDetailAPIView(generics.RetrieveUpdateAPIView):
    serializer_class = StaffUserSerializer
    permission_classes = [AdminOnly]
    queryset = User.objects.all().select_related('profile')
