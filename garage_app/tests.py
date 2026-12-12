from django.test import TestCase
from rest_framework.test import APIClient

from auth_app.models import User
from garage_app.models import Car, Visit
from inventory_app.models import Product, ProductOrder


PLATE = {'plate_first': 12, 'plate_letter': 'ب', 'plate_second': 345, 'plate_region': 67}


class GarageFlowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000000', password='x')
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.product = Product.objects.create(name='فیلتر روغن', selling_price=100_000, purchase_price=70_000, stock=10)

    def create_visit(self, **car_extra):
        body = {
            'car': {'model': {'id': None, 'model': '206'}, **PLATE, **car_extra},
            'status': 'queued',
            'current_mileage': 50_000,
        }
        res = self.client.post('/garage/visits/', body, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def add_product(self, visit_id, qty=2):
        res = self.client.post(
            f'/garage/visits/{visit_id}/orders/',
            {'product_orders': [{'product': {'id': self.product.id}, 'quantity': qty}]},
            format='json',
        )
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    # ── ثبت ویزیت ──────────────────────────────────────────────
    def test_create_visit_without_owner_returns_read_shape(self):
        data = self.create_visit()
        self.assertIn('plate_number', data['car'])
        car = Car.objects.get()
        self.assertIsNone(car.owner)
        # کیلومتر و تاریخ آخرین مراجعه‌ی خودرو از روی ویزیت پر می‌شود
        self.assertEqual(car.last_mileage, 50_000)
        self.assertIsNotNone(car.last_visit_date)

    def test_invalid_plate_letter_rejected(self):
        body = {'car': {'model': {'id': None, 'model': '206'}, **PLATE, 'plate_letter': 'x'}}
        res = self.client.post('/garage/visits/', body, format='json')
        self.assertEqual(res.status_code, 400)

    def test_second_active_visit_rejected(self):
        self.create_visit()
        res = self.client.post('/garage/visits/', {'car': {**PLATE}}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('car', res.data)

    # ── ویرایش خودرو ──────────────────────────────────────────
    def test_patch_car_returns_read_shape(self):
        self.create_visit()
        car = Car.objects.get()
        res = self.client.patch(f'/garage/cars/{car.id}', {'last_mileage': 60_000}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['plate_number'], car.plate_number)
        self.assertEqual(res.data['last_mileage'], 60_000)

    def test_patch_car_model_by_id(self):
        self.create_visit()
        car = Car.objects.get()
        other = self.client.post('/garage/models/', {'model': 'پراید'}, format='json').data
        res = self.client.patch(f'/garage/cars/{car.id}', {'model': {'id': other['id']}}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['model']['id'], other['id'])

    # ── سفارش کالا و انبار ──────────────────────────────────────
    def test_product_order_price_is_snapshotted(self):
        visit = self.create_visit()
        data = self.add_product(visit['id'], qty=2)
        self.assertEqual(data['product_orders'][0]['total_price'], 200_000)
        self.product.selling_price = 999_999
        self.product.save()
        order = ProductOrder.objects.get()
        self.assertEqual(order.total_price, 200_000)

    def test_zero_quantity_rejected(self):
        visit = self.create_visit()
        res = self.client.post(
            f'/garage/visits/{visit["id"]}/orders/',
            {'product_orders': [{'product': {'id': self.product.id}, 'quantity': 0}]},
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    def test_cancel_visit_restocks_and_reopen_deducts(self):
        visit = self.create_visit()
        self.add_product(visit['id'], qty=3)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 7)

        res = self.client.patch(f'/garage/visits/{visit["id"]}/', {'status': 'cancelled'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)

        res = self.client.patch(f'/garage/visits/{visit["id"]}/', {'status': 'queued'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 7)

    def test_delete_visit_restocks_and_removes_orders(self):
        visit = self.create_visit()
        self.add_product(visit['id'], qty=4)
        res = self.client.delete(f'/garage/visits/{visit["id"]}/')
        self.assertEqual(res.status_code, 204)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 10)
        self.assertFalse(ProductOrder.objects.exists())

    def test_cannot_add_orders_to_cancelled_visit(self):
        visit = self.create_visit()
        self.client.patch(f'/garage/visits/{visit["id"]}/', {'status': 'cancelled'}, format='json')
        res = self.client.post(
            f'/garage/visits/{visit["id"]}/orders/',
            {'product_orders': [{'product': {'id': self.product.id}, 'quantity': 1}]},
            format='json',
        )
        self.assertEqual(res.status_code, 400)

    # ── سفارش سرویس ───────────────────────────────────────────
    def test_service_order_patch_returns_staff_objects(self):
        visit = self.create_visit()
        res = self.client.post(
            f'/garage/visits/{visit["id"]}/orders/',
            {'service_orders': [{'service': {'id': None, 'title': 'تعویض روغن'}, 'price': 50_000, 'status': 'pending'}]},
            format='json',
        )
        self.assertEqual(res.status_code, 201, res.data)
        so_id = res.data['service_orders'][0]['id']
        staff = self.client.post('/garage/staff/', {'first_name': 'علی'}, format='json').data
        res = self.client.patch(f'/garage/service_orders/{so_id}/', {'status': 'done', 'staff': [staff['id']]}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['staff'][0]['first_name'], 'علی')
        self.assertEqual(res.data['service']['title'], 'تعویض روغن')

    # ── حسابداری ──────────────────────────────────────────────
    def test_cancelled_visit_not_counted_as_income(self):
        visit = self.create_visit()
        self.add_product(visit['id'], qty=1)
        summary = self.client.get('/accounting/reports/summary/').data
        self.assertEqual(summary['income']['products'], 100_000)
        self.client.patch(f'/garage/visits/{visit["id"]}/', {'status': 'cancelled'}, format='json')
        summary = self.client.get('/accounting/reports/summary/').data
        self.assertEqual(summary['income']['products'], 0)


class PriceSplitTests(TestCase):
    """قیمت خرید و قیمت فروش جدا هستند و هر کدام جای درست خودش اثر می‌گذارد."""

    def setUp(self):
        admin = User.objects.create_superuser(phone='09120000002', password='x')
        self.client = APIClient()
        self.client.force_authenticate(admin)
        self.product = Product.objects.create(name='لنت', selling_price=500_000, purchase_price=300_000, stock=0)

    def test_restock_with_purchase_price_keeps_selling_price(self):
        res = self.client.post('/inventory/stock_entries/', {
            'product': self.product.id, 'quantity': 4, 'unit_purchase_price': 320_000,
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.product.refresh_from_db()
        self.assertEqual(self.product.selling_price, 500_000)   # قیمت فروش دست نخورد
        self.assertEqual(self.product.purchase_price, 320_000)
        self.assertEqual(self.product.stock, 4)
        self.assertEqual(res.data['total_cost'], 4 * 320_000)

    def test_purchases_and_sales_in_accounting(self):
        self.client.post('/inventory/stock_entries/', {'product': self.product.id, 'quantity': 2}, format='json')
        summary = self.client.get('/accounting/reports/summary/').data
        self.assertEqual(summary['expense']['purchases'], 2 * 300_000)  # بهای خرید

        res = self.client.post('/garage/visits/', {
            'car': {'model': {'id': None, 'model': '206'}, **PLATE},
        }, format='json')
        self.client.post(f'/garage/visits/{res.data["id"]}/orders/', {
            'product_orders': [{'product': {'id': self.product.id}, 'quantity': 1}],
        }, format='json')
        summary = self.client.get('/accounting/reports/summary/').data
        self.assertEqual(summary['income']['products'], 500_000)  # بهای فروش

    def test_restock_requires_purchase_price_when_unknown(self):
        p = Product.objects.create(name='بی‌قیمت', selling_price=1000, stock=0)
        res = self.client.post('/inventory/stock_entries/', {'product': p.id, 'quantity': 1}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('unit_purchase_price', res.data)

    def test_car_search_by_plate(self):
        self.client.post('/garage/visits/', {'car': {'model': {'id': None, 'model': '206'}, **PLATE}}, format='json')
        res = self.client.get('/garage/cars/search/', {'plate_second': '345'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)


class PermissionTests(TestCase):
    def test_is_in_garage_requires_admin(self):
        res = APIClient().post('/garage/cars/is_in_garage/', PLATE, format='json')
        self.assertIn(res.status_code, (401, 403))

    def test_invalid_cookie_gives_401(self):
        client = APIClient()
        client.cookies['access_token'] = 'garbage'
        res = client.get('/garage/visits/')
        self.assertEqual(res.status_code, 401)

    def test_cheque_cleared_sets_date(self):
        admin = User.objects.create_superuser(phone='09120000001', password='x')
        client = APIClient()
        client.force_authenticate(admin)
        res = client.post('/accounting/cheques/', {
            'direction': 'received', 'amount': 1000, 'due_date': '2026-01-01', 'status': 'cleared',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertIsNotNone(res.data['cleared_at'])


class PlaceholderPurchasePriceMigrationTests(TestCase):
    """مایگریشن 0008 فقط قیمت خرید پیش‌فرضِ کالاهای قدیمی را پاک می‌کند."""

    def run_migration(self):
        import importlib
        from datetime import timedelta
        from types import SimpleNamespace
        from django.apps import apps
        from django.db import connection
        mod = importlib.import_module('inventory_app.migrations.0008_clear_placeholder_purchase_price')
        mod.clear_placeholder_purchase_price(apps, SimpleNamespace(connection=connection))

    def test_only_old_placeholder_rows_are_cleared(self):
        from datetime import timedelta
        from django.db.migrations.recorder import MigrationRecorder
        from django.db import connection
        applied = MigrationRecorder(connection).migration_qs.get(
            app='inventory_app', name='0004_rename_price_product_selling_price_and_more').applied

        old = Product.objects.create(name='قدیمی', selling_price=1, purchase_price=100000, stock=0)
        Product.objects.filter(pk=old.pk).update(created_at=applied - timedelta(days=30))
        old_real = Product.objects.create(name='قدیمی واقعی', selling_price=1, purchase_price=85000, stock=0)
        Product.objects.filter(pk=old_real.pk).update(created_at=applied - timedelta(days=30))
        new = Product.objects.create(name='جدید', selling_price=1, purchase_price=100000, stock=0)

        self.run_migration()

        old.refresh_from_db(); old_real.refresh_from_db(); new.refresh_from_db()
        self.assertIsNone(old.purchase_price)          # پیش‌فرض قدیمی → نامشخص
        self.assertEqual(old_real.purchase_price, 85000)  # قیمت واقعی دست نخورد
        self.assertEqual(new.purchase_price, 100000)   # کالای جدید با همین عدد دست نخورد


class PlateRecognizeTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(User.objects.create_superuser(phone='09120000099', password='x'))

    def test_disabled_without_token(self):
        self.assertEqual(self.c.get('/garage/plate-recognize/').data, {'enabled': False})
        self.assertEqual(self.c.post('/garage/plate-recognize/').status_code, 501)

    def test_parse_plate_text(self):
        from garage_app.views.plate import parse_plate_text
        self.assertEqual(parse_plate_text('۱۲ب۳۴۵۶۷')['letter'], 'ب')
        p = parse_plate_text('12b34567')
        self.assertEqual((p['twoDigits'], p['letter'], p['threeDigits'], p['region']), ('12', 'ب', '345', '67'))
        self.assertIsNone(parse_plate_text('hello'))


class FillMissingInfoTests(TestCase):
    """تکمیل اطلاعات ناقصِ خودرو/مالکِ قبلاً ثبت‌شده، بدون بازنویسی اطلاعات موجود."""

    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(User.objects.create_superuser(phone='09120000077', password='x'))

    def test_fill_owner_and_model_for_existing_car(self):
        # خودرویی که بدون مالک و مدل ثبت شده
        self.c.post('/garage/visits/', {'car': {**PLATE}}, format='json')
        car = Car.objects.get()
        self.assertIsNone(car.owner)
        self.assertIsNone(car.model)
        Visit.objects.update(status='delivered')
        res = self.c.patch(f'/garage/cars/{car.id}', {
            'owner': {'phone': '09124445566', 'profile': {'first_name': 'حسن'}},
            'model': {'id': None, 'make': 'سایپا', 'model': 'پراید'},
            'manufacturing_year': 1395,
        }, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['owner']['phone'], '09124445566')
        self.assertEqual(res.data['owner']['profile']['first_name'], 'حسن')
        self.assertEqual(res.data['model']['model'], 'پراید')
        self.assertEqual(res.data['manufacturing_year'], 1395)

    def test_existing_owner_profile_only_fills_blanks(self):
        owner = User.objects.create_user(phone='09127778888', password='x')
        from auth_app.models import Profile
        Profile.objects.create(user=owner, first_name='رضا')
        self.c.post('/garage/visits/', {'car': {**PLATE, 'owner': {'phone': '09127778888'}}}, format='json')
        car = Car.objects.get()
        Visit.objects.update(status='delivered')
        self.c.patch(f'/garage/cars/{car.id}', {
            'owner': {'phone': '09127778888', 'profile': {'first_name': 'تغییر نکند', 'last_name': 'احمدی'}},
        }, format='json')
        owner.profile.refresh_from_db()
        self.assertEqual(owner.profile.first_name, 'رضا')       # موجود بود → دست نخورد
        self.assertEqual(owner.profile.last_name, 'احمدی')     # خالی بود → تکمیل شد


class ListFilterTests(TestCase):
    def setUp(self):
        self.c = APIClient()
        self.c.force_authenticate(User.objects.create_superuser(phone='09120000066', password='x'))

    def test_visit_status_filter_and_paging(self):
        for i in range(3):
            self.c.post('/garage/visits/', {'car': {'model': {'id': None, 'model': 'x'}, 'plate_first': 10 + i,
                                                    'plate_letter': 'ب', 'plate_second': 100 + i, 'plate_region': 11}},
                        format='json')
        Visit.objects.filter(car__plate_first=10).update(status='delivered')
        active = self.c.get('/garage/visits/', {'status': 'queued,repairing,ready'}).data
        self.assertEqual(len(active), 2)
        hist = self.c.get('/garage/visits/', {'status': 'delivered,cancelled', 'page': 1, 'page_size': 1}).data
        self.assertEqual(hist['count'], 1)

    def test_car_search_capped(self):
        for i in range(25):
            Car.objects.create(plate_first=11, plate_letter='ب', plate_second=100 + i, plate_region=22)
        self.assertEqual(len(self.c.get('/garage/cars/search/', {'plate_first': '11'}).data), 20)


class VisitImportTests(TestCase):
    """ورود سوابق قدیمی با تاریخ خودش، بدون اثر روی انبار و با پرداخت هم‌تاریخ."""

    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000000', password='x')
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.product = Product.objects.create(name='روغن', selling_price=500_000, purchase_price=400_000, stock=3)

    def row(self, **extra):
        r = {
            'date': '2025-03-10', **PLATE,
            'owner_phone': '۰۹۱۲۱۱۱۲۲۳۳', 'owner_first_name': 'علی',
            'car_model': 'پراید', 'mileage': 90_000,
            'services': [{'title': 'تعویض روغن', 'price': 200_000}],
            'parts': [
                {'title': 'فیلتر', 'quantity': 1, 'unit_price': 100_000},
                {'product_id': self.product.id, 'quantity': 2},
            ],
        }
        r.update(extra)
        return r

    def post(self, rows, dry_run=False):
        return self.client.post('/garage/visits/import/', {'rows': rows, 'dry_run': dry_run}, format='json')

    def test_import_creates_dated_delivered_visit_without_touching_stock(self):
        res = self.post([self.row()])
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['created'], 1, res.data)
        v = Visit.objects.get()
        self.assertTrue(v.is_imported)
        self.assertEqual(v.status, 'delivered')
        self.assertEqual(str(v.created_at.date()), '2025-03-10')
        self.assertEqual(v.total_amount, 200_000 + 100_000 + 2 * 500_000)
        self.assertEqual(v.balance, 0)
        self.assertEqual(str(v.payments.get().paid_at), '2025-03-10')
        self.assertIsNone(v.invoice_number)
        for o in v.product_orders.all():
            self.assertEqual(str(o.created_at.date()), '2025-03-10')
            self.assertFalse(o.affects_stock)
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)
        car = Car.objects.get()
        self.assertEqual(car.owner.phone, '09121112233')
        self.assertEqual(car.last_mileage, 90_000)

    def test_dry_run_saves_nothing(self):
        res = self.post([self.row()], dry_run=True)
        self.assertEqual(res.data['created'], 1)
        self.assertFalse(Visit.objects.exists())
        self.assertFalse(Car.objects.exists())

    def test_duplicate_same_car_same_day_skipped(self):
        self.post([self.row()])
        res = self.post([self.row()])
        self.assertEqual(res.data['duplicate'], 1)
        self.assertEqual(Visit.objects.count(), 1)

    def test_row_errors_reported_and_valid_rows_still_saved(self):
        bad = self.row(date='2099-01-01', plate_letter='x')
        res = self.post([bad, self.row(date='2025-01-05')])
        self.assertEqual(res.data['error'], 1)
        self.assertEqual(res.data['created'], 1)
        self.assertEqual(len(res.data['results'][0]['errors']), 2)

    def test_partial_payment_makes_debtor_and_lands_in_its_month(self):
        from datetime import date
        from accounting_app.reports import compute_summary, debtor_visits
        self.post([self.row(paid_amount=150_000, parts=[{'title': 'فیلتر', 'quantity': 1, 'unit_price': 100_000,
                                                          'unit_purchase_price': 60_000}])])
        v = Visit.objects.get()
        self.assertEqual(v.balance, 300_000 - 150_000)
        self.assertEqual([d.id for d in debtor_visits()], [v.id])
        march = compute_summary(date(2025, 3, 1), date(2025, 3, 31))
        self.assertEqual(march['income']['services'], 200_000)
        self.assertEqual(march['income']['products'], 100_000)
        self.assertEqual(march['expense']['cogs'], 60_000)
        self.assertEqual(march['cash']['received'], 150_000)
        april = compute_summary(date(2025, 4, 1), date(2025, 4, 30))
        self.assertEqual(april['income']['total'], 0)

    def test_existing_car_only_fills_missing_and_keeps_newer_last_visit(self):
        car = Car.objects.create(**PLATE, last_mileage=150_000)
        self.post([self.row()])
        car.refresh_from_db()
        self.assertEqual(car.model.model, 'پراید')
        self.assertEqual(car.last_mileage, 150_000)  # کیلومتر قدیمی‌تر بازنویسی نمی‌کند

    def test_cancel_or_delete_imported_visit_does_not_restock(self):
        self.post([self.row()])
        v = Visit.objects.get()
        res = self.client.delete(f'/garage/visits/{v.id}/')
        self.assertIn(res.status_code, (200, 204))
        self.product.refresh_from_db()
        self.assertEqual(self.product.stock, 3)


class CustomerPasswordTests(TestCase):
    """مشتری ثبت‌شده در پذیرش نباید با «شماره موبایل» به‌عنوان رمز وارد شود."""

    def test_checkin_customer_has_no_usable_password(self):
        admin = User.objects.create_superuser(phone='09120000000', password='x')
        c = APIClient()
        c.force_authenticate(admin)
        body = {'car': {**PLATE, 'owner': {'phone': '09121234567', 'profile': {'first_name': 'رضا'}}}}
        self.assertEqual(c.post('/garage/visits/', body, format='json').status_code, 201)
        customer = User.objects.get(phone='09121234567')
        self.assertFalse(customer.has_usable_password())
        self.assertFalse(customer.check_password('09121234567'))
        res = APIClient().post('/auth/login/', {'phone': '09121234567', 'password': '09121234567'}, format='json')
        self.assertEqual(res.status_code, 401)

    def test_migration_locks_only_phone_passwords(self):
        from importlib import import_module
        from django.apps import apps
        mig = import_module('auth_app.migrations.0003_lock_phone_passwords')
        old = User.objects.create_user(phone='09121111111', password='09121111111')
        own = User.objects.create_user(phone='09122222222', password='my-own-secret')
        staff = User.objects.create_superuser(phone='09123333333', password='09123333333')
        mig.lock_phone_passwords(apps, None)
        for u in (old, own, staff):
            u.refresh_from_db()
        self.assertFalse(old.has_usable_password())
        self.assertTrue(own.check_password('my-own-secret'))
        self.assertTrue(staff.check_password('09123333333'))


class PanelLoginTests(TestCase):
    """ورود فقط برای مدیر/پذیرش/حسابدار؛ ثبت‌نام عمومی وجود ندارد."""

    def test_login_allowed_only_for_panel_roles(self):
        from django.contrib.auth.models import Group
        User.objects.create_superuser(phone='09120000001', password='pw-admin')
        rec = User.objects.create_user(phone='09120000002', password='pw-rec')
        rec.groups.add(Group.objects.get_or_create(name='reception')[0])
        User.objects.create_user(phone='09120000003', password='pw-cust')
        c = APIClient()
        self.assertEqual(c.post('/auth/login/', {'phone': '09120000001', 'password': 'pw-admin'}, format='json').status_code, 200)
        self.assertEqual(c.post('/auth/login/', {'phone': '09120000002', 'password': 'pw-rec'}, format='json').status_code, 200)
        res = c.post('/auth/login/', {'phone': '09120000003', 'password': 'pw-cust'}, format='json')
        self.assertEqual(res.status_code, 401)
        self.assertIn('دسترسی', str(res.data['detail']))

    def test_refresh_rejected_after_role_removed(self):
        from django.contrib.auth.models import Group
        rec = User.objects.create_user(phone='09120000004', password='pw')
        group = Group.objects.get_or_create(name='reception')[0]
        rec.groups.add(group)
        c = APIClient()
        refresh = c.post('/auth/login/', {'phone': '09120000004', 'password': 'pw'}, format='json').data['refresh']
        self.assertEqual(c.post('/auth/refresh/', {'refresh': refresh}, format='json').status_code, 200)
        rec.groups.remove(group)
        self.assertEqual(c.post('/auth/refresh/', {'refresh': refresh}, format='json').status_code, 401)

    def test_public_register_removed(self):
        res = APIClient().post('/auth/register/', {'phone': '09120000005', 'password': 'x'}, format='json')
        self.assertEqual(res.status_code, 404)


class BoardAndCustomerTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000000', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)

    def test_status_timestamps_and_board_stats(self):
        from garage_app.models import ServiceOrder, Staff
        res = self.c.post('/garage/visits/', {'car': {**PLATE}, 'status': 'queued'}, format='json')
        vid = res.data['id']
        self.c.patch(f'/garage/visits/{vid}/', {'status': 'repairing'}, format='json')
        v = Visit.objects.get(pk=vid)
        self.assertIsNotNone(v.started_at)
        self.c.patch(f'/garage/visits/{vid}/', {'status': 'ready'}, format='json')
        v.refresh_from_db()
        self.assertIsNotNone(v.ready_at)
        self.c.patch(f'/garage/visits/{vid}/', {'status': 'repairing'}, format='json')
        v.refresh_from_db()
        self.assertIsNone(v.ready_at)

        s = Staff.objects.create(first_name='علی')
        so = ServiceOrder.objects.create(title='بالانس', price=100)
        so.staff.set([s])
        v.service_orders.add(so)
        self.c.patch(f'/garage/service_orders/{so.id}/', {'status': 'in-progress'}, format='json')
        so.refresh_from_db()
        self.assertIsNotNone(so.started_at)
        self.c.patch(f'/garage/service_orders/{so.id}/', {'status': 'done'}, format='json')
        so.refresh_from_db()
        self.assertIsNotNone(so.finished_at)
        res = self.c.get('/garage/board/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['staff'][0]['done_today'], 1)
        self.assertEqual(res.data['durations'][0]['title'], 'بالانس')

    def _customer(self, phone, plate_second, total, paid, days_ago, name='مشتری'):
        from datetime import timedelta
        from django.utils import timezone
        from accounting_app.models import Payment
        from auth_app.models import Profile
        from garage_app.models import ServiceOrder
        u = User.objects.create_user(phone=phone, password=None)
        Profile.objects.create(user=u, first_name=name)
        car = Car.objects.create(owner=u, plate_first=11, plate_letter='ب', plate_second=plate_second, plate_region=22)
        v = Visit.objects.create(car=car, status='delivered')
        so = ServiceOrder.objects.create(title='x', price=total)
        v.service_orders.add(so)
        Visit.objects.filter(pk=v.pk).update(created_at=timezone.now() - timedelta(days=days_ago))
        if paid:
            Payment.objects.create(visit=v, amount=paid)
        return u

    def test_customer_list_segments_debt_search_and_patch(self):
        a = self._customer('09121110001', 101, 1_000_000, 400_000, 10, 'علی')
        self._customer('09121110002', 102, 500_000, 500_000, 400, 'رضا')
        res = self.c.get('/garage/customers/?ordering=-total_spent')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['count'], 2)
        first = res.data['results'][0]
        self.assertEqual((first['name'], first['balance'], first['segment']), ('علی', 600_000, 'new'))
        self.assertEqual(res.data['results'][1]['segment'], 'lost')
        self.assertEqual(res.data['stats']['receivables'], 600_000)
        self.assertEqual(self.c.get('/garage/customers/?debt=1').data['count'], 1)
        self.assertEqual(self.c.get('/garage/customers/?q=۱۰۲').data['count'], 1)  # بخشی از پلاک با رقم فارسی
        self.assertEqual(self.c.get('/garage/customers/?segment=lost').data['count'], 1)

        res = self.c.patch(f'/garage/customers/{a.id}/', {'tags': ['تاکسی', 'تاکسی'], 'notes': 'خوش‌حساب',
                                                          'sms_opt_out': True}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data['tags'], res.data['sms_opt_out']), (['تاکسی'], True))
        self.assertEqual(len(res.data['visits']), 1)
        bad = self.c.patch(f'/garage/customers/{a.id}/', {'phone': '09121110002'}, format='json')
        self.assertEqual(bad.status_code, 400)

        # پیامک گروهی: مشتری «عدم دریافت» کنار گذاشته می‌شود
        res = self.c.post('/notifications/campaign/', {'message': 'سلام {name}', 'dry_run': True, 'filters': {}}, format='json')
        self.assertEqual((res.data['recipients'], res.data['skipped']), (1, 1))
        self.assertEqual(res.data['sample'], 'سلام رضا')

    def test_barcode_lookup(self):
        p = Product.objects.create(name='شمع', code='NGK-7', selling_price=1, stock=1)
        q = Product.objects.create(name='لنت', selling_price=1, stock=1)
        self.assertEqual(self.c.get('/inventory/products/?barcode=ngk-7').data[0]['id'], p.id)
        self.assertEqual(self.c.get(f'/inventory/products/?barcode=RC-{q.id}').data[0]['id'], q.id)


class CounterSaleTests(TestCase):
    """فروش مستقیم (پیشخوان): کالای انبار بدون خودرو؛ از انبار کم می‌شود و همه‌جا درست حساب می‌شود."""

    def setUp(self):
        from django.contrib.auth.models import Group
        self.u = User.objects.create_user(phone='09127770000', password='x')
        self.u.groups.add(Group.objects.get_or_create(name='reception')[0])
        self.c = APIClient()
        self.c.force_authenticate(self.u)
        self.antifreeze = Product.objects.create(name='ضدیخ', selling_price=500_000, purchase_price=300_000, stock=5)
        self.oil = Product.objects.create(name='روغن موتور', selling_price=1_200_000, purchase_price=900_000, stock=3)

    def sell(self, **body):
        return self.c.post('/garage/counter-sales/', body, format='json')

    def test_cash_sale_deducts_stock_and_is_invoiced(self):
        res = self.sell(items=[{'product': self.antifreeze.id, 'quantity': 2}], payment={'amount': 1_000_000, 'method': 'cash'})
        self.assertEqual(res.status_code, 201, res.data)
        self.antifreeze.refresh_from_db()
        self.assertEqual(self.antifreeze.stock, 3)
        self.assertEqual(res.data['kind'], 'counter')
        self.assertEqual(res.data['status'], 'delivered')
        self.assertIsNotNone(res.data['invoice_number'])
        self.assertEqual((res.data['total_amount'], res.data['paid_amount'], res.data['balance']), (1_000_000, 1_000_000, 0))
        # فهرست‌های تعمیرگاه شامل فروش مستقیم نیستند
        self.assertEqual(len(self.c.get('/garage/visits/').data), 0)
        self.assertEqual(len(self.c.get('/garage/counter-sales/').data), 1)

    def test_custom_price_discount_and_accounting(self):
        from accounting_app.reports import compute_summary
        from django.utils import timezone
        res = self.sell(items=[{'product': self.antifreeze.id, 'quantity': 1, 'unit_price': 450_000},
                               {'product': self.oil.id, 'quantity': 1}],
                        discount=50_000, payment={'amount': 1_600_000, 'method': 'card'})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['total_amount'], 450_000 + 1_200_000 - 50_000)
        today = timezone.localdate()
        s = compute_summary(today, today)
        self.assertEqual(s['income']['products'], 1_650_000)
        self.assertEqual(s['expense']['cogs'], 300_000 + 900_000)
        self.assertEqual(s['cash']['received'], 1_600_000)

    def test_not_enough_stock_records_nothing(self):
        res = self.sell(items=[{'product': self.antifreeze.id, 'quantity': 1}, {'product': self.oil.id, 'quantity': 9}],
                        payment={'amount': 0, 'method': 'cash'})
        self.assertEqual(res.status_code, 400)
        self.antifreeze.refresh_from_db()
        self.assertEqual(self.antifreeze.stock, 5)
        self.assertFalse(Visit.objects.exists())

    def test_credit_sale_needs_customer_and_shows_in_debtors(self):
        res = self.sell(items=[{'product': self.oil.id, 'quantity': 1}], payment={'amount': 200_000, 'method': 'cash'})
        self.assertEqual(res.status_code, 400)
        self.assertIn('customer', res.data)
        res = self.sell(items=[{'product': self.oil.id, 'quantity': 1}], payment={'amount': 200_000, 'method': 'cash'},
                        customer={'phone': '09351112233', 'first_name': 'کاوه'})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['customer']['name'], 'کاوه')
        admin = User.objects.create_superuser(phone='09120000009', password='x')
        a = APIClient()
        a.force_authenticate(admin)
        debtors = a.get('/accounting/debtors/customers/').data['customers']
        self.assertEqual([(d['phone'], d['balance']) for d in debtors], [('09351112233', 1_000_000)])
        customers = a.get('/garage/customers/').data
        rows = customers['results'] if isinstance(customers, dict) else customers
        self.assertIn('09351112233', [r['phone'] for r in rows])

    def test_cancel_refunds_and_restocks(self):
        res = self.sell(items=[{'product': self.antifreeze.id, 'quantity': 2}], payment={'amount': 1_000_000, 'method': 'cash'})
        vid = res.data['id']
        res = self.c.post(f'/garage/counter-sales/{vid}/cancel/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['refunded'], 1_000_000)
        self.antifreeze.refresh_from_db()
        self.assertEqual(self.antifreeze.stock, 5)
        self.assertEqual(Visit.objects.get(pk=vid).status, 'cancelled')
        self.assertEqual(self.c.post(f'/garage/counter-sales/{vid}/cancel/').status_code, 400)


class CategoriesAndHistoryImportTests(TestCase):
    """دسته‌بندی کالا/سرویس، و ورود سوابق قبلی با انتخاب یا ساخت کالا/سرویس."""

    def setUp(self):
        from datetime import date
        self.admin = User.objects.create_superuser(phone='09120000009', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        self.day = date(2025, 6, 1).isoformat()
        self.filter = Product.objects.create(name='فیلتر روغن سرکان', selling_price=500_000, purchase_price=400_000, stock=7)

    def _import(self, services=(), parts=(), **extra):
        row = {'date': self.day, **PLATE, 'services': list(services), 'parts': list(parts), **extra}
        return self.c.post('/garage/visits/import/', {'rows': [row], 'dry_run': False}, format='json')

    def test_product_category_dedup_and_merge(self):
        from inventory_app.models import ProductType
        a = self.c.post('/inventory/product_types/', {'name': 'فیلتر روغن'}, format='json').data
        b = self.c.post('/inventory/product_types/', {'name': ' فيلتر  روغن '}, format='json').data  # ی عربی، فاصله
        self.assertEqual(a['id'], b['id'])
        other = ProductType.objects.create(name='فیلترها')
        self.filter.product_type = other
        self.filter.save()
        # تغییر نام «فیلترها» به «فیلتر روغن» = ادغام
        res = self.c.patch(f'/inventory/product_types/{other.id}/', {'name': 'فیلتر روغن'}, format='json')
        self.assertTrue(res.data['merged'])
        self.filter.refresh_from_db()
        self.assertEqual(self.filter.product_type_id, a['id'])
        self.assertFalse(ProductType.objects.filter(pk=other.id).exists())

    def test_service_category_create_reuse_and_merge(self):
        from garage_app.models import Service, ServiceCategory
        r1 = self.c.post('/garage/services/', {'title': 'تعویض روغن', 'base_price': 1, 'category': {'id': None, 'name': 'روغن'}}, format='json')
        r2 = self.c.post('/garage/services/', {'title': 'تعویض روغن گیربکس', 'base_price': 1, 'category': {'id': None, 'name': 'روغن'}}, format='json')
        self.assertEqual(r1.status_code, 201, r1.data)
        self.assertEqual(r1.data['category']['id'], r2.data['category']['id'])
        self.assertEqual(ServiceCategory.objects.count(), 1)
        brake = self.c.post('/garage/service-categories/', {'name': 'ترمز'}, format='json').data
        self.c.patch(f"/garage/services/{r2.data['id']}", {'category': {'id': brake['id']}}, format='json')
        self.assertEqual(Service.objects.get(pk=r2.data['id']).category_id, brake['id'])
        res = self.c.patch(f"/garage/service-categories/{brake['id']}/", {'name': 'روغن'}, format='json')
        self.assertTrue(res.data['merged'])
        self.assertEqual(Service.objects.filter(category__name='روغن').count(), 2)
        listed = self.c.get('/garage/services/').data
        self.assertTrue(all('order_count' in s for s in listed))

    def test_import_existing_product_keeps_stock_and_historical_price(self):
        res = self._import(parts=[{'title': 'x', 'product_id': self.filter.id, 'quantity': 2,
                                   'unit_price': 300_000, 'unit_purchase_price': 200_000}])
        self.assertEqual(res.data['created'], 1, res.data)
        self.filter.refresh_from_db()
        self.assertEqual(self.filter.stock, 7)  # از انبار کم نشد
        po = ProductOrder.objects.get(product=self.filter)
        self.assertEqual((po.unit_price, po.unit_purchase_price, po.affects_stock), (300_000, 200_000, False))
        # کاردکس کالا این ردیف را جزو خروج انبار حساب نمی‌کند
        ledger = self.c.get(f'/inventory/products/{self.filter.id}/ledger/').data
        self.assertEqual((ledger['total_out'], ledger['current_stock']), (0, 7))

    def test_import_creates_records_only_product_and_service_with_categories(self):
        from garage_app.models import Service
        res = self._import(
            services=[{'title': 'تنظیم موتور', 'price': 800_000, 'new_service': True, 'category': 'موتور'}],
            parts=[{'title': 'شمع ایریدیوم', 'quantity': 4, 'unit_price': 250_000, 'new_product': True,
                    'category': 'شمع'}],
        )
        self.assertEqual(res.data['created'], 1, res.data)
        svc = Service.objects.get(title='تنظیم موتور')
        self.assertEqual((svc.category.name, svc.base_price), ('موتور', 800_000))
        p = Product.objects.get(name='شمع ایریدیوم')
        self.assertEqual((p.stock, p.stocked, p.product_type.name, p.selling_price), (0, False, 'شمع', 250_000))
        # در لیست خرید / ناموجود نمی‌آید
        report = self.c.get('/inventory/report/').data
        self.assertNotIn(p.id, [r['id'] for r in report['low_stock']])
        # همان کالا دوباره ساخته نمی‌شود (هم‌نام)
        self._import(parts=[{'title': 'شمع ايريديوم', 'quantity': 1, 'unit_price': 1, 'new_product': True}],
                     plate_first=13)
        self.assertEqual(Product.objects.filter(name__contains='یریدیوم').count(), 1)
        # با ورود موجودی، کالای انبار می‌شود
        self.c.post('/inventory/stock_entries/', {'product': p.id, 'quantity': 3, 'unit_purchase_price': 200_000}, format='json')
        p.refresh_from_db()
        self.assertTrue(p.stocked)

    def test_free_text_title_links_to_catalog_and_category_report(self):
        from inventory_app.models import ProductType
        self.filter.product_type = ProductType.objects.create(name='فیلتر روغن')
        self.filter.save()
        self._import(parts=[{'title': 'فیلتر روغن سرکان', 'quantity': 1, 'unit_price': 450_000}],
                     services=[{'title': 'کار آزاد', 'price': 100_000}])
        po = ProductOrder.objects.get()
        self.assertEqual(po.product_id, self.filter.id)
        top = self.c.get('/accounting/reports/top-items/', {'date_from': self.day, 'date_to': self.day}).data
        self.assertEqual(top['product_categories'][0]['name'], 'فیلتر روغن')
        self.assertEqual(top['product_categories'][0]['revenue'], 450_000)
        self.assertEqual(top['service_categories'][0]['name'], 'بدون دسته')
