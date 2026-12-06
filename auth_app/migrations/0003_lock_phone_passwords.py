"""
مشتری‌هایی که در پذیرش ساخته شده بودند رمزشان همان شماره موبایل بود.
رمز این حساب‌ها (فقط اگر هنوز برابر شماره باشد) غیرقابل‌استفاده می‌شود.
کاربران پنل (مدیر/پذیرش/حسابدار) و کسانی که خودشان رمز گذاشته‌اند دست نمی‌خورند.
"""
from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX, check_password, make_password
from django.db import migrations


def lock_phone_passwords(apps, schema_editor):
    User = apps.get_model('auth_app', 'User')
    customers = (
        User.objects.filter(is_staff=False, is_superuser=False, groups__isnull=True)
        .exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
        .only('id', 'phone', 'password')
    )
    for user in customers.iterator():
        if user.password and check_password(user.phone, user.password):
            user.password = make_password(None)
            user.save(update_fields=['password'])


class Migration(migrations.Migration):
    dependencies = [
        ('auth_app', '0002_profile'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(lock_phone_passwords, migrations.RunPython.noop),
    ]
