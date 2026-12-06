"""
تشخیص پلاک سمت سرور (اختیاری).

اگر PLATE_RECOGNIZER_TOKEN تنظیم شده باشد، تصویر به سرویس Plate Recognizer
(با منطقه‌ی ir) فرستاده می‌شود. در غیر این صورت endpoint غیرفعال است و فرانت فقط
از تشخیص آفلاین داخل مرورگر استفاده می‌کند.
توجه: با فعال کردن این گزینه، عکس پلاک به یک سرویس خارجی ارسال می‌شود.
"""
import json
import re
import urllib.request
import uuid

from django.conf import settings
from rest_framework.response import Response
from rest_framework.views import APIView

from config.permissions import GaragePermission

PERSIAN_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

# نگاشت تقریبیِ حروف لاتین (خروجی سرویس‌های بین‌المللی) به حرف پلاک ایران
LATIN_TO_PERSIAN = {
    'alef': 'الف', 'a': 'الف', 'b': 'ب', 'p': 'پ', 't': 'ت', 'th': 'ث', 'j': 'ج', 'd': 'د',
    'z': 'ز', 'zh': 'ژ', 's': 'س', 'sh': 'ش', 'sad': 'ص', 'ta': 'ط', 'ein': 'ع', 'f': 'ف',
    'q': 'ق', 'k': 'ک', 'g': 'گ', 'l': 'ل', 'm': 'م', 'n': 'ن', 'v': 'و', 'w': 'و', 'h': 'ه', 'y': 'ی',
}


def _multipart(fields, file_field, filename, content, content_type):
    boundary = uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    body += (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f'Content-Type: {content_type}\r\n\r\n'
    ).encode()
    body += content + f'\r\n--{boundary}--\r\n'.encode()
    return bytes(body), f'multipart/form-data; boundary={boundary}'


def parse_plate_text(text):
    """متن پلاک (مثلاً «12b34567» یا «۱۲ب۳۴۵۶۷») → اجزای پلاک ایران؛ حرف ممکن است نامطمئن باشد."""
    t = (text or '').translate(PERSIAN_DIGITS).strip().lower()
    m = re.match(r'^(\d{2})\s*([^\d\s]+)\s*(\d{3})\s*-?\s*(\d{2})?$', t)
    if not m:
        return None
    letter_raw = m.group(2)
    letter = LATIN_TO_PERSIAN.get(letter_raw, letter_raw if not letter_raw.isascii() else '')
    if letter_raw in ('d', 's') and letter_raw.upper() in ('D', 'S'):
        letter_certain = False
    else:
        letter_certain = bool(letter) and not letter_raw.isascii()
    return {
        'twoDigits': m.group(1),
        'letter': letter,
        'threeDigits': m.group(3),
        'region': m.group(4) or '',
        'letter_certain': letter_certain,
    }


class PlateRecognizeAPIView(APIView):
    permission_classes = [GaragePermission]

    def get(self, request):
        return Response({'enabled': bool(getattr(settings, 'PLATE_RECOGNIZER_TOKEN', ''))})

    def post(self, request):
        token = getattr(settings, 'PLATE_RECOGNIZER_TOKEN', '')
        if not token:
            return Response({'detail': 'تشخیص سمت سرور فعال نیست.'}, status=501)
        image = request.FILES.get('image')
        if image is None or image.size > 5 * 1024 * 1024:
            return Response({'image': 'تصویر (حداکثر ۵ مگابایت) لازم است.'}, status=400)
        body, ctype = _multipart({'regions': 'ir'}, 'upload', 'plate.jpg', image.read(), image.content_type or 'image/jpeg')
        req = urllib.request.Request(
            'https://api.platerecognizer.com/v1/plate-reader/',
            data=body,
            headers={'Authorization': f'Token {token}', 'Content-Type': ctype},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode() or '{}')
        except Exception:
            return Response({'detail': 'سرویس تشخیص پلاک در دسترس نیست.'}, status=502)
        candidates = []
        for r in data.get('results', [])[:3]:
            for c in ([{'plate': r.get('plate'), 'score': r.get('score')}] + (r.get('candidates') or []))[:3]:
                parsed = parse_plate_text(c.get('plate'))
                if parsed:
                    candidates.append({**parsed, 'score': c.get('score')})
        return Response({'candidates': candidates})
