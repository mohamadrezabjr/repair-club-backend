from django.urls import path
from auth_app.views.user import UserTempCreateAPIView, auth_me, SearchUserAPIView, \
    StaffUserListCreateAPIView, StaffUserDetailAPIView
from auth_app.views.token import LogoutAPIView, SafeTokenRefreshView, PanelTokenObtainPairView
from auth_app.views.me import ChangePasswordAPIView, LogoutOthersAPIView, MeAPIView

urlpatterns = [
    path('login/', PanelTokenObtainPairView.as_view(), name="login"),
    path('refresh/', SafeTokenRefreshView.as_view(), name="refresh"),
    path('logout/', LogoutAPIView.as_view(), name="logout"),
    # ثبت‌نام عمومی نداریم: کاربران پنل را فقط مدیر از staff-users/ می‌سازد
    path('temp-register/', UserTempCreateAPIView.as_view(), name="temp-register"),
    path('auth_me/', auth_me, name="auth_me"),
    # پروفایل خود کاربر
    path('me/', MeAPIView.as_view(), name="me"),
    path('me/password/', ChangePasswordAPIView.as_view(), name="me-password"),
    path('me/logout-others/', LogoutOthersAPIView.as_view(), name="me-logout-others"),
    path('users/search-by-phone/<str:phone>/', SearchUserAPIView.as_view(), name="search"),
    path('staff-users/', StaffUserListCreateAPIView.as_view(), name="staff-users"),
    path('staff-users/<uuid:pk>/', StaffUserDetailAPIView.as_view(), name="staff-user-detail"),
]