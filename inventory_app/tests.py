from django.test import TestCase
from rest_framework.test import APIClient

from auth_app.models import User
from inventory_app.models import Product, StockAdjustment, StockEntry


class InventoryTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000000', password='x')
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.p = Product.objects.create(name='لنت جلو', code='BP-206', location='قفسه ۳',
                                        selling_price=800_000, purchase_price=600_000, stock=4, reorder_level=3)

    def test_editing_stock_creates_adjustment(self):
        res = self.client.patch(f'/inventory/products/{self.p.id}/',
                                {'stock': 2, 'adjust_reason': 'damaged', 'adjust_note': 'شکسته'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        adj = StockAdjustment.objects.get()
        self.assertEqual((adj.delta, adj.stock_after, adj.reason), (-2, 2, 'damaged'))

    def test_adjust_endpoint_and_negative_guard(self):
        res = self.client.post(f'/inventory/products/{self.p.id}/adjust/', {'counted': 7, 'reason': 'count'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['product']['stock'], 7)
        res = self.client.post(f'/inventory/products/{self.p.id}/adjust/', {'delta': -20}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_ledger_running_balance(self):
        self.client.post('/inventory/stock_entries/', {'product': self.p.id, 'quantity': 5, 'unit_purchase_price': 600_000}, format='json')
        self.client.post(f'/inventory/products/{self.p.id}/adjust/', {'delta': -1, 'reason': 'lost'}, format='json')
        res = self.client.get(f'/inventory/products/{self.p.id}/ledger/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['opening_stock'], 4)
        self.assertEqual(res.data['current_stock'], 8)
        self.assertEqual([r['balance'] for r in res.data['rows']], [8, 9])  # جدیدترین بالا

    def test_search_by_code_and_location(self):
        Product.objects.create(name='شمع', selling_price=1, stock=1)
        self.assertEqual(len(self.client.get('/inventory/products/?q=bp-2').data), 1)
        self.assertEqual(len(self.client.get('/inventory/products/?q=قفسه').data), 1)

    def test_report_valuation_buy_list_and_slow_moving(self):
        StockEntry.objects.create(product=self.p, quantity=1, unit_purchase_price=600_000,
                                  unit_selling_price=800_000, supplier='پخش البرز')
        Product.objects.filter(pk=self.p.pk).update(stock=2)
        res = self.client.get('/inventory/report/?slow_days=7')
        self.assertEqual(res.data['purchase_value'], 1_200_000)
        self.assertEqual(res.data['total_value'], 1_600_000)
        self.assertEqual(res.data['potential_margin'], 400_000)
        low = res.data['low_stock'][0]
        self.assertEqual((low['suggested_qty'], low['last_supplier']), (4, 'پخش البرز'))
        # کالا تازه ساخته شده؛ هنوز کم‌گردش حساب نمی‌شود
        self.assertEqual(res.data['slow_moving_count'], 0)

    def test_csv_import_dry_run_then_commit(self):
        rows = [
            {'name': 'لنت جلو', 'code': 'BP-206', 'stock': 6, 'selling_price': 850_000},
            {'name': 'فیلتر هوا', 'stock': 3, 'selling_price': 200_000, 'product_type': 'فیلتر'},
            {'name': '', 'selling_price': 1},
            {'name': 'بدون قیمت'},
        ]
        res = self.client.post('/inventory/products/import/', {'rows': rows, 'dry_run': True}, format='json')
        self.assertEqual((res.data['created'], res.data['updated'], res.data['errors']), (1, 1, 2))
        self.assertEqual(Product.objects.count(), 1)
        res = self.client.post('/inventory/products/import/', {'rows': rows}, format='json')
        self.p.refresh_from_db()
        self.assertEqual((self.p.stock, self.p.selling_price), (6, 850_000))
        self.assertEqual(StockAdjustment.objects.get().note, 'ورود از فایل')
        self.assertTrue(Product.objects.filter(name='فیلتر هوا', product_type__name='فیلتر').exists())

    def test_csv_export_has_bom(self):
        res = self.client.get('/inventory/products/export/')
        self.assertTrue(res.content.decode('utf-8').startswith('﻿'))
        self.assertIn('BP-206', res.content.decode('utf-8'))

    # ─── بارکد ───
    def test_barcode_assign_unique_and_lookup(self):
        # ساخت کالا با بارکد (ارقام فارسی از کیبورد فارسی تبدیل می‌شوند)
        res = self.client.post('/inventory/products/', {'name': 'ضدیخ', 'selling_price': 450_000, 'stock': 3,
                                                        'barcode': '۶۲۶۰۰۰۰۰۰۰۰۱۲'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['barcode'], '6260000000012')
        anti_id = res.data['id']
        # همان بارکد برای کالای دیگر پذیرفته نمی‌شود (پیام نام کالای صاحب بارکد را دارد)
        res = self.client.patch(f'/inventory/products/{self.p.id}/', {'barcode': '6260000000012'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('ضدیخ', str(res.data['barcode']))
        # ویرایش همان کالا با بارکد خودش اشکالی ندارد؛ و می‌شود بارکد را خالی کرد
        res = self.client.patch(f'/inventory/products/{anti_id}/', {'barcode': '6260000000012', 'name': 'ضدیخ ۴ لیتری'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        # چند کالا بدون بارکد (خالی) مشکل یکتایی ندارند
        Product.objects.create(name='بی‌بارکد ۱', selling_price=1, stock=1)
        Product.objects.create(name='بی‌بارکد ۲', selling_price=1, stock=1)
        # جستجوی اسکن: بارکد، کد کالا، برچسب RC، و UPC-A معادل EAN-13
        self.p.barcode = '036000291452'
        self.p.save()
        for code, expected in [('6260000000012', anti_id), ('BP-206', self.p.id), (f'RC-{anti_id}', anti_id),
                               ('0036000291452', self.p.id), ('nothing', None)]:
            res = self.client.get('/inventory/products/', {'barcode': code})
            self.assertEqual([p['id'] for p in res.data], [expected] if expected else [], code)

    def test_csv_import_with_barcode(self):
        res = self.client.post('/inventory/products/import/', {'rows': [
            {'name': 'روغن', 'barcode': '111', 'selling_price': '10'},
            {'name': 'لنت جلو', 'code': 'BP-206', 'barcode': '111'},  # بارکد تکراری برای کالای دیگر
        ]}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([r['status'] for r in res.data['results']], ['created', 'error'])
        self.assertEqual(Product.objects.get(name='روغن').barcode, '111')

    def test_set_category_bulk(self):
        from inventory_app.models import ProductType
        other = Product.objects.create(name='فیلتر هوا', selling_price=1, stock=1)
        url = '/inventory/products/set-category/'
        res = self.client.post(url, {'product_ids': [self.p.id, other.id], 'category': {'name': 'فیلتر'}}, format='json')
        self.assertEqual(res.data['updated'], 2, res.data)
        cat_id = res.data['category']['id']
        # نام نزدیک (ی عربی) همان دسته را برمی‌گرداند، تکراری ساخته نمی‌شود
        res = self.client.post(url, {'product_ids': [other.id], 'category': {'name': 'فيلتر '}}, format='json')
        self.assertEqual(res.data['category']['id'], cat_id)
        self.assertEqual(ProductType.objects.count(), 1)
        res = self.client.post(url, {'product_ids': [other.id], 'category': None}, format='json')
        other.refresh_from_db()
        self.assertIsNone(other.product_type_id)
        self.assertEqual(self.client.post(url, {'product_ids': [], 'category': None}, format='json').status_code, 400)
        self.assertEqual(self.client.post(url, {'product_ids': [other.id], 'category': {'id': 999}}, format='json').status_code, 400)
