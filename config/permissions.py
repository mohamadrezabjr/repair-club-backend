"""
نقش‌های کاربری:
  admin       — مدیر (is_staff/superuser): دسترسی کامل
  reception   — پذیرش: ویزیت‌ها، خودروها، سفارش‌ها، ثبت پرداخت؛ انبار فقط‌خواندنی
  accountant  — حسابدار: حسابداری کامل؛ بقیه فقط‌خواندنی
نقش‌های غیرمدیر با Group هم‌نام در جنگو تعیین می‌شوند.
"""
from rest_framework.permissions import SAFE_METHODS, BasePermission

ADMIN = 'admin'
RECEPTION = 'reception'
ACCOUNTANT = 'accountant'
ASSIGNABLE_ROLES = (RECEPTION, ACCOUNTANT)


def user_roles(user):
    if not user or not user.is_authenticated:
        return set()
    if user.is_superuser or user.is_staff:
        return {ADMIN}
    return set(user.groups.filter(name__in=ASSIGNABLE_ROLES).values_list('name', flat=True))


class RolePermission(BasePermission):
    allowed_roles = ()
    read_only_roles = ()
    message = 'شما دسترسی به این بخش را ندارید.'

    def has_permission(self, request, view):
        roles = user_roles(request.user)
        if ADMIN in roles:
            return True
        if roles & set(self.allowed_roles):
            return True
        return request.method in SAFE_METHODS and bool(roles & set(self.read_only_roles))


class AdminOnly(RolePermission):
    pass


class GaragePermission(RolePermission):
    allowed_roles = (RECEPTION,)
    read_only_roles = (ACCOUNTANT,)


class StaffPermission(RolePermission):
    read_only_roles = (RECEPTION, ACCOUNTANT)


class InventoryPermission(RolePermission):
    read_only_roles = (RECEPTION, ACCOUNTANT)


class SupplierPaymentPermission(RolePermission):
    """پرداخت به تأمین‌کننده کار حسابداری است: حسابدار ثبت/حذف می‌کند، پذیرش فقط می‌بیند."""
    allowed_roles = (ACCOUNTANT,)
    read_only_roles = (RECEPTION,)


class InventoryOrderPermission(RolePermission):
    allowed_roles = (RECEPTION,)
    read_only_roles = (ACCOUNTANT,)


class AccountingPermission(RolePermission):
    allowed_roles = (ACCOUNTANT,)


class PaymentPermission(RolePermission):
    allowed_roles = (ACCOUNTANT, RECEPTION)
