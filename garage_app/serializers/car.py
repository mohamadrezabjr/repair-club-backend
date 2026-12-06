import re

from django.db import transaction
from rest_framework import serializers
from garage_app.models.car import Car, CarModel
from auth_app.models import User
from auth_app.serializers.user import UserSerializer, UserTempCreateSerializer

class CarModelReadSerializer(serializers.ModelSerializer):
    """Serializer for CarModel"""
    class Meta:
        model = CarModel
        fields = '__all__'

class CarModelWriteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    model = serializers.CharField(required=False, allow_blank=True, max_length=100)
    class Meta:
        model = CarModel
        fields = '__all__'

    def get_or_create_model(self, validated_data):
        model_id = validated_data.get('id')
        if model_id:
            try:
                car_model = CarModel.objects.get(pk=model_id)
                return car_model
            except CarModel.DoesNotExist:
                raise serializers.ValidationError(f'CarModel with id {model_id} does not exist')
        car_model = CarModel.objects.create(**validated_data)
        return car_model 

class CarWriteSerializer(serializers.ModelSerializer):
    id = serializers.IntegerField(required=False, allow_null=True)
    owner = UserTempCreateSerializer(required=False, allow_null=True)
    model = CarModelWriteSerializer(required=False)

    plate_first = serializers.IntegerField(required=False, allow_null=True)
    plate_letter = serializers.CharField(required=False, allow_null=True, max_length = 10)
    plate_second = serializers.IntegerField(required=False, allow_null=True)
    plate_region = serializers.IntegerField(required=False, allow_null=True)
    
    class Meta:
        model = Car
        fields = [
            'id',
            'owner',
            'model',
            'manufacturing_year',
            'last_mileage',
            'plate_first',
            'plate_letter',
            'plate_second',
            'plate_region',
        ]
        validators = []
        
    PLATE_FIELDS = ('plate_first', 'plate_letter', 'plate_second', 'plate_region')

    def validate_plate_letter(self, value):
        if value in (None, ''):
            return value
        valid_letters = {code for code, _ in Car.PLATE_LETTERS}
        if value not in valid_letters:
            raise serializers.ValidationError('حرف پلاک معتبر نیست.')
        return value

    @staticmethod
    def _resolve_model(model_data):
        """مدل موجود ({id}) یا ساخت مدل جدید؛ اگر داده‌ای نیامده باشد None."""
        if not model_data or (not model_data.get('id') and not model_data.get('model')):
            return None
        return CarModelWriteSerializer().get_or_create_model(model_data)

    @staticmethod
    def _resolve_owner(owner_data):
        """مالک با شماره تلفن پیدا یا (با رمز موقت) ساخته می‌شود؛ بدون شماره → None."""
        if not owner_data or not owner_data.get('phone'):
            return None
        serializer = UserTempCreateSerializer(data=owner_data)
        serializer.is_valid(raise_exception=True)
        return serializer.save()

    @transaction.atomic
    def create(self, validated_data):
        validated_data.pop('id', None)
        plate = {f: validated_data.pop(f, None) for f in self.PLATE_FIELDS}
        if any(v in (None, '') for v in plate.values()):
            raise serializers.ValidationError({'plate': 'پلاک کامل وارد نشده است.'})

        # اگر خودرو با همین پلاک قبلاً ثبت شده، همان را برمی‌گردانیم
        # (و مدل/مالک اضافه‌ای نمی‌سازیم).
        existing = Car.objects.filter(**plate).first()
        if existing:
            return existing

        validated_data['model'] = self._resolve_model(validated_data.pop('model', None))
        validated_data['owner'] = self._resolve_owner(validated_data.pop('owner', None))
        return Car.objects.create(**plate, **validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        validated_data.pop('id', None)

        if 'model' in validated_data:
            model_obj = self._resolve_model(validated_data.pop('model'))
            if model_obj is not None:
                instance.model = model_obj

        if 'owner' in validated_data:
            owner_obj = self._resolve_owner(validated_data.pop('owner'))
            if owner_obj is not None:
                instance.owner = owner_obj

        plate = {f: validated_data.pop(f) for f in self.PLATE_FIELDS if validated_data.get(f) not in (None, '')}
        if plate:
            new_plate = {f: plate.get(f, getattr(instance, f)) for f in self.PLATE_FIELDS}
            if Car.objects.filter(**new_plate).exclude(pk=instance.pk).exists():
                raise serializers.ValidationError({'plate': 'خودروی دیگری با این پلاک ثبت شده است.'})
            for f, v in plate.items():
                setattr(instance, f, v)
        for f in self.PLATE_FIELDS:
            validated_data.pop(f, None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance

    def get_or_create_car(self, validated_data):
        car_id = validated_data.get('id', None)
        if car_id:
            try:
                car = Car.objects.get(id=car_id)
                return car
            except Car.DoesNotExist:
                raise serializers.ValidationError(f"Car with id {car_id} does not exist")
        return self.create(validated_data)
class CarReadSerializer(serializers.ModelSerializer):
    owner = UserSerializer(read_only=True, required=False)
    model = CarModelReadSerializer(read_only=True, required=False)

    class Meta:
        model = Car
        fields = [
            'id',
            'owner',
            'model',
            'manufacturing_year',
            'last_mileage',
            'plate_first',
            'plate_letter',
            'plate_second',
            'plate_region',
            'plate_number',
        ]

class CarIsInGarageSerializer(serializers.Serializer):
    in_garage = serializers.SerializerMethodField(read_only=True)
    plate_first = serializers.IntegerField()
    plate_letter = serializers.CharField(max_length=10)
    plate_second = serializers.IntegerField()
    plate_region = serializers.IntegerField()
    active_visit = serializers.SerializerMethodField(read_only=True)

    def get_in_garage(self, validated_data):
        plate_first = validated_data.get('plate_first')
        plate_letter = validated_data.get('plate_letter')
        plate_second = validated_data.get('plate_second')
        plate_region = validated_data.get('plate_region')

        try:
            car = Car.objects.get(
                plate_first=plate_first,
                plate_letter=plate_letter,
                plate_second=plate_second,
                plate_region=plate_region
            )
            return car.is_in_garage()
        except Car.DoesNotExist:
            return False
    
    def get_active_visit(self, validated_data):
        from garage_app.serializers.visit import VisitReadSerializer
        plate_first = validated_data.get('plate_first')
        plate_letter = validated_data.get('plate_letter')
        plate_second = validated_data.get('plate_second')
        plate_region = validated_data.get('plate_region')

        try:
            car = Car.objects.get(
                plate_first=plate_first,
                plate_letter=plate_letter,
                plate_second=plate_second,
                plate_region=plate_region
            )
            active_visit = car.visits.exclude(status__in=['delivered', 'cancelled']).last()
            if active_visit:
                return VisitReadSerializer(active_visit).data
            return None
        except Car.DoesNotExist:
            return None
