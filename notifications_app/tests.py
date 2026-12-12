from datetime import timedelta
from io import StringIO

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from auth_app.models import User
from garage_app.models import Visit
from notifications_app.models import NotificationLog, SmsSettings


class SmsModesTests(TestCase):
    """سامانه‌ی پیامک: کلید سرور (SMS_ENABLED) + حالت هر مرحله (خودکار / با تأیید / خاموش)."""

    def setUp(self):
        self.admin = User.objects.create_superuser(phone='09120000001', password='x')
        self.c = APIClient()
        self.c.force_authenticate(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            res = self.c.post('/garage/visits/', {
                'car': {'model': {'id': None, 'model': 'پراید'}, 'plate_first': 11, 'plate_letter': 'ب',
                        'plate_second': 222, 'plate_region': 44, 'owner': {'phone': '09125554433'}},
            }, format='json')
        self.visit_id = res.data['id']

    def _status(self, status):
        with self.captureOnCommitCallbacks(execute=True):
            return self.c.patch(f'/garage/visits/{self.visit_id}/', {'status': status}, format='json')

    def _modes(self, **modes):
        return self.c.patch('/notifications/settings/', {'events': {k: {'mode': v} for k, v in modes.items()}}, format='json')

    def test_server_switch_off_by_default_sends_nothing(self):
        # پیش‌فرض SMS_ENABLED خاموش است: پذیرش و آماده‌ی تحویل هیچ پیامکی نساختند
        self._status('ready')
        self.assertEqual(NotificationLog.objects.count(), 0)
        data = self.c.get('/notifications/settings/').data
        self.assertFalse(data['sms_enabled'])
        self.assertEqual([e['key'] for e in data['events']],
                         ['visit_check_in', 'visit_repairing', 'visit_ready', 'visit_delivered', 'service_reminder'])
        # بدون روشن بودن سامانه، پیامک گروهی هم ارسال نمی‌شود
        res = self.c.post('/notifications/campaign/', {'message': 'سلام', 'filters': {}}, format='json')
        self.assertEqual(res.status_code, 400)

    @override_settings(SMS_ENABLED=True)
    def test_auto_manual_off_per_stage(self):
        self._modes(visit_repairing='auto', visit_ready='manual', visit_delivered='off')
        self._status('repairing')
        self.assertEqual(NotificationLog.objects.get(kind='visit_repairing').status, 'sent')
        self._status('ready')
        pending = NotificationLog.objects.get(kind='visit_ready')
        self.assertEqual((pending.status, pending.recipient), ('pending', '09125554433'))
        self.assertIn('آماده‌ی تحویل', pending.message)
        listed = self.c.get('/notifications/pending/').data
        self.assertEqual([i['id'] for i in listed['items']], [pending.id])
        self.assertEqual(listed['items'][0]['plate'], '11 ب 222 - 44')
        # ارسال با متن ویرایش‌شده
        res = self.c.post(f'/notifications/{pending.id}/send/', {'message': 'خودرو آماده است.'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        pending.refresh_from_db()
        self.assertEqual((pending.status, pending.message, pending.decided_by_id), ('sent', 'خودرو آماده است.', self.admin.id))
        # دوباره نمی‌شود فرستاد
        self.assertEqual(self.c.post(f'/notifications/{pending.id}/send/').status_code, 400)
        self._status('delivered')
        self.assertFalse(NotificationLog.objects.filter(kind='visit_delivered').exists())

    @override_settings(SMS_ENABLED=True)
    def test_stale_pending_cancelled_when_stage_moves_on_and_discard(self):
        self._modes(visit_ready='manual', visit_delivered='manual')
        self._status('ready')
        ready = NotificationLog.objects.get(kind='visit_ready')
        self._status('delivered')
        ready.refresh_from_db()
        self.assertEqual(ready.status, 'cancelled')  # «آماده‌ی تحویل» بعد از تحویل معنی ندارد
        delivered = NotificationLog.objects.get(kind='visit_delivered', status='pending')
        res = self.c.post(f'/notifications/{delivered.id}/discard/')
        self.assertEqual(res.status_code, 200)
        delivered.refresh_from_db()
        self.assertEqual(delivered.status, 'cancelled')

    @override_settings(SMS_ENABLED=True)
    def test_custom_template_and_reset(self):
        self.c.patch('/notifications/settings/', {'events': {'visit_ready': {
            'mode': 'auto', 'template': 'سلام {name}، {plate} آماده است — {garage} {ناشناخته}'}}}, format='json')
        self._status('ready')
        msg = NotificationLog.objects.get(kind='visit_ready').message
        self.assertTrue(msg.startswith('سلام مشتری گرامی، 11 ب 222 - 44 آماده است'))
        self.assertIn('{ناشناخته}', msg)  # آکولاد ناشناخته خطا نمی‌دهد
        data = self.c.patch('/notifications/settings/', {'events': {'visit_ready': {'template': ''}}}, format='json').data
        ready = next(e for e in data['events'] if e['key'] == 'visit_ready')
        self.assertEqual(ready['template'], ready['default_template'])
        self.assertEqual(self.c.patch('/notifications/settings/', {'events': {'visit_ready': {'mode': 'x'}}}, format='json').status_code, 400)

    @override_settings(SMS_ENABLED=True)
    def test_manual_reminder_not_recreated_after_discard(self):
        self._modes(service_reminder='manual')
        soon = (timezone.localdate() + timedelta(days=2)).isoformat()
        self.c.patch(f'/garage/visits/{self.visit_id}/', {'status': 'delivered', 'next_service_date': soon}, format='json')
        call_command('send_service_reminders', stdout=StringIO())
        log = NotificationLog.objects.get(kind='service_reminder')
        self.assertEqual(log.status, 'pending')
        self.c.post(f'/notifications/{log.id}/discard/')
        call_command('send_service_reminders', stdout=StringIO())
        self.assertEqual(NotificationLog.objects.filter(kind='service_reminder').count(), 1)

    def test_only_admin_changes_settings(self):
        reception = User.objects.create_user(phone='09120000002', password='x')
        reception.groups.add(Group.objects.get_or_create(name='reception')[0])
        c = APIClient()
        c.force_authenticate(reception)
        self.assertEqual(c.get('/notifications/settings/').status_code, 200)
        self.assertEqual(c.patch('/notifications/settings/', {'events': {}}, format='json').status_code, 403)
        self.assertEqual(c.get('/notifications/pending/').status_code, 200)
        self.assertEqual(SmsSettings.objects.count(), 1)
