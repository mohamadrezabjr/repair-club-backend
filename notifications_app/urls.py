from django.urls import path

from notifications_app.views import NotificationLogListAPIView, SmsCampaignAPIView

urlpatterns = [
    path('', NotificationLogListAPIView.as_view(), name='notification-list'),
    path('campaign/', SmsCampaignAPIView.as_view(), name='sms-campaign'),
]
