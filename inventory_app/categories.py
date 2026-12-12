"""
دسته‌بندی‌ها (دسته‌ی کالا = ProductType، دسته‌ی سرویس = ServiceCategory).

نام دسته با یکسان‌سازی فارسی مقایسه می‌شود تا «فیلتر روغن» و «فيلتر  روغن» (ی عربی، فاصله‌ی اضافه)
دو دسته‌ی جدا نشوند. تغییر نام دسته به نام دسته‌ی دیگری = ادغام دو دسته.
"""
import re

from django.db import transaction

_AR = str.maketrans({'ي': 'ی', 'ى': 'ی', 'ك': 'ک', 'ة': 'ه', 'أ': 'ا', 'إ': 'ا', '‌': ' ', ' ': ' '})


def clean_name(name):
    """نام برای ذخیره: فاصله‌های اضافه حذف، حروف عربی به فارسی."""
    return re.sub(r'\s+', ' ', str(name or '').translate(_AR)).strip()


def name_key(name):
    """کلید مقایسه (بدون حساسیت به حروف کوچک/بزرگ و اعراب)."""
    return re.sub(r'[ً-ٰٟـ]', '', clean_name(name)).lower()


def find_by_name(model, name, exclude_pk=None):
    key = name_key(name)
    if not key:
        return None
    for obj in model.objects.all():
        if obj.pk != exclude_pk and name_key(obj.name) == key:
            return obj
    return None


def get_or_create_by_name(model, name, **extra):
    """دسته‌ی هم‌نام را برمی‌گرداند یا می‌سازد؛ نام خالی → None."""
    name = clean_name(name)
    if not name:
        return None
    return find_by_name(model, name) or model.objects.create(name=name, **extra)


@transaction.atomic
def rename_or_merge(obj, new_name, related_name):
    """
    تغییر نام دسته. اگر دسته‌ی دیگری با همین نام باشد، اعضای این دسته به آن منتقل و این دسته حذف می‌شود.
    خروجی: دسته‌ی نهایی و آیا ادغام شد.
    """
    new_name = clean_name(new_name)
    if not new_name:
        raise ValueError('نام دسته خالی است.')
    target = find_by_name(type(obj), new_name, exclude_pk=obj.pk)
    if target is None:
        obj.name = new_name
        obj.save(update_fields=['name'])
        return obj, False
    getattr(obj, related_name).update(**{_fk_field(obj, related_name): target})
    obj.delete()
    return target, True


def _fk_field(obj, related_name):
    return getattr(type(obj), related_name).field.name
