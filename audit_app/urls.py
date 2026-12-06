from django.urls import path

from audit_app.views import AuditLogListAPIView

urlpatterns = [path('', AuditLogListAPIView.as_view(), name='audit-list')]
