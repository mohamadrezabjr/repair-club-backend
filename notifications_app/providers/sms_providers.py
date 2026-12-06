import json
import logging
import urllib.parse
import urllib.request

from notifications_app.providers.base import BaseSMSProvider

logger = logging.getLogger(__name__)


class TestSMSProvider(BaseSMSProvider):
    """ارسال واقعی ندارد؛ فقط در لاگ چاپ می‌کند (محیط توسعه)."""

    def __init__(self, api_key=None, sender=None):
        self.api_key = api_key

    def send_sms(self, phone, message):
        logger.info('TEST SMS to %s: %s', phone, message)
        print(f'[TEST SMS] to {phone}: {message}')


class KavenegarSMSProvider(BaseSMSProvider):
    """ارسال از طریق وب‌سرویس کاوه‌نگار. کلید در SMS_API_KEY و شماره‌ی فرستنده در SMS_SENDER."""

    def __init__(self, api_key, sender=None):
        if not api_key:
            raise ValueError('SMS_API_KEY تنظیم نشده است.')
        self.api_key = api_key
        self.sender = sender

    def send_sms(self, phone, message):
        url = f'https://api.kavenegar.com/v1/{self.api_key}/sms/send.json'
        params = {'receptor': phone, 'message': message}
        if self.sender:
            params['sender'] = self.sender
        data = urllib.parse.urlencode(params).encode()
        with urllib.request.urlopen(url, data=data, timeout=10) as resp:
            body = json.loads(resp.read().decode() or '{}')
        status = (body.get('return') or {}).get('status')
        if status != 200:
            raise RuntimeError(f'Kavenegar error: {body.get("return")}')
