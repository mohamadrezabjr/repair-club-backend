# repair-club-backend
## تنظیمات محیطی و کارهای زمان‌بندی‌شده

| متغیر | پیش‌فرض | توضیح |
|---|---|---|
| `DJANGO_SECRET_KEY` | (کلید توسعه) | در محیط واقعی حتماً تنظیم شود |
| `DJANGO_DEBUG` | `1` | در محیط واقعی `0` |
| `DJANGO_ALLOWED_HOSTS` | — | با کاما جدا شود |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_HOST`, `POSTGRES_PORT` | — | اگر `POSTGRES_DB` تنظیم شود PostgreSQL استفاده می‌شود (`pip install "psycopg[binary]"`) |
| `SMS_PROVIDER` | `test` | `test` فقط لاگ می‌کند؛ `kavenegar` ارسال واقعی |
| `SMS_API_KEY`, `SMS_SENDER` | — | کلید و شماره‌ی فرستنده‌ی سرویس پیامک |
| `SMS_ENABLED` | `1` | خاموش کردن کامل پیامک با `0` |
| `GARAGE_NAME` | `تعمیرگاه` | نام تعمیرگاه در متن پیامک‌ها |
| `SERVICE_REMINDER_DAYS_BEFORE` | `3` | چند روز قبل از «تاریخ سرویس بعدی» یادآوری ارسال شود |
| `BACKUP_DIR`, `BACKUP_KEEP` | `backups/`, `14` | محل و تعداد نسخه‌های پشتیبان |

کارهای روزانه (cron):

```
# یادآوری سرویس دوره‌ای به مشتریان (ساعت ۱۰ صبح)
0 10 * * *  cd /path/to/repair-club-backend && .venv/bin/python manage.py send_service_reminders
# پشتیبان‌گیری از دیتابیس و عکس‌ها (ساعت ۲ بامداد)
0 2 * * *   cd /path/to/repair-club-backend && .venv/bin/python manage.py backup_db
```

نقش‌های کاربری: «مدیر» (`is_staff`)، «پذیرش» و «حسابدار» (گروه‌های `reception` و `accountant`).
کاربران پنل از داخل برنامه (منوی «کاربران و دسترسی‌ها») ساخته می‌شوند.
