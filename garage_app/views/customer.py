"""
فهرست مشتریان (CRM): مجموع خرید، بدهی، تعداد مراجعه، آخرین مراجعه و دسته‌بندی
(جدید، وفادار، ویژه، در خطر ریزش، از دست رفته) + جزئیات، ویرایش و خروجی اکسل.
"""
import csv
import re
from datetime import timedelta

from django.db.models import F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from accounting_app.models import Payment
from auth_app.models import Profile, User
from config.permissions import GaragePermission
from garage_app.models import Car, ServiceOrder, Visit
from inventory_app.models import ProductOrder

SEGMENT_LABEL = {
    'vip': 'ویژه',
    'loyal': 'وفادار',
    'regular': 'عادی',
    'new': 'جدید',
    'at_risk': 'در خطر ریزش',
    'lost': 'از دست رفته',
    'no_visit': 'بدون مراجعه',
}
AT_RISK_MIN_DAYS = 120
LOST_DAYS = 365


def _norm(s):
    return (s or '').replace('ي', 'ی').replace('ك', 'ک').replace('‌', ' ').strip().lower()


def _to_en_digits(s):
    return (s or '').translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789'))


def _plate(c):
    return f"{c['plate_first']:02d} {c['plate_letter']} {c['plate_second']:03d} - {c['plate_region']:02d}"


def visit_money_rows(visit_filter=Q()):
    """مبلغ و پرداختِ هر ویزیت (غیرلغو) با یک کوئری."""
    svc = (ServiceOrder.objects.filter(visits=OuterRef('pk')).values('visits')
           .annotate(t=Sum('price')).values('t'))
    prod = (ProductOrder.objects.filter(visits=OuterRef('pk')).values('visits')
            .annotate(t=Sum(F('quantity') * Coalesce(F('unit_price'), F('product__selling_price'), Value(0))))
            .values('t'))
    paid = (Payment.objects.filter(visit=OuterRef('pk'))
            .filter(Q(cheque__isnull=True) | ~Q(cheque__status__in=['bounced', 'cancelled']))
            .values('visit').annotate(t=Sum('amount')).values('t'))
    rows = (
        # صاحب حساب: مالک خودرو، یا مشتریِ فروش مستقیم
        Visit.objects.filter(visit_filter).exclude(status='cancelled')
        .annotate(owner=Coalesce(F('car__owner_id'), F('customer_id'))).filter(owner__isnull=False)
        .annotate(svc=Coalesce(Subquery(svc), Value(0)), prod=Coalesce(Subquery(prod), Value(0)),
                  paid_sum=Coalesce(Subquery(paid), Value(0)))
        .values('id', 'owner', 'created_at', 'status', 'discount', 'tax_percent', 'svc', 'prod', 'paid_sum')
    )
    out = []
    for r in rows:
        taxable = max(r['svc'] + r['prod'] - (r['discount'] or 0), 0)
        total = taxable + taxable * (r['tax_percent'] or 0) // 100
        out.append({'owner_id': r['owner'], 'created_at': r['created_at'], 'total': total, 'paid': r['paid_sum'],
                    'delivered': r['status'] == 'delivered'})
    return out


def customer_rows():
    now = timezone.now()
    users = (
        # مشتری = مالک خودرو یا کسی که از فروش مستقیم خرید کرده
        User.objects.filter(Q(car__isnull=False) | Q(counter_visits__isnull=False), is_staff=False).distinct()
        .select_related('profile').only('id', 'phone', 'date_joined', 'profile__first_name', 'profile__last_name',
                                        'profile__tags', 'profile__sms_opt_out', 'profile__notes')
    )
    rows = {}
    for u in users:
        prof = getattr(u, 'profile', None)
        name = ' '.join(filter(None, [getattr(prof, 'first_name', None), getattr(prof, 'last_name', None)]))
        rows[u.id] = {
            'id': str(u.id), 'phone': u.phone, 'name': name,
            'tags': (prof.tags if prof else []) or [], 'sms_opt_out': bool(prof and prof.sms_opt_out),
            'has_notes': bool(prof and prof.notes),
            'cars': [], 'visit_count': 0, 'total_spent': 0, 'total_paid': 0, 'balance': 0,
            'first_visit': None, 'last_visit': None, '_dates': [],
        }
    for c in Car.objects.filter(owner_id__in=rows.keys()).values(
            'id', 'owner_id', 'plate_first', 'plate_letter', 'plate_second', 'plate_region', 'model__model', 'model__make'):
        rows[c['owner_id']]['cars'].append({
            'id': c['id'], 'plate': _plate(c),
            'model': ' '.join(filter(None, [c['model__make'], c['model__model']])) or None,
        })
    for v in visit_money_rows():
        r = rows.get(v['owner_id'])
        if not r:
            continue
        r['visit_count'] += 1
        r['total_spent'] += v['total']
        r['total_paid'] += v['paid']
        # بدهی فقط از ویزیت‌های تحویل‌شده؛ خودرویی که هنوز در تعمیرگاه است بدهکار حساب نمی‌شود
        if v['delivered']:
            r['balance'] += v['total'] - v['paid']
        r['_dates'].append(v['created_at'])

    spenders = sorted((r['total_spent'] for r in rows.values() if r['total_spent'] > 0), reverse=True)
    vip_cut = spenders[max(len(spenders) // 10 - 1, 0)] if len(spenders) >= 10 else None

    for r in rows.values():
        dates = sorted(r.pop('_dates'))
        if dates:
            r['first_visit'], r['last_visit'] = dates[0], dates[-1]
            gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
            r['avg_interval_days'] = round(sum(gaps) / len(gaps)) if gaps else None
            r['days_since_last'] = (now - dates[-1]).days
        else:
            r['avg_interval_days'] = None
            r['days_since_last'] = None
        r['segment'] = _segment(r, vip_cut)
        r['segment_label'] = SEGMENT_LABEL[r['segment']]
    return list(rows.values())


def _segment(r, vip_cut):
    if not r['visit_count']:
        return 'no_visit'
    days = r['days_since_last']
    if days > LOST_DAYS:
        return 'lost'
    if days > max(AT_RISK_MIN_DAYS, int((r['avg_interval_days'] or 0) * 1.5)):
        return 'at_risk'
    if vip_cut is not None and r['total_spent'] >= vip_cut and r['visit_count'] >= 2:
        return 'vip'
    if r['visit_count'] >= 3:
        return 'loyal'
    if r['visit_count'] == 1:
        return 'new'
    return 'regular'


SORTS = {
    'last_visit': lambda r: (r['last_visit'] is not None, r['last_visit'] or 0),
    'total_spent': lambda r: r['total_spent'],
    'balance': lambda r: r['balance'],
    'visit_count': lambda r: r['visit_count'],
    'days_since_last': lambda r: r['days_since_last'] if r['days_since_last'] is not None else -1,
    'name': lambda r: r['name'] or '￿',
}


def filter_rows(rows, params):
    q = _norm(_to_en_digits(params.get('q', '')))
    if q:
        digits = re.sub(r'\D', '', q)
        def match(r):
            hay = _norm(' '.join([r['name'], r['phone'], ' '.join(c['plate'] + ' ' + (c['model'] or '') for c in r['cars']),
                                  ' '.join(r['tags'])]))
            plate_digits = ' '.join(re.sub(r'\D', '', c['plate']) for c in r['cars'])
            return q in hay or (len(digits) >= 3 and (digits in r['phone'] or digits in plate_digits))
        rows = [r for r in rows if match(r)]
    seg = params.get('segment')
    if seg:
        rows = [r for r in rows if r['segment'] in seg.split(',')]
    if params.get('debt') == '1':
        rows = [r for r in rows if r['balance'] > 0]
    if params.get('tag'):
        rows = [r for r in rows if params['tag'] in r['tags']]
    try:
        inactive = int(params.get('inactive_days') or 0)
    except ValueError:
        inactive = 0
    if inactive:
        rows = [r for r in rows if r['days_since_last'] is not None and r['days_since_last'] >= inactive]
    sort = params.get('ordering', '-last_visit')
    key = SORTS.get(sort.lstrip('-'), SORTS['last_visit'])
    return sorted(rows, key=key, reverse=sort.startswith('-'))


class CustomerListAPIView(APIView):
    """
    GET garage/customers/?q=&segment=vip,loyal&debt=1&tag=&inactive_days=&ordering=-total_spent&page=1&page_size=30
    """
    permission_classes = [GaragePermission]

    def get(self, request):
        all_rows = customer_rows()
        rows = filter_rows(all_rows, request.query_params)
        try:
            page = max(1, int(request.query_params.get('page', 1)))
            size = min(200, max(1, int(request.query_params.get('page_size', 30))))
        except ValueError:
            page, size = 1, 30
        month_ago = timezone.now() - timedelta(days=30)
        segments = {}
        for r in all_rows:
            segments[r['segment']] = segments.get(r['segment'], 0) + 1
        tags = sorted({t for r in all_rows for t in r['tags']})
        return Response({
            'count': len(rows),
            'page': page,
            'results': rows[(page - 1) * size: page * size],
            'stats': {
                'total': len(all_rows),
                'segments': segments,
                'active_90': sum(1 for r in all_rows if r['days_since_last'] is not None and r['days_since_last'] <= 90),
                'with_debt': sum(1 for r in all_rows if r['balance'] > 0),
                'receivables': sum(r['balance'] for r in all_rows if r['balance'] > 0),
                'new_30': sum(1 for r in all_rows if r['first_visit'] and r['first_visit'] >= month_ago),
                'total_spent': sum(r['total_spent'] for r in all_rows),
            },
            'tags': tags,
            'segment_labels': SEGMENT_LABEL,
        })


class CustomerExportAPIView(APIView):
    permission_classes = [GaragePermission]

    def get(self, request):
        rows = filter_rows(customer_rows(), request.query_params)
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="customers.csv"'
        resp.write('﻿')
        w = csv.writer(resp)
        w.writerow(['نام', 'موبایل', 'خودروها', 'دسته', 'تعداد مراجعه', 'مجموع خرید', 'پرداخت‌شده', 'بدهی',
                    'آخرین مراجعه', 'روز از آخرین مراجعه', 'برچسب‌ها'])
        for r in rows:
            w.writerow([
                r['name'], r['phone'], ' | '.join(c['plate'] for c in r['cars']), r['segment_label'], r['visit_count'],
                r['total_spent'], r['total_paid'], r['balance'],
                timezone.localtime(r['last_visit']).date().isoformat() if r['last_visit'] else '',
                r['days_since_last'] if r['days_since_last'] is not None else '', ' '.join(r['tags']),
            ])
        return resp


class CustomerDetailAPIView(APIView):
    """GET / PATCH garage/customers/<uuid>/  (نام، موبایل، یادداشت، برچسب‌ها، عدم دریافت پیامک)"""
    permission_classes = [GaragePermission]

    def _payload(self, user):
        from garage_app.serializers.car import CarReadSerializer
        from garage_app.views.visit import visit_queryset
        from notifications_app.models import NotificationLog

        prof, _ = Profile.objects.get_or_create(user=user)
        row = next((r for r in customer_rows() if r['id'] == str(user.id)), None)
        visits = []
        for v in visit_queryset().filter(Q(car__owner=user) | Q(customer=user))[:200]:
            visits.append({
                'id': v.id, 'created_at': v.created_at, 'status': v.status, 'is_imported': v.is_imported,
                'invoice_number': v.invoice_number, 'car_id': v.car_id,
                'plate': f'{v.car.plate_first:02d} {v.car.plate_letter} {v.car.plate_second:03d} - {v.car.plate_region:02d}' if v.car else ('فروش مستقیم' if v.kind == 'counter' else ''),
                'items': [so.title or (so.service.title if so.service else '') for so in v.service_orders.all()]
                + [po.product.name if po.product else (po.title or '') for po in v.product_orders.all()],
                'total_amount': v.total_amount if v.status != 'cancelled' else 0,
                'paid_amount': v.paid_amount, 'balance': v.balance if v.status != 'cancelled' else 0,
                'current_mileage': v.current_mileage,
            })
        sms = NotificationLog.objects.filter(recipient=user.phone).values(
            'id', 'kind', 'message', 'status', 'created_at')[:30]
        return {
            'id': str(user.id), 'phone': user.phone,
            'first_name': prof.first_name or '', 'last_name': prof.last_name or '',
            'notes': prof.notes, 'tags': prof.tags or [], 'sms_opt_out': prof.sms_opt_out,
            'date_joined': user.date_joined,
            'summary': row,
            'cars': CarReadSerializer(Car.objects.filter(owner=user).select_related('model', 'owner__profile'), many=True).data,
            'visits': visits,
            'sms': list(sms),
        }

    def get(self, request, pk):
        user = get_object_or_404(User, pk=pk, is_staff=False)
        return Response(self._payload(user))

    def patch(self, request, pk):
        user = get_object_or_404(User, pk=pk, is_staff=False)
        prof, _ = Profile.objects.get_or_create(user=user)
        d = request.data
        errors = {}
        if 'phone' in d:
            phone = _to_en_digits(str(d.get('phone') or '')).strip()
            if not re.fullmatch(r'09\d{9}', phone):
                errors['phone'] = 'شماره موبایل باید ۱۱ رقم و با ۰۹ شروع شود.'
            elif User.objects.filter(phone=phone).exclude(pk=user.pk).exists():
                errors['phone'] = 'این شماره برای مشتری دیگری ثبت شده است.'
            else:
                user.phone = phone
        if 'tags' in d:
            tags = d.get('tags') or []
            if not isinstance(tags, list):
                errors['tags'] = 'برچسب‌ها باید فهرست باشد.'
            else:
                prof.tags = sorted({str(t).strip()[:30] for t in tags if str(t).strip()})[:20]
        if errors:
            return Response(errors, status=400)
        for f in ('first_name', 'last_name'):
            if f in d:
                setattr(prof, f, (str(d.get(f) or '').strip())[:30] or None)
        if 'notes' in d:
            prof.notes = str(d.get('notes') or '')
        if 'sms_opt_out' in d:
            prof.sms_opt_out = bool(d.get('sms_opt_out'))
        user.save(update_fields=['phone'])
        prof.save()
        return Response(self._payload(user))
