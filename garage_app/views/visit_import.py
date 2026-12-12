"""
ورود سوابق قدیمی (ویزیت‌هایی که پیش از راه‌اندازی سیستم انجام شده‌اند).

POST garage/visits/import/
{
  "dry_run": true|false,
  "rows": [{
    "date": "2024-05-01",                      # الزامی (میلادی؛ فرانت از شمسی تبدیل می‌کند)
    "plate_first": 12, "plate_letter": "ب", "plate_second": 345, "plate_region": 67,
    "owner_phone": "0912...", "owner_first_name": "", "owner_last_name": "",
    "car_model": "پژو ۲۰۶", "manufacturing_year": 1395,
    "mileage": 120000, "next_mileage": 125000,
    "services": [{"title": "تعویض روغن", "price": 350000,
                  "service_id": null,                 # سرویس فهرست؛ یا:
                  "new_service": false, "category": "روغن"}],   # ساخت سرویس جدید در فهرست با این دسته
    "parts": [{"title": "فیلتر روغن", "product_id": null, "quantity": 1, "unit_price": 150000,
               "unit_purchase_price": null,          # قیمت خرید آن موقع (اختیاری؛ برای سود همان ماه)
               "new_product": false, "category": "فیلتر روغن"}],  # ساخت کالای جدید (موجودی ۰، «فقط سوابق»)
    "discount": 0,
    "paid_amount": null,                       # خالی = تسویه‌ی کامل
    "payment_method": "cash",
    "description": ""
  }]
}

اصول:
- ویزیت با تاریخ خودش ثبت می‌شود (created_at / delivered_at / تاریخ سفارش‌ها و پرداخت)
  تا گزارش‌های ماه‌های گذشته، پرونده‌ی خودرو و بدهکاران درست شوند.
- وضعیت «تحویل‌شده»، بدون پیامک، بدون شماره فاکتور، و بدون کسر از موجودی فعلی انبار.
- اگر برای همین خودرو در همان روز سابقه‌ی واردشده وجود داشته باشد، تکراری حساب و رد می‌شود.
- اطلاعات خودرو/مالک فقط اگر خالی باشند تکمیل می‌شوند.
- قیمت هر ردیف همان قیمتِ آن موقع است (نه قیمت فعلی فهرست). کالای انتخاب‌شده از انبار کم نمی‌شود.
- سرویس/کالایی که در فهرست نیست می‌تواند همان‌جا با دسته‌اش ساخته شود؛ کالای جدید با موجودی ۰ و
  «فقط سوابق» ساخته می‌شود (در لیست خرید نمی‌آید تا وقتی برایش موجودی وارد شود).
- عنوانی که دقیقاً هم‌نام یک سرویس/کالای فهرست است خودکار به آن وصل می‌شود (برای گزارش دسته‌ها).
"""
from datetime import date as date_cls, datetime, time

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting_app.models import Payment
from accounting_app.models.transaction import PaymentMethod
from auth_app.models import Profile, User
from config.permissions import PaymentPermission
from garage_app.models import Car, CarModel, Service, ServiceCategory, ServiceOrder, Visit
from garage_app.serializers.visit import sync_car_from_visit
from inventory_app.categories import clean_name, get_or_create_by_name, name_key
from inventory_app.models import Product, ProductOrder, ProductType

MAX_ROWS = 2000
PLATE_LETTERS = {k for k, _ in Car.PLATE_LETTERS}
IMPORT_METHODS = {PaymentMethod.CASH, PaymentMethod.CARD, PaymentMethod.TRANSFER}
FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')


class RowError(Exception):
    def __init__(self, errors):
        self.errors = errors


def _num(value, label, errors, *, minimum=0, maximum=None, required=False):
    if value in (None, ''):
        if required:
            errors.append(f'«{label}» خالی است.')
        return None
    try:
        n = int(str(value).translate(FA_DIGITS).replace(',', '').replace('٬', '').strip())
    except (TypeError, ValueError):
        errors.append(f'«{label}» عدد نیست.')
        return None
    if n < minimum or (maximum is not None and n > maximum):
        errors.append(f'«{label}» خارج از محدوده است.')
        return None
    return n


def _text(value, limit=None):
    s = str(value or '').strip()
    return s[:limit] if limit else s


def _flag(value):
    return value is True or str(value).lower() in ('1', 'true', 'yes')


def _match(items, attr, title):
    """فهرست (کش‌شده) سرویس/کالا با نام یکسان‌سازی‌شده؛ None اگر نبود."""
    key = name_key(title)
    return next((o for o in items if name_key(getattr(o, attr)) == key), None) if key else None


def parse_row(raw, today):
    """اعتبارسنجی یک ردیف؛ خروجی دیکشنری تمیز یا RowError."""
    errors = []
    if not isinstance(raw, dict):
        raise RowError(['ردیف نامعتبر است.'])

    # تاریخ
    day = None
    d = _text(raw.get('date'))
    if not d:
        errors.append('تاریخ خالی است.')
    else:
        try:
            day = date_cls.fromisoformat(d.translate(FA_DIGITS)[:10])
        except ValueError:
            errors.append('تاریخ نامعتبر است.')
        else:
            if day > today:
                errors.append('تاریخ در آینده است.')
            elif day.year < 2000:
                errors.append('تاریخ خیلی قدیمی است؛ تبدیل شمسی را بررسی کنید.')

    # پلاک
    plate = {
        'plate_first': _num(raw.get('plate_first'), 'دو رقم اول پلاک', errors, minimum=1, maximum=99, required=True),
        'plate_letter': _text(raw.get('plate_letter')),
        'plate_second': _num(raw.get('plate_second'), 'سه رقم پلاک', errors, minimum=1, maximum=999, required=True),
        'plate_region': _num(raw.get('plate_region'), 'کد شهر پلاک', errors, minimum=1, maximum=99, required=True),
    }
    if plate['plate_letter'] == 'ا':
        plate['plate_letter'] = 'الف'
    if plate['plate_letter'] not in PLATE_LETTERS:
        errors.append('حرف پلاک نامعتبر است.')

    phone = _text(raw.get('owner_phone')).translate(FA_DIGITS).replace(' ', '').replace('-', '')
    if phone.startswith('+98'):
        phone = '0' + phone[3:]
    elif phone.startswith('98') and len(phone) == 12:
        phone = '0' + phone[2:]
    if phone and not (len(phone) == 11 and phone.startswith('09') and phone.isdigit()):
        errors.append('شماره موبایل مالک نامعتبر است.')

    services = []
    for i, s in enumerate(raw.get('services') or []):
        if not isinstance(s, dict):
            continue
        title = clean_name(_text(s.get('title'), 100))
        service = None
        sid = s.get('service_id')
        if sid not in (None, ''):
            service = Service.objects.filter(pk=sid).first()
            if not service:
                errors.append(f'سرویس ردیف {i + 1} در فهرست پیدا نشد.')
        price = _num(s.get('price'), f'مبلغ سرویس {i + 1}', errors, required=True)
        if not title and not service and price is None:
            continue
        new = _flag(s.get('new_service')) and not service
        if new and not title:
            errors.append(f'نام سرویس جدید ردیف {i + 1} خالی است.')
        services.append({'title': title or (service.title if service else 'سرویس'), 'price': price or 0,
                         'service': service, 'new': new, 'category': clean_name(_text(s.get('category'), 100))})

    parts = []
    for i, p in enumerate(raw.get('parts') or []):
        if not isinstance(p, dict):
            continue
        title = _text(p.get('title'), 150)
        product = None
        pid = p.get('product_id')
        if pid not in (None, ''):
            product = Product.objects.filter(pk=pid).first()
            if not product:
                errors.append(f'کالای ردیف قطعه {i + 1} پیدا نشد.')
        qty = _num(p.get('quantity'), f'تعداد قطعه {i + 1}', errors, minimum=1) or 1
        unit = _num(p.get('unit_price'), f'قیمت قطعه {i + 1}', errors)
        if unit is None and product:
            unit = product.selling_price
        if unit is None:
            if title or product:
                errors.append(f'قیمت قطعه {i + 1} خالی است.')
            continue
        if not title and not product:
            errors.append(f'نام قطعه {i + 1} خالی است.')
            continue
        cost = _num(p.get('unit_purchase_price'), f'قیمت خرید قطعه {i + 1}', errors)
        parts.append({'title': clean_name(title) or None, 'product': product, 'quantity': qty,
                      'unit_price': unit, 'unit_purchase_price': cost,
                      'new': _flag(p.get('new_product')) and not product,
                      'category': clean_name(_text(p.get('category'), 100))})

    if not services and not parts:
        errors.append('حداقل یک سرویس یا قطعه با مبلغ لازم است.')

    discount = _num(raw.get('discount'), 'تخفیف', errors) or 0
    paid = _num(raw.get('paid_amount'), 'مبلغ پرداختی', errors)
    method = _text(raw.get('payment_method')) or PaymentMethod.CASH
    if method not in IMPORT_METHODS:
        errors.append('روش پرداخت باید نقدی، کارت یا انتقال باشد.')

    total = sum(s['price'] for s in services) + sum(p['unit_price'] * p['quantity'] for p in parts) - discount
    if total < 0:
        errors.append('تخفیف از جمع فاکتور بیشتر است.')
    if paid is not None and paid > max(total, 0):
        errors.append('مبلغ پرداختی از جمع فاکتور بیشتر است.')

    if errors:
        raise RowError(errors)

    return {
        'day': day,
        'plate': plate,
        'phone': phone,
        'first_name': _text(raw.get('owner_first_name'), 30),
        'last_name': _text(raw.get('owner_last_name'), 30),
        'car_model': _text(raw.get('car_model'), 50),
        'year': _num(raw.get('manufacturing_year'), 'سال ساخت', [], minimum=1300, maximum=2100),
        'mileage': _num(raw.get('mileage'), 'کیلومتر', [], minimum=0),
        'next_mileage': _num(raw.get('next_mileage'), 'کیلومتر بعدی', [], minimum=0),
        'services': services,
        'parts': parts,
        'discount': discount,
        'total': total,
        'paid': total if paid is None else paid,
        'method': method,
        'description': _text(raw.get('description')),
    }


def _resolve_owner(phone, first_name, last_name):
    if not phone:
        return None
    user = User.objects.filter(phone=phone).first()
    if not user:
        # رمز تصادفی غیرقابل‌استفاده؛ مشتری‌های واردشده نیازی به ورود ندارند
        user = User(phone=phone)
        user.set_unusable_password()
        user.save()
    prof, _ = Profile.objects.get_or_create(user=user)
    changed = []
    if first_name and not prof.first_name:
        prof.first_name = first_name
        changed.append('first_name')
    if last_name and not prof.last_name:
        prof.last_name = last_name
        changed.append('last_name')
    if changed:
        prof.save(update_fields=changed)
    return user


def _resolve_model(name):
    if not name:
        return None
    return CarModel.objects.filter(model__iexact=name).first() or CarModel.objects.create(model=name)


def _service_for(s):
    """سرویس فهرست برای یک ردیف: انتخاب‌شده، هم‌نام موجود، یا (اگر خواسته شده) سرویس جدید."""
    if s['service']:
        return s['service']
    found = _match(Service.objects.all(), 'title', s['title'])
    if found or not s['new']:
        return found
    return Service.objects.create(
        title=s['title'], base_price=s['price'] or None,
        category=get_or_create_by_name(ServiceCategory, s['category']),
    )


def _product_for(p):
    """کالای فهرست برای یک ردیف؛ کالای جدید با موجودی ۰ و «فقط سوابق» (از انبار چیزی کم نمی‌شود)."""
    if p['product']:
        return p['product']
    found = _match(Product.objects.all(), 'name', p['title'])
    if found or not p['new']:
        return found
    return Product.objects.create(
        name=p['title'], selling_price=p['unit_price'], purchase_price=p['unit_purchase_price'],
        stock=0, stocked=False, product_type=get_or_create_by_name(ProductType, p['category']),
    )


def import_row(row, user):
    """ثبت یک ردیف معتبر؛ خروجی (status, visit|None, car)."""
    car = Car.objects.filter(**row['plate']).first()
    created_car = False
    if car is None:
        car = Car.objects.create(
            **row['plate'],
            owner=_resolve_owner(row['phone'], row['first_name'], row['last_name']),
            model=_resolve_model(row['car_model']),
            manufacturing_year=row['year'],
        )
        created_car = True
    else:
        # فقط جاهای خالی پر می‌شود
        fields = []
        if not car.owner_id and row['phone']:
            car.owner = _resolve_owner(row['phone'], row['first_name'], row['last_name'])
            fields.append('owner')
        elif car.owner_id and (row['first_name'] or row['last_name']):
            _resolve_owner(car.owner.phone, row['first_name'], row['last_name'])
        if not car.model_id and row['car_model']:
            car.model = _resolve_model(row['car_model'])
            fields.append('model')
        if not car.manufacturing_year and row['year']:
            car.manufacturing_year = row['year']
            fields.append('manufacturing_year')
        if fields:
            car.save(update_fields=fields)

    if not created_car and Visit.objects.filter(
        car=car, is_imported=True, created_at__date=row['day'],
    ).exists():
        return 'duplicate', None, car

    when = timezone.make_aware(datetime.combine(row['day'], time(12, 0)))
    visit = Visit.objects.create(
        car=car,
        status='delivered',
        is_imported=True,
        current_mileage=row['mileage'],
        next_mileage=row['next_mileage'],
        discount=row['discount'],
        description=row['description'] or None,
    )
    so_ids = []
    for s in row['services']:
        so = ServiceOrder.objects.create(title=s['title'], service=_service_for(s), price=s['price'], status='done')
        so_ids.append(so.id)
    po_ids = []
    for p in row['parts']:
        p['product'] = _product_for(p)
        po = ProductOrder.objects.create(
            product=p['product'], title=None if p['product'] else p['title'],
            quantity=p['quantity'], unit_price=p['unit_price'],
            unit_purchase_price=p['unit_purchase_price'] if p['unit_purchase_price'] is not None
            else (p['product'].purchase_price if p['product'] else None),
            affects_stock=False,
        )
        po_ids.append(po.id)
    if so_ids:
        visit.service_orders.set(so_ids)
        ServiceOrder.objects.filter(id__in=so_ids).update(created_at=when, updated_at=when)
    if po_ids:
        visit.product_orders.set(po_ids)
        ProductOrder.objects.filter(id__in=po_ids).update(created_at=when, updated_at=when)
    Visit.objects.filter(pk=visit.pk).update(created_at=when, delivered_at=when, updated_at=when)
    visit.refresh_from_db()

    if row['paid'] > 0:
        Payment.objects.create(
            visit=visit, amount=row['paid'], method=row['method'], paid_at=row['day'],
            description='ورود سوابق قبلی', created_by=user if user.is_authenticated else None,
        )
    sync_car_from_visit(visit)
    return 'created', visit, car


class VisitImportAPIView(APIView):
    # پذیرش و حسابدار هر دو می‌توانند سوابق را وارد کنند (هر دو مجاز به ثبت پرداخت‌اند)
    permission_classes = [PaymentPermission]

    def post(self, request):
        rows = request.data.get('rows')
        dry_run = bool(request.data.get('dry_run'))
        if not isinstance(rows, list) or not rows:
            return Response({'detail': 'هیچ ردیفی ارسال نشده است.'}, status=400)
        if len(rows) > MAX_ROWS:
            return Response({'detail': f'حداکثر {MAX_ROWS} ردیف در هر بار.'}, status=400)

        today = timezone.localdate()
        results = []
        counts = {'created': 0, 'duplicate': 0, 'error': 0}
        total_amount = 0
        total_paid = 0
        with transaction.atomic():
            outer = transaction.savepoint()
            for i, raw in enumerate(rows):
                try:
                    row = parse_row(raw, today)
                except RowError as e:
                    counts['error'] += 1
                    results.append({'row': i, 'status': 'error', 'errors': e.errors})
                    continue
                sid = transaction.savepoint()
                try:
                    status, visit, car = import_row(row, request.user)
                except (serializers.ValidationError, ValueError) as e:
                    transaction.savepoint_rollback(sid)
                    counts['error'] += 1
                    results.append({'row': i, 'status': 'error', 'errors': [str(e)]})
                    continue
                transaction.savepoint_commit(sid)
                counts[status] += 1
                if status == 'created':
                    total_amount += row['total']
                    total_paid += row['paid']
                results.append({
                    'row': i, 'status': status,
                    'visit_id': visit.id if visit and not dry_run else None,
                    'car_id': car.id if car and not dry_run else None,
                    'total': row['total'], 'paid': row['paid'],
                })
            if dry_run:
                transaction.savepoint_rollback(outer)
            else:
                transaction.savepoint_commit(outer)

        return Response({
            'dry_run': dry_run,
            **counts,
            'total_amount': total_amount,
            'total_paid': total_paid,
            'results': results,
        })
