"""
مراحلی که پیامک دارند، حالت پیش‌فرض و متن پیش‌فرض هر کدام.

جای‌گذاری‌ها در متن: {name} نام مشتری، {plate} پلاک، {garage} نام تعمیرگاه،
و فقط در یادآوری سرویس {mileage} (کیلومتر پیشنهادی، اگر ثبت شده باشد).
"""
import re

from django.conf import settings

MODES = ('auto', 'manual', 'off')
MODE_LABEL = {'auto': 'خودکار', 'manual': 'با تأیید', 'off': 'خاموش'}

EVENTS = {
    'visit_check_in': {
        'label': 'پذیرش خودرو', 'hint': 'وقتی خودرو پذیرش می‌شود (در نوبت)', 'mode': 'auto',
        'template': '{name}، خودروی شما با پلاک {plate} در {garage} پذیرش شد. از اعتماد شما سپاسگزاریم.',
    },
    'visit_repairing': {
        'label': 'شروع تعمیر', 'hint': 'وقتی وضعیت به «در حال تعمیر» می‌رود', 'mode': 'off',
        'template': '{name}، تعمیر خودروی شما با پلاک {plate} در {garage} شروع شد.',
    },
    'visit_ready': {
        'label': 'آماده‌ی تحویل', 'hint': 'وقتی کار تمام و خودرو آماده‌ی تحویل است', 'mode': 'auto',
        'template': '{name}، خودروی شما با پلاک {plate} آماده‌ی تحویل است. {garage}',
    },
    'visit_delivered': {
        'label': 'تحویل خودرو', 'hint': 'وقتی خودرو تحویل مشتری می‌شود', 'mode': 'off',
        'template': '{name}، خودروی {plate} تحویل شد. از اعتماد شما به {garage} سپاسگزاریم.',
    },
    'service_reminder': {
        'label': 'یادآوری سرویس بعدی', 'hint': 'هر روز ساعت ۱۰، چند روز مانده به تاریخ سرویس بعدی', 'mode': 'auto',
        'template': '{name}، زمان سرویس دوره‌ای خودروی {plate} فرا رسیده است.{mileage} منتظر شما هستیم — {garage}',
    },
}

# وضعیت ویزیت ← مرحله‌ی پیامک
STATUS_EVENT = {'repairing': 'visit_repairing', 'ready': 'visit_ready', 'delivered': 'visit_delivered'}


def sms_enabled():
    return bool(getattr(settings, 'SMS_ENABLED', False))


def event_config(key):
    """حالت و متن فعلی یک مرحله (تنظیمات پنل روی پیش‌فرض)."""
    from notifications_app.models import SmsSettings
    base = EVENTS[key]
    saved = (SmsSettings.get().events or {}).get(key) or {}
    mode = saved.get('mode') if saved.get('mode') in MODES else base['mode']
    template = (saved.get('template') or '').strip() or base['template']
    return {'mode': mode, 'template': template}


def render(template, *, name, plate, mileage=''):
    """جای‌گذاری امن (فقط کلیدهای شناخته‌شده؛ آکولاد اضافه در متن خطا نمی‌دهد)."""
    out = template
    for k, v in {'{name}': name, '{plate}': plate, '{garage}': getattr(settings, 'GARAGE_NAME', 'تعمیرگاه'),
                 '{mileage}': mileage}.items():
        out = out.replace(k, str(v))
    return re.sub(r'[ \t]+', ' ', out).strip()
