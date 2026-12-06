from rest_framework import serializers
from rest_framework.generics import ListAPIView

from audit_app.models import AuditLog
from config.permissions import AdminOnly


class AuditLogSerializer(serializers.ModelSerializer):
    user_phone = serializers.CharField(source='user.phone', read_only=True, default=None)
    action_display = serializers.CharField(source='get_action_display', read_only=True)

    class Meta:
        model = AuditLog
        fields = '__all__'


class AuditLogListAPIView(ListAPIView):
    serializer_class = AuditLogSerializer
    permission_classes = [AdminOnly]

    def get_queryset(self):
        qs = AuditLog.objects.all().select_related('user')
        p = self.request.query_params
        for key in ('model', 'action', 'object_id'):
            if p.get(key):
                qs = qs.filter(**{key: p[key]})
        if p.get('user'):
            qs = qs.filter(user__phone__icontains=p['user'])
        return qs
