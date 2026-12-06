"""
مایگریشن 0004 برای کالاهای قبلی قیمت خرید پیش‌فرض ۱۰۰٬۰۰۰ تومان گذاشت که
واقعی نیست. این مایگریشن آن مقدار را برای کالاهایی که «قبل از» اجرای 0004
ساخته شده‌اند به «نامشخص» (NULL) برمی‌گرداند تا هنگام ورود کالای بعدی،
قیمت خرید واقعی پرسیده شود.

کالایی که بعد از 0004 ساخته شده و واقعاً قیمت خریدش ۱۰۰٬۰۰۰ است دست نمی‌خورد.
"""
from django.db import migrations
from django.db.migrations.recorder import MigrationRecorder

PLACEHOLDER_PURCHASE_PRICE = 100000
PLACEHOLDER_MIGRATION = '0004_rename_price_product_selling_price_and_more'


def clear_placeholder_purchase_price(apps, schema_editor):
    Product = apps.get_model('inventory_app', 'Product')
    db = schema_editor.connection.alias

    record = (
        MigrationRecorder(schema_editor.connection)
        .migration_qs.filter(app='inventory_app', name=PLACEHOLDER_MIGRATION)
        .first()
    )
    if record is None:
        return

    Product.objects.using(db).filter(
        purchase_price=PLACEHOLDER_PURCHASE_PRICE,
        created_at__lt=record.applied,
    ).update(purchase_price=None)


class Migration(migrations.Migration):

    dependencies = [
        ('inventory_app', '0007_productorder_unit_price'),
    ]

    operations = [
        migrations.RunPython(clear_placeholder_purchase_price, migrations.RunPython.noop),
    ]
