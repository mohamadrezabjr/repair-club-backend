from config.permissions import GaragePermission
from rest_framework import serializers
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAdminUser, IsAuthenticated

from notifications_app.models import NotificationLog


class NotificationLogSerializer(serializers.ModelSerializer):
    kind_display = serializers.CharField(source='get_kind_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = NotificationLog
        fields = '__all__'


class NotificationLogListAPIView(ListAPIView):
    serializer_class = NotificationLogSerializer
    permission_classes = [GaragePermission]

    def get_queryset(self):
        qs = NotificationLog.objects.all()
        visit = self.request.query_params.get('visit')
        if visit:
            qs = qs.filter(visit_id=visit)
        return qs[:200]
