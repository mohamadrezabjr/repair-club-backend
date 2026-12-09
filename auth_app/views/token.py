from django.core.exceptions import ObjectDoesNotExist
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenRefreshSerializer
from rest_framework_simplejwt.views import TokenBlacklistView, TokenObtainPairView, TokenRefreshView
from rest_framework_simplejwt.exceptions import InvalidToken

from auth_app.models import User
from config.permissions import user_roles


class SafeTokenRefreshView(TokenRefreshView):
    """
    مثل TokenRefreshView استاندارد است، با این تفاوت که اگر توکن به کاربری
    اشاره کند که دیگر وجود ندارد (حذف شده یا دیتابیس ریست شده)، به‌جای خطای ۵۰۰
    یک پاسخ تمیز ۴۰۱ (توکن نامعتبر) برمی‌گرداند تا فرانت بتواند کاربر را
    به صفحه‌ی ورود هدایت کند.
    """

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except ObjectDoesNotExist:
            raise InvalidToken("کاربر این توکن دیگر وجود ندارد")


NO_PANEL_ACCESS = "این حساب به پنل دسترسی ندارد؛ نقش را مدیر تعیین می‌کند."


class PanelTokenObtainPairSerializer(TokenObtainPairSerializer):
    """ورود فقط برای مدیر و کاربرانی که نقش پنل (پذیرش/حسابدار) دارند؛ مشتری‌ها وارد نمی‌شوند."""

    def validate(self, attrs):
        data = super().validate(attrs)
        if not user_roles(self.user):
            raise AuthenticationFailed(NO_PANEL_ACCESS, code="no_panel_access")
        return data


class PanelTokenObtainPairView(TokenObtainPairView):
    serializer_class = PanelTokenObtainPairSerializer


class PanelTokenRefreshSerializer(TokenRefreshSerializer):
    """اگر نقش کاربر گرفته شود، با refresh هم دیگر توکن تازه نمی‌گیرد."""

    def validate(self, attrs):
        data = super().validate(attrs)
        from rest_framework_simplejwt.tokens import RefreshToken
        from rest_framework_simplejwt.settings import api_settings
        user_id = RefreshToken(attrs["refresh"], verify=False).payload.get(api_settings.USER_ID_CLAIM)
        user = User.objects.filter(pk=user_id, is_active=True).first()
        if user is None or not user_roles(user):
            raise InvalidToken(NO_PANEL_ACCESS)
        return data


# refresh هم نقش را بررسی کند
SafeTokenRefreshView.serializer_class = PanelTokenRefreshSerializer


class LogoutAPIView(TokenBlacklistView):
    """خروج: refresh token باطل می‌شود تا با کوکیِ جامانده دیگر نشود وارد شد. بدون نیاز به access معتبر."""
    permission_classes = []
    authentication_classes = []
