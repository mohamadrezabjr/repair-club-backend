from django.urls import path

from notifications_app.views import (
    NotificationLogListAPIView, PendingSmsDecisionAPIView, PendingSmsListAPIView, SmsCampaignAPIView,
    SmsSettingsAPIView,
)

urlpatterns = [
    path('', NotificationLogListAPIView.as_view(), name='notification-list'),
    path('campaign/', SmsCampaignAPIView.as_view(), name='sms-campaign'),
    path('settings/', SmsSettingsAPIView.as_view(), name='sms-settings'),
    path('pending/', PendingSmsListAPIView.as_view(), name='sms-pending'),
    path('<int:pk>/<str:action>/', PendingSmsDecisionAPIView.as_view(), name='sms-decision'),
]
