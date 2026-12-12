from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounting_app.models import Cheque, Payment, Transaction
from auth_app.models import User
from garage_app.models import Staff
from inventory_app.models import Product

PLATE = {'plate_first': 22, 'plate_letter': 'د', 'plate_second': 111, 'plate_region': 33}


class AccountingFlowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09129999999', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        self.product = Product.objects.create(name='لنت', selling_price=400_000, purchase_price=250_000, stock=10)
        self.staff = Staff.objects.create(first_name='رضا', commission_percent=20)
        res = self.c.post('/garage/visits/', {
            'car': {'model': {'id': None, 'model': '206'}, **PLATE,
                    'owner': {'phone': '09121112233', 'profile': {'first_name': 'علی'}}},
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.visit_id = res.data['id']
        res = self.c.post(f'/garage/visits/{self.visit_id}/orders/', {
            'service_orders': [{'service': {'id': None, 'title': 'تعویض لنت'}, 'price': 600_000,
                                'status': 'done', 'staff': [self.staff.id]}],
            'product_orders': [{'product': {'id': self.product.id}, 'quantity': 2}],
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)

    def visit(self):
        return self.c.get(f'/garage/visits/{self.visit_id}/').data

    def test_invoice_totals_with_discount_and_tax(self):
        self.c.patch(f'/garage/visits/{self.visit_id}/', {'discount': 100_000, 'tax_percent': 10}, format='json')
        v = self.visit()
        self.assertEqual(v['subtotal'], 600_000 + 800_000)
        self.assertEqual(v['tax_amount'], (1_400_000 - 100_000) // 10)
        self.assertEqual(v['total_amount'], 1_300_000 + 130_000)
        self.assertEqual(v['balance'], v['total_amount'])

    def test_partial_payments_and_balance(self):
        res = self.c.post('/accounting/payments/', {'visit': self.visit_id, 'amount': 1_000_000, 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.visit()['balance'], 400_000)
        # بیش از مانده مجاز نیست
        res = self.c.post('/accounting/payments/', {'visit': self.visit_id, 'amount': 500_000, 'method': 'card'}, format='json')
        self.assertEqual(res.status_code, 400)
        debtors = self.c.get('/accounting/debtors/').data
        self.assertEqual(debtors[0]['balance'], 400_000)

    def test_cheque_payment_creates_cheque_and_bounce_reopens_balance(self):
        due = (timezone.localdate() + timedelta(days=10)).isoformat()
        res = self.c.post('/accounting/payments/', {
            'visit': self.visit_id, 'amount': 1_400_000, 'method': 'cheque', 'due_date': due, 'cheque_number': '123',
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        cheque = Cheque.objects.get()
        self.assertEqual(cheque.direction, 'received')
        self.assertEqual(self.visit()['balance'], 0)
        # پاس شدن چکِ ویزیت تراکنش اضافه نمی‌سازد (دوبار حساب نشود)
        self.c.patch(f'/accounting/cheques/{cheque.id}/', {'status': 'cleared'}, format='json')
        self.assertFalse(Transaction.objects.exists())
        # برگشت خوردن → دوباره بدهکار
        self.c.patch(f'/accounting/cheques/{cheque.id}/', {'status': 'bounced'}, format='json')
        self.assertEqual(self.visit()['balance'], 1_400_000)

    def test_standalone_cheque_cleared_creates_transaction(self):
        res = self.c.post('/accounting/cheques/', {
            'direction': 'issued', 'amount': 50_000, 'due_date': timezone.localdate().isoformat(),
        }, format='json')
        cid = res.data['id']
        self.c.patch(f'/accounting/cheques/{cid}/', {'status': 'cleared'}, format='json')
        tx = Transaction.objects.get()
        self.assertEqual((tx.kind, tx.amount), ('expense', 50_000))
        self.c.patch(f'/accounting/cheques/{cid}/', {'status': 'pending'}, format='json')
        self.assertFalse(Transaction.objects.exists())

    def test_summary_uses_cogs_not_purchases(self):
        s = self.c.get('/accounting/reports/summary/').data
        self.assertEqual(s['income']['products'], 800_000)
        self.assertEqual(s['expense']['cogs'], 2 * 250_000)
        self.assertEqual(s['gross_profit'], 600_000 + 800_000 - 500_000)
        self.assertEqual(s['receivables']['amount'], 1_400_000)

    def test_delivery_assigns_invoice_number_and_blocks_new_orders(self):
        self.c.patch(f'/garage/visits/{self.visit_id}/', {'status': 'delivered'}, format='json')
        v = self.visit()
        self.assertIsNotNone(v['invoice_number'])
        self.assertIsNotNone(v['delivered_at'])
        res = self.c.post(f'/garage/visits/{self.visit_id}/orders/', {
            'product_orders': [{'product': {'id': self.product.id}, 'quantity': 1}]}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_staff_report_and_commission(self):
        rows = self.c.get('/accounting/reports/staff/').data
        reza = next(r for r in rows if r['staff_id'] == self.staff.id)
        self.assertEqual(reza['revenue'], 600_000)
        self.assertEqual(reza['commission'], 120_000)

    def test_top_items_and_trend(self):
        top = self.c.get('/accounting/reports/top-items/').data
        self.assertEqual(top['products'][0]['profit'], 800_000 - 500_000)
        today = timezone.localdate()
        trend = self.c.get('/accounting/reports/trend/', {'ranges': f'{today.replace(day=1)}:{today}'}).data
        self.assertEqual(len(trend), 1)

    def test_daily_report_and_cash_closing(self):
        self.c.post('/accounting/payments/', {'visit': self.visit_id, 'amount': 300_000, 'method': 'cash'}, format='json')
        d = self.c.get('/accounting/reports/daily/').data
        self.assertEqual(d['expected_cash'], 300_000)
        res = self.c.post('/accounting/cash-closings/', {'date': timezone.localdate().isoformat(), 'counted_cash': 290_000}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['difference'], -10_000)

    def test_csv_export(self):
        for kind in ('transactions', 'payments', 'sales'):
            res = self.c.get(f'/accounting/export/{kind}/')
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res.content.decode('utf-8').startswith('﻿'))

    @override_settings(SMS_ENABLED=True)
    def test_check_in_sms_logged(self):
        from notifications_app.models import NotificationLog
        # پیامک پذیرش بعد از commit ارسال می‌شود؛ در TestCase باید callbackها اجرا شوند
        with self.captureOnCommitCallbacks(execute=True):
            self.c.post('/garage/visits/', {
                'car': {'model': {'id': None, 'model': 'پراید'}, 'plate_first': 11, 'plate_letter': 'ب',
                        'plate_second': 222, 'plate_region': 44, 'owner': {'phone': '09125554433'}},
            }, format='json')
        log = NotificationLog.objects.get(kind='visit_check_in')
        self.assertEqual(log.recipient, '09125554433')


class ChartDataTests(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from accounting_app.models import Cheque
        from auth_app.models import Profile
        from garage_app.models import Car, CarModel, ServiceOrder, Visit
        self.admin = User.objects.create_superuser(phone='09129999999', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        owner = User.objects.create_user(phone='09121112233', password=None)
        Profile.objects.create(user=owner, first_name='علی')
        model = CarModel.objects.create(make='پژو', model='۲۰۶')
        car = Car.objects.create(owner=owner, model=model, plate_first=11, plate_letter='ب', plate_second=222, plate_region=33)
        self.now = timezone.now()
        # ویزیت تحویل‌شده ۴۰ روز پیش، پرداخت‌نشده → بدهی ۳۱ تا ۶۰ روز
        v = Visit.objects.create(car=car, status='delivered', delivered_at=self.now - timedelta(days=40))
        so = ServiceOrder.objects.create(title='تعمیر', price=1_000_000)
        v.service_orders.add(so)
        # ویزیت امروز
        v2 = Visit.objects.create(car=car, status='repairing')
        v2.service_orders.add(ServiceOrder.objects.create(title='بالانس', price=300_000))
        today = timezone.localdate()
        Cheque.objects.create(direction='received', amount=5_000_000, due_date=today + timedelta(days=8), status='pending')
        Cheque.objects.create(direction='issued', amount=2_000_000, due_date=today - timedelta(days=3), status='pending')
        self.today = today

    def test_chart_payload(self):
        d = self.today
        res = self.c.get(f'/accounting/reports/charts/?date_from={d.replace(day=1)}&date_to={d}')
        self.assertEqual(res.status_code, 200, res.data)
        data = res.data
        todays = [x for x in data['daily'] if x['date'] == d][0]
        # هر دو سرویس امروز ثبت شده‌اند (تاریخ ثبت سرویس، نه تحویل)
        self.assertEqual((todays['sales'], todays['visits']), (1_300_000, 2))
        aging = {b['label']: b for b in data['aging']}
        self.assertEqual(aging['۳۱ تا ۶۰ روز']['amount'], 1_000_000)   # ویزیت در حال تعمیر حساب نشده
        self.assertEqual(sum(b['count'] for b in data['aging']), 1)
        self.assertEqual(sum(w['received'] for w in data['cheques']['weeks']), 5_000_000)
        self.assertEqual(data['cheques']['overdue']['issued'], 2_000_000)
        self.assertEqual(sum(sum(r) for r in data['heatmap']['grid']), 2)
        self.assertEqual(data['by_model'][0]['name'], 'پژو ۲۰۶')
        self.assertEqual(data['by_segment'][0]['visits'], 2)

    def test_requires_accounting_role(self):
        from django.contrib.auth.models import Group
        u = User.objects.create_user(phone='09120000044', password='x')
        u.groups.add(Group.objects.get_or_create(name='reception')[0])
        c = APIClient()
        c.force_authenticate(u)
        self.assertEqual(c.get('/accounting/reports/charts/').status_code, 403)


class DebtorCustomersTests(TestCase):
    """بدهکاران به تفکیک مشتری + دریافت یک‌جا (از قدیمی‌ترین فاکتور)."""

    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09129999998', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        self.visits = []
        for price, plate_second in ((500_000, 111), (700_000, 222), (300_000, 333)):
            res = self.c.post('/garage/visits/', {
                'car': {'model': {'id': None, 'model': '206'}, **{**PLATE, 'plate_second': plate_second},
                        'owner': {'phone': '09380000001', 'profile': {'first_name': 'مریم'}}},
            }, format='json')
            self.assertEqual(res.status_code, 201, res.data)
            vid = res.data['id']
            res = self.c.post(f'/garage/visits/{vid}/orders/', {
                'service_orders': [{'service': {'id': None, 'title': 'تعویض روغن'}, 'price': price, 'status': 'done'}],
            }, format='json')
            self.assertEqual(res.status_code, 201, res.data)
            self.visits.append(vid)
        # دو ویزیت تحویل شده‌اند؛ سومی هنوز در تعمیرگاه است
        for vid in self.visits[:2]:
            res = self.c.patch(f'/garage/visits/{vid}/', {'status': 'delivered'}, format='json')
            self.assertIn(res.status_code, (200, 201), res.data)

    def grouped(self):
        return self.c.get('/accounting/debtors/customers/').data

    def test_one_row_per_customer_with_details(self):
        d = self.grouped()
        self.assertEqual(len(d['customers']), 1)
        cust = d['customers'][0]
        self.assertEqual(cust['phone'], '09380000001')
        self.assertEqual(cust['visit_count'], 2)
        self.assertEqual(cust['balance'], 1_200_000)
        # ویزیتِ هنوز در تعمیرگاه در جمع بدهی نیست ولی دیده می‌شود
        self.assertEqual(d['summary']['amount'], 1_200_000)
        self.assertEqual(d['summary']['in_garage_amount'], 300_000)
        self.assertEqual([v['delivered'] for v in cust['visits']], [True, True, False])
        self.assertEqual(cust['visits'][0]['services'][0]['title'], 'تعویض روغن')

    def test_pay_all_allocates_oldest_first(self):
        owner = self.grouped()['customers'][0]['owner_id']
        res = self.c.post(f'/accounting/debtors/customers/{owner}/pay/', {'amount': 800_000, 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual([a['amount'] for a in res.data['allocations']], [500_000, 300_000])
        self.assertEqual(Payment.objects.count(), 2)
        cust = self.grouped()['customers'][0]
        self.assertEqual(cust['balance'], 400_000)
        self.assertEqual(cust['visit_count'], 1)

    def test_pay_more_than_debt_or_by_cheque_is_rejected(self):
        owner = self.grouped()['customers'][0]['owner_id']
        res = self.c.post(f'/accounting/debtors/customers/{owner}/pay/', {'amount': 1_300_000, 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.c.post(f'/accounting/debtors/customers/{owner}/pay/', {'amount': 100_000, 'method': 'cheque'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(Payment.objects.count(), 0)


class PayablesTests(TestCase):
    """بدهی‌های ما: تأمین‌کنندگان + چک‌های صادره‌ی پاس‌نشده + حقوق قطعیِ پرداخت‌نشده."""

    def setUp(self):
        from django.contrib.auth.models import Group
        from inventory_app.models import StockEntry, Supplier, SupplierPayment
        from payroll_app.models import PayRun, PayRunLine
        self.accountant = User.objects.create_user(phone='09127777777', password='x')
        self.accountant.groups.add(Group.objects.get_or_create(name='accountant')[0])
        self.c = APIClient()
        self.c.force_authenticate(self.accountant)
        self.sup = Supplier.objects.create(name='پخش قطعات البرز')
        product = Product.objects.create(name='فیلتر روغن', selling_price=200_000, purchase_price=120_000, stock=0)
        StockEntry.objects.create(product=product, quantity=10, unit_selling_price=200_000, unit_purchase_price=120_000, supplier_ref=self.sup)
        SupplierPayment.objects.create(supplier=self.sup, amount=500_000)
        Supplier.objects.create(name='تسویه‌شده')  # بدهی ندارد، نباید بیاید
        Cheque.objects.create(direction='issued', amount=2_000_000, due_date=timezone.localdate() - timedelta(days=2), counterparty='صاحب‌خانه')
        Cheque.objects.create(direction='received', amount=9_000_000, due_date=timezone.localdate())  # دریافتی است، بدهی ما نیست
        staff = Staff.objects.create(first_name='حسن')
        run = PayRun.objects.create(title='آذر', period_start=timezone.localdate().replace(day=1), period_end=timezone.localdate(), status='finalized')
        PayRunLine.objects.create(run=run, staff=staff, staff_name='حسن', net=8_000_000)

    def test_payables_summary_and_details(self):
        d = self.c.get('/accounting/payables/').data
        self.assertEqual([s['name'] for s in d['suppliers']], ['پخش قطعات البرز'])
        self.assertEqual(d['suppliers'][0]['balance'], 700_000)
        self.assertEqual(d['suppliers'][0]['purchases'][0]['total'], 1_200_000)
        self.assertEqual(len(d['cheques']), 1)
        self.assertEqual(d['summary']['overdue_cheques'], 1)
        self.assertEqual(d['salaries'][0]['net'], 8_000_000)
        self.assertEqual(d['summary']['total'], 700_000 + 2_000_000 + 8_000_000)

    def test_accountant_can_pay_supplier(self):
        res = self.c.post('/inventory/supplier_payments/', {'supplier': self.sup.id, 'amount': 700_000}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        d = self.c.get('/accounting/payables/').data
        self.assertEqual(d['suppliers'], [])


class DayReportTests(TestCase):
    """گزارش کامل یک روز؛ جمع روزها باید با خلاصه‌ی بازه یکی باشد."""

    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09129999997', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        self.product = Product.objects.create(name='لنت جلو', selling_price=400_000, purchase_price=250_000, stock=10)
        self.staff = Staff.objects.create(first_name='رضا', commission_percent=20)
        res = self.c.post('/garage/visits/', {
            'car': {'model': {'id': None, 'model': '206'}, **PLATE,
                    'owner': {'phone': '09121112299', 'profile': {'first_name': 'نیما'}}},
        }, format='json')
        self.vid = res.data['id']
        self.c.post(f'/garage/visits/{self.vid}/orders/', {
            'service_orders': [{'service': {'id': None, 'title': 'تعویض لنت'}, 'price': 600_000, 'status': 'done', 'staff': [self.staff.id]}],
            'product_orders': [{'product': {'id': self.product.id}, 'quantity': 2}],
        }, format='json')
        self.c.patch(f'/garage/visits/{self.vid}/', {'status': 'delivered'}, format='json')
        self.c.post('/accounting/payments/', {'visit': self.vid, 'amount': 1_000_000, 'method': 'card'}, format='json')
        Transaction.objects.create(kind='expense', title='ناهار', amount=150_000, occurred_at=timezone.localdate(), payment_method='cash')

    def test_day_report_details(self):
        d = self.c.get('/accounting/reports/day/').data
        t = d['totals']
        self.assertEqual(t['services'], 600_000)
        self.assertEqual(t['products'], 800_000)
        self.assertEqual(t['sales'], 1_400_000)
        self.assertEqual(t['cogs'], 500_000)
        self.assertEqual(t['expenses'], 150_000)
        self.assertEqual(t['profit'], 1_400_000 - 500_000 - 150_000)
        self.assertEqual(t['received'], 1_000_000)
        self.assertEqual(t['new_debt'], 400_000)
        self.assertEqual((t['admitted'], t['delivered']), (1, 1))
        self.assertEqual(d['services'][0]['title'], 'تعویض لنت')
        self.assertEqual(d['services'][0]['staff'], ['رضا'])
        self.assertEqual(d['products'][0], {'title': 'لنت جلو', 'quantity': 2, 'revenue': 800_000, 'cost': 500_000, 'profit': 300_000})
        self.assertEqual(d['staff'][0]['revenue'], 600_000)
        self.assertEqual(d['delivered'][0]['customer'], 'نیما')
        self.assertEqual(d['expenses'][0]['title'], 'ناهار')
        self.assertEqual(d['payments'][0]['amount'], 1_000_000)

    def test_days_add_up_to_the_range_summary(self):
        from accounting_app.reports import compute_summary
        today = timezone.localdate()
        day = self.c.get('/accounting/reports/day/', {'date': today.isoformat()}).data['totals']
        other = self.c.get('/accounting/reports/day/', {'date': (today - timedelta(days=1)).isoformat()}).data['totals']
        rng = compute_summary(today - timedelta(days=1), today)
        self.assertEqual(day['profit'] + other['profit'], rng['profit'])
        self.assertEqual(day['received'] + other['received'], rng['cash']['received'])
        self.assertEqual(other['sales'], 0)
