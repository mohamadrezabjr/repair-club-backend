from django.urls import path

from notifications_app.views import NotificationLogListAPIView

urlpatterns = [
    path('', NotificationLogListAPIView.as_view(), name='notification-list'),
]
