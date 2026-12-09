"""
پروفایل کاربرِ واردشده (مدیر، پذیرش، حسابدار): ویرایش نام و ایمیل خودش، تغییر رمز، و خروج از
دستگاه‌های دیگر. هر کس فقط حساب خودش را می‌بیند و عوض می‌کند؛ نقش و شماره را مدیر از
«کاربران و دسترسی‌ها» تعیین می‌کند (شماره نام کاربریِ ورود است).
"""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers, status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken, TokenError

from auth_app.models import Profile
from config.permissions import user_roles


class IsPanelUser(BasePermission):
    """هر کاربرِ پنل (مدیر یا دارای نقش)؛ مشتری‌ها وارد نمی‌شوند."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and user_roles(request.user))


class MeSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=30, allow_blank=True, required=False)
    last_name = serializers.CharField(max_length=30, allow_blank=True, required=False)
    email = serializers.EmailField(allow_blank=True, allow_null=True, required=False)


def me_data(user):
    p = getattr(user, 'profile', None)
    return {
        'id': str(user.id),
        'phone': user.phone,
        'role': user.role,
        'profile': {
            'first_name': getattr(p, 'first_name', None),
            'last_name': getattr(p, 'last_name', None),
            'email': getattr(p, 'email', None),
        },
        'date_joined': user.date_joined,
        'last_login': user.last_login,
        'active_sessions': OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True,
                                                          expires_at__gt=_now()).count(),
    }


def _now():
    from django.utils import timezone
    return timezone.now()


def _blacklist_all(user, keep_jti=None):
    """همه‌ی refreshهای معتبر کاربر باطل می‌شوند (به‌جز keep_jti)؛ تعداد باطل‌شده‌ها"""
    n = 0
    for t in OutstandingToken.objects.filter(user=user, expires_at__gt=_now()).exclude(blacklistedtoken__isnull=False):
        if keep_jti and t.jti == keep_jti:
            continue
        BlacklistedToken.objects.get_or_create(token=t)
        n += 1
    return n


class MeAPIView(APIView):
    """GET / PATCH auth/me/  {first_name, last_name, email}"""
    permission_classes = [IsPanelUser]

    def get(self, request):
        return Response(me_data(request.user))

    def patch(self, request):
        s = MeSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        profile, _ = Profile.objects.get_or_create(user=request.user)
        for field in ('first_name', 'last_name', 'email'):
            if field in s.validated_data:
                value = s.validated_data[field]
                setattr(profile, field, (value.strip() or None) if isinstance(value, str) else value)
        profile.save()
        request.user.refresh_from_db()
        return Response(me_data(request.user))


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField()
    new_password = serializers.CharField(min_length=8)


class ChangePasswordAPIView(APIView):
    """
    POST auth/me/password/  {current_password, new_password}
    رمز عوض می‌شود، همه‌ی دستگاه‌ها (به‌جز این یکی) خارج می‌شوند و برای همین دستگاه توکن تازه برمی‌گردد.
    """
    permission_classes = [IsPanelUser]

    @transaction.atomic
    def post(self, request):
        s = ChangePasswordSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = request.user
        if not user.check_password(s.validated_data['current_password']):
            return Response({'current_password': ['رمز فعلی درست نیست.']}, status=status.HTTP_400_BAD_REQUEST)
        new = s.validated_data['new_password']
        try:
            validate_password(new, user)
        except DjangoValidationError as e:
            return Response({'new_password': _fa_password_errors(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
        user.set_password(new)
        user.save(update_fields=['password'])
        _blacklist_all(user)
        refresh = RefreshToken.for_user(user)
        return Response({'access': str(refresh.access_token), 'refresh': str(refresh)})


class LogoutOthersAPIView(APIView):
    """POST auth/me/logout-others/  {refresh}  — همه‌ی دستگاه‌های دیگر خارج می‌شوند، این یکی می‌ماند"""
    permission_classes = [IsPanelUser]

    def post(self, request):
        keep = None
        try:
            keep = RefreshToken(request.data.get('refresh') or '', verify=True)['jti']
        except (TokenError, KeyError):
            pass
        return Response({'signed_out': _blacklist_all(request.user, keep_jti=keep)})


_FA = {
    'too short': 'رمز کوتاه است؛ دست‌کم ۸ نویسه.',
    'too common': 'این رمز خیلی رایج است؛ رمز دیگری انتخاب کنید.',
    'entirely numeric': 'رمز نباید فقط عدد باشد.',
    'too similar': 'رمز به شماره یا نام شما خیلی شبیه است.',
}


def _fa_password_errors(messages):
    out = []
    for m in messages:
        low = m.lower()
        out.append(next((fa for key, fa in _FA.items() if key in low), m))
    return out
