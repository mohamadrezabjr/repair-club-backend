from rest_framework_simplejwt.tokens import AccessToken
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed
from django.contrib.auth import get_user_model
from rest_framework.authentication import SessionAuthentication
from rest_framework_simplejwt.authentication import JWTAuthentication

from audit_app.context import set_current_user

class JWTAuthenticationByCookie(BaseAuthentication):

    def authenticate(self, request):
        User = get_user_model()
        token = request.COOKIES.get("access_token")

        if not token :
            return None

        try:
            access_token = AccessToken(token)
            user_id = access_token.get('user_id')
            user = User.objects.get(id = user_id)

        except Exception:
            raise AuthenticationFailed("Invalid or expired token")

        if not user.is_active:
            raise AuthenticationFailed("User is inactive")

        set_current_user(user)
        return (user, None)

    def authenticate_header(self, request):
        # بدون این متد DRF خطای احراز هویت را به‌جای ۴۰۱ با ۴۰۳ برمی‌گرداند.
        return 'Bearer realm="api"'


class AuditJWTAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            set_current_user(result[0])
        return result


class AuditSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result:
            set_current_user(result[0])
        return result
