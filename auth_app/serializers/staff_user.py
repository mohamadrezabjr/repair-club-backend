from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers

from auth_app.models import Profile, User
from config.permissions import ASSIGNABLE_ROLES


class StaffUserSerializer(serializers.ModelSerializer):
    """کاربران پنل (مدیر، پذیرش، حسابدار) — فقط برای مدیر."""
    role = serializers.ChoiceField(choices=('admin',) + ASSIGNABLE_ROLES)
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    first_name = serializers.CharField(source='profile.first_name', required=False, allow_blank=True, allow_null=True)
    last_name = serializers.CharField(source='profile.last_name', required=False, allow_blank=True, allow_null=True)

    class Meta:
        model = User
        fields = ['id', 'phone', 'first_name', 'last_name', 'role', 'is_active', 'password', 'last_login']
        read_only_fields = ['last_login']

    def validate_phone(self, value):
        import re
        if not re.match(r'^09\d{9}$', value or ''):
            raise serializers.ValidationError('شماره باید ۱۱ رقم و با ۰۹ شروع شود.')
        return value

    def validate(self, attrs):
        if self.instance is None and not attrs.get('password'):
            raise serializers.ValidationError({'password': 'رمز عبور لازم است.'})
        if attrs.get('password'):
            validate_password(attrs['password'])
        return attrs

    def _apply_role(self, user, role):
        user.is_staff = role == 'admin'
        user.save(update_fields=['is_staff'])
        groups = [Group.objects.get_or_create(name=role)[0]] if role in ASSIGNABLE_ROLES else []
        user.groups.remove(*Group.objects.filter(name__in=ASSIGNABLE_ROLES))
        user.groups.add(*groups)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['role'] = instance.role
        return data

    @transaction.atomic
    def create(self, validated_data):
        profile = validated_data.pop('profile', {}) or {}
        role = validated_data.pop('role')
        password = validated_data.pop('password')
        existing = User.objects.filter(phone=validated_data['phone']).first()
        if existing:
            user = existing  # مشتریِ ثبت‌شده را به کاربر پنل ارتقا می‌دهیم
            user.set_password(password)
            user.is_active = validated_data.get('is_active', True)
            user.save()
        else:
            user = User.objects.create_user(password=password, **validated_data)
        Profile.objects.update_or_create(user=user, defaults={k: v for k, v in profile.items()})
        self._apply_role(user, role)
        return user

    @transaction.atomic
    def update(self, instance, validated_data):
        profile = validated_data.pop('profile', None)
        role = validated_data.pop('role', None)
        password = validated_data.pop('password', None)
        request = self.context.get('request')
        if request and request.user == instance and (role not in (None, 'admin') or validated_data.get('is_active') is False):
            raise serializers.ValidationError('نمی‌توانید نقش مدیر یا فعال بودن حساب خودتان را تغییر دهید.')
        for k, v in validated_data.items():
            setattr(instance, k, v)
        if password:
            instance.set_password(password)
        instance.save()
        if profile is not None:
            Profile.objects.update_or_create(user=instance, defaults=profile)
        if role:
            self._apply_role(instance, role)
        return instance
