from django.db import transaction
from rest_framework import serializers
from auth_app.models import User, Profile

class ProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = Profile
        fields = [
            'first_name',
            'last_name',
            'email',
        ]

class UserSerializer(serializers.ModelSerializer):
    """Serializer for user objects"""
    profile = ProfileSerializer(required=False)
    class Meta:
        model = User
        fields = [
            'id',
            'phone',
            'profile',
            'role'
        ]
class UserTempCreateSerializer(serializers.ModelSerializer):
    """Serializer for user creation with temp password"""
    profile = ProfileSerializer(required=False)
    phone = serializers.CharField(max_length=11, validators=[])

    class Meta:
        model = User
        fields = [
            'phone',
            'profile'
        ]
        
    @transaction.atomic
    def create(self, validated_data):
        profile = validated_data.pop('profile', None)
        phone = validated_data.get('phone')
        
        existed_user = User.objects.filter(phone=phone).first()
        if existed_user:
            # مشتری قبلاً ثبت شده: فقط فیلدهای خالیِ پروفایلش تکمیل می‌شود (چیزی بازنویسی نمی‌شود)
            if profile:
                prof, _ = Profile.objects.get_or_create(user=existed_user)
                changed = []
                for field in ('first_name', 'last_name', 'email'):
                    value = profile.get(field)
                    if value and not getattr(prof, field):
                        setattr(prof, field, value)
                        changed.append(field)
                if changed:
                    prof.save(update_fields=changed)
            return existed_user
        # مشتری‌ای که در پذیرش ثبت می‌شود رمز قابل‌استفاده ندارد؛ قبلاً رمزش همان شماره
        # موبایل بود و هر کسی با دانستن شماره می‌توانست به نام او وارد شود.
        user = User(**validated_data)
        user.set_unusable_password()
        user.save()
        if profile:
            profile = Profile.objects.create(**profile, user=user)
        return user