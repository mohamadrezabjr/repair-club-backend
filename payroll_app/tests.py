from datetime import date

from django.test import TestCase
from rest_framework.test import APIClient

from accounting_app.models import Transaction
from auth_app.models import User
from garage_app.models import Car, ServiceOrder, Staff, Visit
from payroll_app.models import Loan, PayItem, PayrollSettings, PayRun, StaffPayProfile

START, END = '2026-11-22', '2026-12-21'


class PayrollTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000000', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        self.ali = Staff.objects.create(first_name='علی', commission_percent=20)
        self.reza = Staff.objects.create(first_name='رضا', commission_percent=10)
        cfg = PayrollSettings.get()
        cfg.rounding = 1
        cfg.save()

    def add_service(self, price, staff, day='2026-12-01', discount=0):
        car = Car.objects.create(plate_first=11, plate_letter='ب', plate_second=100 + Car.objects.count(), plate_region=22)
        v = Visit.objects.create(car=car, status='delivered', discount=discount)
        so = ServiceOrder.objects.create(title='تعمیر', price=price, status='done')
        so.staff.set(staff)
        v.service_orders.add(so)
        ServiceOrder.objects.filter(pk=so.pk).update(created_at=f'{day}T10:00:00+03:30')
        return v

    def preview(self):
        res = self.c.get(f'/payroll/preview/?date_from={START}&date_to={END}')
        self.assertEqual(res.status_code, 200, res.data)
        return {r['staff_id']: r for r in res.data['rows']}

    def test_monthly_salary_with_absence_overtime_insurance_advance(self):
        self.c.patch(f'/payroll/profiles/{self.ali.id}/', {
            'pay_type': 'monthly', 'base_salary': 30_000_000, 'insured': True,
            'allowances': [{'title': 'حق مسکن', 'amount': 2_000_000}],
        }, format='json')
        for body in [
            {'staff': self.ali.id, 'kind': 'absence', 'quantity': 2, 'date': '2026-12-05'},
            {'staff': self.ali.id, 'kind': 'overtime', 'quantity': 10, 'date': '2026-12-06'},
            {'staff': self.ali.id, 'kind': 'advance', 'amount': 5_000_000, 'date': '2026-12-07'},
        ]:
            self.assertEqual(self.c.post('/payroll/items/', body, format='json').status_code, 201)
        row = self.preview()[self.ali.id]
        e = {x['key']: x['amount'] for x in row['earnings']}
        d = {x['key']: x['amount'] for x in row['deductions']}
        self.assertEqual(e['base'], 30_000_000)
        self.assertEqual(e['overtime'], round(30_000_000 / 220 * 10 * 1.4))
        self.assertEqual(d['absence'], 2_000_000)                # 30M / 30 × 2
        self.assertEqual(d['insurance'], round(32_000_000 * 0.07))
        self.assertEqual(d['advance'], 5_000_000)
        self.assertEqual(row['net'], row['gross'] - row['deductions_total'])
        # مساعده در هزینه‌های حسابداری ثبت شد
        self.assertTrue(Transaction.objects.filter(category__name='مساعده کارکنان', amount=5_000_000).exists())

    def test_commission_split_and_after_discount(self):
        self.add_service(1_000_000, [self.ali, self.reza])
        rows = self.preview()
        self.assertEqual(rows[self.ali.id]['gross'], 100_000)     # 500k × 20%
        self.assertEqual(rows[self.reza.id]['gross'], 50_000)     # 500k × 10%
        cfg = PayrollSettings.get()
        cfg.split_mode, cfg.commission_basis = 'full', 'after_discount'
        cfg.save()
        self.add_service(1_000_000, [self.ali], discount=500_000)  # نیمی تخفیف
        rows = self.preview()
        self.assertEqual(rows[self.ali.id]['gross'], 200_000 + 100_000)

    def test_daily_worker_days(self):
        self.c.patch(f'/payroll/profiles/{self.reza.id}/', {'pay_type': 'daily', 'daily_wage': 1_000_000}, format='json')
        self.c.post('/payroll/items/', {'staff': self.reza.id, 'kind': 'workday', 'quantity': 22, 'date': '2026-12-01'}, format='json')
        self.assertEqual(self.preview()[self.reza.id]['gross'], 22_000_000)

    def test_run_finalize_pay_reopen_and_loan(self):
        self.c.patch(f'/payroll/profiles/{self.ali.id}/', {'pay_type': 'monthly', 'base_salary': 20_000_000}, format='json')
        loan = self.c.post('/payroll/loans/', {'staff': self.ali.id, 'amount': 6_000_000, 'installment': 2_000_000,
                                               'date': '2026-11-01'}, format='json')
        self.assertEqual(loan.status_code, 201, loan.data)
        self.c.post('/payroll/items/', {'staff': self.ali.id, 'kind': 'bonus', 'amount': 1_000_000, 'date': '2026-12-10'}, format='json')
        run = self.c.post('/payroll/runs/', {'title': 'آذر ۱۴۰۵', 'period_start': START, 'period_end': END,
                                             'staff_ids': [self.ali.id]}, format='json')
        self.assertEqual(run.status_code, 201, run.data)
        rid = run.data['id']
        line = run.data['lines'][0]
        self.assertEqual(line['net'], 20_000_000 + 1_000_000 - 2_000_000)

        res = self.c.post(f'/payroll/runs/{rid}/finalize/')
        self.assertEqual(res.data['status'], 'finalized')
        self.assertEqual(Loan.objects.get().remaining, 4_000_000)
        self.assertEqual(PayItem.objects.get(kind='bonus').run_id, rid)
        # رویداد تسویه‌شده قابل حذف نیست
        self.assertEqual(self.c.delete(f'/payroll/items/{PayItem.objects.get(kind="bonus").id}/').status_code, 400)

        res = self.c.post(f'/payroll/runs/{rid}/pay/', {'method': 'transfer', 'paid_at': '2026-12-22'}, format='json')
        self.assertEqual(res.data['status'], 'paid')
        t = Transaction.objects.get(category__name='حقوق و دستمزد')
        self.assertEqual((t.amount, str(t.occurred_at)), (19_000_000, '2026-12-22'))
        self.assertEqual(self.c.post(f'/payroll/runs/{rid}/reopen/').status_code, 400)

        self.c.post(f'/payroll/runs/{rid}/unpay/', {}, format='json')
        self.assertFalse(Transaction.objects.filter(category__name='حقوق و دستمزد').exists())
        res = self.c.post(f'/payroll/runs/{rid}/reopen/')
        self.assertEqual(res.data['status'], 'draft')
        self.assertEqual(Loan.objects.get().remaining, 6_000_000)
        self.assertIsNone(PayItem.objects.get(kind='bonus').run_id)

    def test_reception_cannot_see_payroll(self):
        from django.contrib.auth.models import Group
        u = User.objects.create_user(phone='09120000009', password='x')
        u.groups.add(Group.objects.get_or_create(name='reception')[0])
        c = APIClient()
        c.force_authenticate(u)
        self.assertEqual(c.get('/payroll/profiles/').status_code, 403)
