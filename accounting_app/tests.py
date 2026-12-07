from datetime import timedelta

from django.test import TestCase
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
