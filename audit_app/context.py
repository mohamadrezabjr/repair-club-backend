"""کاربرِ درخواستِ جاری برای ثبت در سابقه‌ی تغییرات (بدون وابستگی به thread)."""
from contextvars import ContextVar

_current_user = ContextVar('audit_current_user', default=None)


def set_current_user(user):
    _current_user.set(user if user is not None and getattr(user, 'is_authenticated', False) else None)


def get_current_user():
    return _current_user.get()


class AuditContextMiddleware:
    """در ابتدای هر درخواست کاربر قبلی را پاک می‌کند."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        set_current_user(None)
        return self.get_response(request)
