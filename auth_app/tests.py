from django.conf import settings
from django.contrib.auth.models import Group
from django.test import TestCase
from rest_framework.test import APIClient

from auth_app.models import User


class LoginSessionTests(TestCase):
    """ورود چندروزه با refresh چرخشی، و خروجی که refresh را باطل می‌کند."""

    def setUp(self):
        self.user = User.objects.create_user(phone='09123334455', password='pw-rec')
        self.user.groups.add(Group.objects.get_or_create(name='reception')[0])
        self.c = APIClient()

    def login(self):
        res = self.c.post('/auth/login/', {'phone': '09123334455', 'password': 'pw-rec'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        return res.data

    def test_login_lasts_login_days(self):
        from rest_framework_simplejwt.tokens import RefreshToken
        tok = RefreshToken(self.login()['refresh'])
        days = (tok['exp'] - tok['iat']) / 86400
        self.assertAlmostEqual(days, settings.LOGIN_DAYS, delta=0.01)

    def test_refresh_rotates_and_old_refresh_stops_working(self):
        first = self.login()['refresh']
        res = self.c.post('/auth/refresh/', {'refresh': first}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)          # تمدید: refresh تازه با مهلت تازه
        self.assertNotEqual(res.data['refresh'], first)
        again = self.c.post('/auth/refresh/', {'refresh': first}, format='json')
        self.assertEqual(again.status_code, 401)     # refresh قبلی باطل شده
        ok = self.c.post('/auth/refresh/', {'refresh': res.data['refresh']}, format='json')
        self.assertEqual(ok.status_code, 200)

    def test_logout_invalidates_refresh(self):
        refresh = self.login()['refresh']
        res = self.c.post('/auth/logout/', {'refresh': refresh}, format='json')
        self.assertEqual(res.status_code, 200, getattr(res, 'data', None))
        after = self.c.post('/auth/refresh/', {'refresh': refresh}, format='json')
        self.assertEqual(after.status_code, 401)

    def test_refresh_refused_after_role_removed(self):
        refresh = self.login()['refresh']
        self.user.groups.clear()
        res = self.c.post('/auth/refresh/', {'refresh': refresh}, format='json')
        self.assertEqual(res.status_code, 401)


class MyProfileTests(TestCase):
    """پروفایل خود کاربر: نام، تغییر رمز، خروج از دستگاه‌های دیگر."""

    def setUp(self):
        self.user = User.objects.create_user(phone='09125556677', password='old-pass-123')
        self.user.groups.add(Group.objects.get_or_create(name='accountant')[0])
        self.c = APIClient()

    def login(self, password='old-pass-123'):
        res = self.c.post('/auth/login/', {'phone': '09125556677', 'password': password}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.c.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['access']}")
        return res.data

    def test_edit_own_name_and_email(self):
        self.login()
        res = self.c.patch('/auth/me/', {'first_name': ' سارا ', 'last_name': 'احمدی', 'email': 'sara@example.com'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['profile']['first_name'], 'سارا')
        self.assertEqual(self.c.get('/auth/auth_me/').data['profile']['last_name'], 'احمدی')
        # نقش و شماره از این‌جا عوض نمی‌شوند
        self.c.patch('/auth/me/', {'phone': '09120000000', 'role': 'admin'}, format='json')
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, '09125556677')
        self.assertEqual(self.user.role, 'accountant')

    def test_change_password_needs_current_and_signs_out_other_devices(self):
        other_device = self.login()['refresh']
        self.login()
        bad = self.c.post('/auth/me/password/', {'current_password': 'wrong', 'new_password': 'Strong-pass-456'}, format='json')
        self.assertEqual(bad.status_code, 400)
        weak = self.c.post('/auth/me/password/', {'current_password': 'old-pass-123', 'new_password': '12345678'}, format='json')
        self.assertEqual(weak.status_code, 400)
        ok = self.c.post('/auth/me/password/', {'current_password': 'old-pass-123', 'new_password': 'Strong-pass-456'}, format='json')
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertIn('refresh', ok.data)
        self.assertEqual(self.c.post('/auth/refresh/', {'refresh': other_device}, format='json').status_code, 401)
        self.assertEqual(self.c.post('/auth/refresh/', {'refresh': ok.data['refresh']}, format='json').status_code, 200)
        self.c.credentials()
        self.assertEqual(self.c.post('/auth/login/', {'phone': '09125556677', 'password': 'Strong-pass-456'}, format='json').status_code, 200)

    def test_logout_other_devices_keeps_this_one(self):
        other = self.login()['refresh']
        mine = self.login()['refresh']
        res = self.c.post('/auth/me/logout-others/', {'refresh': mine}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertGreaterEqual(res.data['signed_out'], 1)
        self.assertEqual(self.c.post('/auth/refresh/', {'refresh': other}, format='json').status_code, 401)
        self.assertEqual(self.c.post('/auth/refresh/', {'refresh': mine}, format='json').status_code, 200)
