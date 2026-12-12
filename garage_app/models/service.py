from django.db import models
from garage_app.models.car import CarModel
from garage_app.models.staff import Staff

class ServiceCategory(models.Model):
    """دسته‌بندی سرویس (مثلاً «تعویض روغن»، «برق خودرو»)."""
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Service(models.Model):
    title = models.CharField(max_length=100)
    category = models.ForeignKey(ServiceCategory, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='services', verbose_name="دسته")
    description = models.TextField(null=True, blank=True)
    car_model = models.ForeignKey(CarModel, on_delete=models.SET_NULL, null=True)
    base_price = models.BigIntegerField(null=True, blank=True)
    products_needed = models.ManyToManyField("inventory_app.ProductType", blank=True, related_name='services')
    mileage_interval = models.PositiveIntegerField(null=True, blank=True)

    def __str__(self):
        return self.title

class ServiceOrder(models.Model):
    SERVICE_STATUS_CHOICES = [
        ('pending', 'درانتظار'),
        ('in-progress', 'در حال انجام'),
        ('done', 'انجام شد')
    ]
    title = models.CharField(max_length=100, null=True, blank=True)
    service = models.ForeignKey(Service, on_delete=models.SET_NULL, null=True)
    extra_description = models.TextField(null=True, blank=True)
    price = models.BigIntegerField()
    status = models.CharField(choices=SERVICE_STATUS_CHOICES, max_length=30, default='pending')
    staff = models.ManyToManyField(Staff, blank=True, related_name='service_orders', verbose_name="سرویس‌کاران")
    started_at = models.DateTimeField(null=True, blank=True, verbose_name="شروع کار")
    finished_at = models.DateTimeField(null=True, blank=True, verbose_name="پایان کار")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title or f"سرویس #{self.id}"
