"""
کاردکس کالا، اصلاح موجودی، و ورود/خروج فهرست کالاها به‌صورت CSV.
"""
import csv
from datetime import datetime, time

from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from config.permissions import InventoryPermission
from inventory_app.models import Product, ProductOrder, ProductType, StockAdjustment, StockEntry
from inventory_app.serializers.product import ProductReadSerializer, StockAdjustmentSerializer
from inventory_app.services import adjust_stock


class ProductAdjustAPIView(APIView):
    """
    POST inventory/products/<pk>/adjust/
    { "counted": 12 } یا { "delta": -2 }, "reason": "damaged", "note": "..."
    """
    permission_classes = [InventoryPermission]

    def post(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        counted = request.data.get('counted')
        delta = request.data.get('delta')
        try:
            counted = int(counted) if counted not in (None, '') else None
            delta = int(delta) if delta not in (None, '') else None
        except (TypeError, ValueError):
            return Response({'detail': 'عدد نامعتبر است.'}, status=400)
        if counted is None and delta is None:
            return Response({'detail': 'موجودی شمارش‌شده یا مقدار تغییر را وارد کنید.'}, status=400)
        if counted is not None and counted < 0:
            return Response({'counted': 'موجودی نمی‌تواند منفی باشد.'}, status=400)
        adj = adjust_stock(
            product, new_stock=counted, delta=delta,
            reason=request.data.get('reason') or 'count',
            note=request.data.get('note') or '',
            user=request.user,
        )
        product.refresh_from_db()
        return Response({
            'product': ProductReadSerializer(product).data,
            'adjustment': StockAdjustmentSerializer(adj).data if adj else None,
        })


class StockAdjustmentListAPIView(ListAPIView):
    serializer_class = StockAdjustmentSerializer
    permission_classes = [InventoryPermission]

    def get_queryset(self):
        qs = StockAdjustment.objects.select_related('product', 'created_by__profile')
        product = self.request.query_params.get('product')
        if product:
            qs = qs.filter(product_id=product)
        return qs


def _plate(car):
    if not car:
        return None
    return f"{car.plate_first:02d} {car.plate_letter} {car.plate_second:03d} - {car.plate_region:02d}"


class ProductLedgerAPIView(APIView):
    """
    GET inventory/products/<pk>/ledger/
    کاردکس: همه‌ی ورود و خروج‌های کالا به ترتیب زمان با مانده‌ی پس از هر حرکت.
    «موجودی اولیه» = موجودی فعلی منهای جمع حرکات ثبت‌شده (موجودی پیش از راه‌اندازی سیستم).
    """
    permission_classes = [InventoryPermission]

    def get(self, request, pk):
        product = get_object_or_404(Product, pk=pk)
        rows = []

        for e in StockEntry.objects.filter(product=product).select_related('supplier_ref'):
            rows.append({
                'kind': 'in',
                'date': e.created_at,
                'qty': e.quantity,
                'unit_price': e.unit_purchase_price,
                'title': 'ورود کالا' + (f' — {e.supplier_ref.name if e.supplier_ref else e.supplier}' if (e.supplier_ref or e.supplier) else ''),
                'note': e.description or '',
                'ref': {'type': 'stock_entry', 'id': e.id},
            })

        orders = (
            ProductOrder.objects.filter(product=product, affects_stock=True)
            .prefetch_related('visits__car')
        )
        for o in orders:
            visit = next(iter(o.visits.all()), None)
            if visit and visit.status == 'cancelled':
                continue  # کالای ویزیت لغوشده به انبار برگشته است
            rows.append({
                'kind': 'out',
                'date': o.created_at,
                'qty': -o.quantity,
                'unit_price': o.effective_unit_price,
                'title': 'فروش در ویزیت' + (f' #{visit.id}' if visit else ''),
                'note': _plate(visit.car) if visit else '',
                'ref': {'type': 'visit', 'id': visit.id} if visit else None,
            })

        for a in StockAdjustment.objects.filter(product=product).select_related('created_by__profile'):
            rows.append({
                'kind': 'adjust',
                'date': a.created_at,
                'qty': a.delta,
                'unit_price': None,
                'title': f'اصلاح موجودی — {a.get_reason_display()}',
                'note': a.note,
                'ref': {'type': 'adjustment', 'id': a.id},
            })

        rows.sort(key=lambda r: r['date'])
        opening = product.stock - sum(r['qty'] for r in rows)
        balance = opening
        for r in rows:
            balance += r['qty']
            r['balance'] = balance

        total_in = sum(r['qty'] for r in rows if r['kind'] == 'in')
        total_out = -sum(r['qty'] for r in rows if r['kind'] == 'out')
        total_adjust = sum(r['qty'] for r in rows if r['kind'] == 'adjust')
        last_sale = max((r['date'] for r in rows if r['kind'] == 'out'), default=None)

        rows.reverse()  # جدیدترین بالا
        return Response({
            'product': ProductReadSerializer(product).data,
            'opening_stock': opening,
            'current_stock': product.stock,
            'total_in': total_in,
            'total_out': total_out,
            'total_adjust': total_adjust,
            'last_sale': last_sale,
            'rows': rows,
        })


# ─── CSV ────────────────────────────────────────────────────────────────────

_FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')

PRODUCT_CSV_COLUMNS = [
    ('name', 'نام کالا'),
    ('code', 'کد کالا'),
    ('barcode', 'بارکد'),
    ('product_type', 'دسته'),
    ('location', 'محل نگهداری'),
    ('stock', 'موجودی'),
    ('purchase_price', 'قیمت خرید'),
    ('selling_price', 'قیمت فروش'),
    ('reorder_level', 'حد سفارش'),
    ('description', 'توضیحات'),
]


class ProductExportCSVAPIView(APIView):
    permission_classes = [InventoryPermission]

    def get(self, request):
        resp = HttpResponse(content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="products.csv"'
        resp.write('﻿')  # BOM تا اکسل فارسی را درست نشان دهد
        w = csv.writer(resp)
        w.writerow([label for _, label in PRODUCT_CSV_COLUMNS])
        for p in Product.objects.select_related('product_type').order_by('name'):
            w.writerow([
                p.name, p.code, p.barcode, p.product_type.name if p.product_type else '', p.location,
                p.stock, p.purchase_price if p.purchase_price is not None else '',
                p.selling_price, p.reorder_level if p.reorder_level is not None else '',
                p.description or '',
            ])
        return resp


def _int_or_none(v, field, errors, minimum=0):
    if v in (None, ''):
        return None
    try:
        n = int(str(v).replace(',', '').strip())
    except (TypeError, ValueError):
        errors.append(f'«{field}» عدد نیست.')
        return None
    if n < minimum:
        errors.append(f'«{field}» نمی‌تواند منفی باشد.')
        return None
    return n


class ProductImportAPIView(APIView):
    """
    POST inventory/products/import/
    { "rows": [{name, code, barcode, product_type, location, stock, purchase_price, selling_price,
                reorder_level, description}], "dry_run": true|false }

    کالا با «کد» (اگر داشت) وگرنه با نام دقیق پیدا می‌شود؛ پیدا شد → به‌روزرسانی فیلدهای پرشده،
    نبود → ساخت کالای جدید. تغییر موجودی کالای موجود به‌صورت اصلاحیه‌ی «انبارگردانی» ثبت می‌شود.
    """
    permission_classes = [InventoryPermission]

    def post(self, request):
        rows = request.data.get('rows')
        dry_run = bool(request.data.get('dry_run'))
        if not isinstance(rows, list) or not rows:
            return Response({'detail': 'هیچ ردیفی ارسال نشده است.'}, status=400)
        if len(rows) > 2000:
            return Response({'detail': 'حداکثر ۲۰۰۰ ردیف در هر بار.'}, status=400)

        results = []
        created = updated = 0
        with transaction.atomic():
            sid = transaction.savepoint()
            for i, raw in enumerate(rows):
                raw = raw if isinstance(raw, dict) else {}
                errors = []
                name = str(raw.get('name') or '').strip()
                code = str(raw.get('code') or '').strip()
                barcode = str(raw.get('barcode') or '').strip().translate(_FA_DIGITS)
                if not name:
                    errors.append('نام کالا خالی است.')
                stock = _int_or_none(raw.get('stock'), 'موجودی', errors)
                purchase = _int_or_none(raw.get('purchase_price'), 'قیمت خرید', errors)
                selling = _int_or_none(raw.get('selling_price'), 'قیمت فروش', errors)
                reorder = _int_or_none(raw.get('reorder_level'), 'حد سفارش', errors)

                existing = None
                if code:
                    existing = Product.objects.filter(code__iexact=code).first()
                if existing is None and barcode:
                    existing = Product.objects.filter(barcode__iexact=barcode).first()
                if existing is None and name:
                    existing = Product.objects.filter(name__iexact=name).first()
                if existing is None and selling is None and not errors:
                    errors.append('برای کالای جدید قیمت فروش لازم است.')

                if barcode and not errors:
                    other = Product.objects.filter(barcode__iexact=barcode)
                    if existing is not None:
                        other = other.exclude(pk=existing.pk)
                    other = other.first()
                    if other is not None:
                        errors.append(f'بارکد «{barcode}» قبلاً به کالای «{other.name}» داده شده است.')

                if errors:
                    results.append({'row': i, 'status': 'error', 'errors': errors})
                    continue

                type_name = str(raw.get('product_type') or '').strip()
                ptype = None
                if type_name:
                    ptype = ProductType.objects.filter(name__iexact=type_name).first() \
                        or ProductType.objects.create(name=type_name)

                if existing:
                    p = existing
                    p.name = name or p.name
                    if code:
                        p.code = code
                    if barcode:
                        p.barcode = barcode
                    if raw.get('location') not in (None, ''):
                        p.location = str(raw['location']).strip()
                    if ptype:
                        p.product_type = ptype
                    if selling is not None:
                        p.selling_price = selling
                    if purchase is not None:
                        p.purchase_price = purchase
                    if reorder is not None:
                        p.reorder_level = reorder
                    if raw.get('description') not in (None, ''):
                        p.description = str(raw['description'])
                    p.save()
                    if stock is not None and stock != p.stock:
                        adjust_stock(p, new_stock=stock, reason='count', note='ورود از فایل', user=request.user)
                    updated += 1
                    results.append({'row': i, 'status': 'updated', 'id': p.id, 'name': p.name})
                else:
                    p = Product.objects.create(
                        name=name, code=code, barcode=barcode, location=str(raw.get('location') or '').strip(),
                        product_type=ptype, selling_price=selling, purchase_price=purchase,
                        stock=stock or 0, reorder_level=reorder,
                        description=str(raw.get('description') or '') or None,
                    )
                    created += 1
                    results.append({'row': i, 'status': 'created', 'id': p.id, 'name': p.name})

            error_count = sum(1 for r in results if r['status'] == 'error')
            if dry_run:
                transaction.savepoint_rollback(sid)
            else:
                transaction.savepoint_commit(sid)

        return Response({
            'dry_run': dry_run,
            'created': created,
            'updated': updated,
            'errors': error_count,
            'results': results,
        })
