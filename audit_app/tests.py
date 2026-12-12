from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from audit_app.models import AuditLog
from auth_app.models import User
from garage_app.models import Visit
from inventory_app.models import Product
from notifications_app.models import NotificationLog

PLATE = {'plate_first': 33, 'plate_letter': 'س', 'plate_second': 444, 'plate_region': 55}


def client_for(user):
    c = APIClient()
    c.force_authenticate(user)
    return c


class RolesTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000010', password='x')
        self.reception = User.objects.create_user(phone='09120000011', password='x')
        self.reception.groups.add(Group.objects.get_or_create(name='reception')[0])
        self.accountant = User.objects.create_user(phone='09120000012', password='x')
        self.accountant.groups.add(Group.objects.get_or_create(name='accountant')[0])
        self.customer = User.objects.create_user(phone='09120000013', password='x')

    def test_role_property(self):
        self.assertEqual(
            [u.role for u in (self.admin, self.reception, self.accountant, self.customer)],
            ['admin', 'reception', 'accountant', 'user'],
        )

    def test_reception_can_create_visit_but_not_accounting(self):
        c = client_for(self.reception)
        res = c.post('/garage/visits/', {'car': {'model': {'id': None, 'model': '206'}, **PLATE}}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(c.get('/accounting/reports/summary/').status_code, 403)
        self.assertEqual(c.get('/inventory/products/').status_code, 200)            # خواندن انبار
        self.assertEqual(c.post('/inventory/products/', {'name': 'x', 'selling_price': 1}, format='json').status_code, 403)

    def test_accountant_reads_garage_but_cannot_edit(self):
        c = client_for(self.accountant)
        self.assertEqual(c.get('/garage/visits/').status_code, 200)
        self.assertEqual(c.get('/accounting/reports/summary/').status_code, 200)
        res = c.post('/garage/visits/', {'car': {'model': {'id': None, 'model': '206'}, **PLATE}}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_customer_has_no_access(self):
        self.assertEqual(client_for(self.customer).get('/garage/visits/').status_code, 403)

    def test_admin_manages_staff_users(self):
        c = client_for(self.admin)
        res = c.post('/auth/staff-users/', {'phone': '09121231234', 'password': 'Str0ng-pass!', 'role': 'accountant',
                                            'first_name': 'مریم'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['role'], 'accountant')
        uid = res.data['id']
        res = c.patch(f'/auth/staff-users/{uid}/', {'role': 'reception'}, format='json')
        self.assertEqual(res.data['role'], 'reception')
        self.assertEqual(client_for(self.reception).get('/auth/staff-users/').status_code, 403)


class AuditAndMiscTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000020', password='x')
        self.c = client_for(self.admin)
        res = self.c.post('/garage/visits/', {
            'car': {'model': {'id': None, 'model': '206'}, **PLATE, 'owner': {'phone': '09127778899'}},
            'current_mileage': 1000,
        }, format='json')
        self.visit_id = res.data['id']

    def test_audit_log_records_changes(self):
        self.c.patch(f'/garage/visits/{self.visit_id}/', {'discount': 5000}, format='json')
        log = AuditLog.objects.filter(model='garage_app.Visit', action='update').first()
        self.assertIsNotNone(log)
        self.assertEqual(log.changes['discount'], [0, 5000])
        res = self.c.get('/audit/', {'model': 'garage_app.Visit'})
        self.assertEqual(res.status_code, 200)

    def test_optional_pagination(self):
        self.assertIsInstance(self.c.get('/garage/visits/').data, list)
        paged = self.c.get('/garage/visits/', {'page': 1, 'page_size': 1}).data
        self.assertEqual(paged['count'], 1)

    def test_suppliers_balance(self):
        p = Product.objects.create(name='روغن', selling_price=200, purchase_price=100, stock=0)
        sup = self.c.post('/inventory/suppliers/', {'name': 'پخش البرز'}, format='json').data
        self.c.post('/inventory/stock_entries/', {'product': p.id, 'quantity': 10, 'supplier_ref': sup['id']}, format='json')
        self.c.post('/inventory/supplier_payments/', {'supplier': sup['id'], 'amount': 400}, format='json')
        sup = self.c.get(f'/inventory/suppliers/{sup["id"]}/').data
        self.assertEqual((sup['total_purchases'], sup['total_paid'], sup['balance']), (1000, 400, 600))

    def test_reorder_level_in_report(self):
        Product.objects.create(name='الف', selling_price=1, stock=8, reorder_level=10)
        Product.objects.create(name='ب', selling_price=1, stock=8)
        names = [r['name'] for r in self.c.get('/inventory/report/').data['low_stock']]
        self.assertEqual(names, ['الف'])

    @override_settings(MEDIA_ROOT='/tmp/claude-1000/-home-raounix-Desktop-hamed/92625569-b28d-4d5d-8474-5d798a69fdf1/scratchpad/test-media')
    def test_photo_upload_and_delete(self):
        f = SimpleUploadedFile('a.jpg', b'\xff\xd8\xff\xe0fakejpeg', content_type='image/jpeg')
        res = self.c.post(f'/garage/visits/{self.visit_id}/photos/', {'file': f}, format='multipart')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(len(res.data['photos']), 1)
        pid = res.data['photos'][0]['id']
        self.assertEqual(self.c.delete(f'/garage/visit-photos/{pid}/').status_code, 204)
        bad = SimpleUploadedFile('a.exe', b'MZ', content_type='application/octet-stream')
        res = self.c.post(f'/garage/visits/{self.visit_id}/photos/', {'file': bad}, format='multipart')
        self.assertEqual(res.status_code, 400)

    def test_car_history(self):
        car_id = Visit.objects.get(pk=self.visit_id).car_id
        res = self.c.get(f'/garage/cars/{car_id}/history/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['stats']['visit_count'], 1)
        self.assertEqual(len(res.data['visits']), 1)

    @override_settings(SMS_ENABLED=True)
    def test_service_reminder_sent_once(self):
        soon = (timezone.localdate() + timedelta(days=2)).isoformat()
        self.c.patch(f'/garage/visits/{self.visit_id}/', {'status': 'delivered', 'next_service_date': soon}, format='json')
        call_command('send_service_reminders', stdout=StringIO())
        call_command('send_service_reminders', stdout=StringIO())
        logs = NotificationLog.objects.filter(kind='service_reminder')
        self.assertEqual(logs.count(), 1)
        self.assertEqual(logs.get().recipient, '09127778899')

    @override_settings(SMS_ENABLED=True)
    def test_ready_status_sends_sms(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.c.patch(f'/garage/visits/{self.visit_id}/', {'status': 'ready'}, format='json')
        self.assertTrue(NotificationLog.objects.filter(kind='visit_ready').exists())
