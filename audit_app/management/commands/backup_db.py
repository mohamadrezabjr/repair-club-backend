"""
پشتیبان‌گیری از دیتابیس و فایل‌های آپلودی.
  python manage.py backup_db            # یک نسخه می‌سازد و فقط BACKUP_KEEP نسخه‌ی آخر را نگه می‌دارد
برای اجرای خودکار روزانه (cron):
  0 2 * * *  cd /path/to/repair-club-backend && .venv/bin/python manage.py backup_db
"""
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = 'پشتیبان‌گیری از دیتابیس (SQLite یا PostgreSQL) و پوشه‌ی media'

    def add_arguments(self, parser):
        parser.add_argument('--keep', type=int, default=None, help='تعداد نسخه‌های نگه‌داشته‌شده')
        parser.add_argument('--no-media', action='store_true', help='بدون پشتیبان از عکس‌ها')

    def handle(self, *args, **opts):
        backup_dir = settings.BACKUP_DIR
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
        engine = connection.settings_dict['ENGINE']

        if engine.endswith('sqlite3'):
            target = backup_dir / f'db-{stamp}.sqlite3'
            src = sqlite3.connect(str(connection.settings_dict['NAME']))
            dst = sqlite3.connect(str(target))
            with dst:
                src.backup(dst)  # کپی سازگار حتی وقتی سرور در حال کار است
            src.close()
            dst.close()
        elif 'postgresql' in engine:
            target = backup_dir / f'db-{stamp}.dump'
            cfg = connection.settings_dict
            env = {**os.environ, 'PGPASSWORD': cfg.get('PASSWORD') or ''}
            cmd = ['pg_dump', '-Fc', '-h', cfg.get('HOST') or 'localhost', '-p', str(cfg.get('PORT') or 5432),
                   '-U', cfg.get('USER') or 'postgres', '-f', str(target), cfg['NAME']]
            try:
                subprocess.run(cmd, check=True, env=env)
            except (OSError, subprocess.CalledProcessError) as exc:
                raise CommandError(f'pg_dump ناموفق بود: {exc}')
        else:
            raise CommandError(f'موتور دیتابیس پشتیبانی نمی‌شود: {engine}')
        self.stdout.write(self.style.SUCCESS(f'دیتابیس: {target}'))

        media_root = getattr(settings, 'MEDIA_ROOT', None)
        if not opts['no_media'] and media_root and os.path.isdir(media_root):
            archive = shutil.make_archive(str(backup_dir / f'media-{stamp}'), 'zip', media_root)
            self.stdout.write(self.style.SUCCESS(f'عکس‌ها: {archive}'))

        keep = opts['keep'] if opts['keep'] is not None else settings.BACKUP_KEEP
        for prefix in ('db-', 'media-'):
            files = sorted(p for p in backup_dir.iterdir() if p.name.startswith(prefix))
            for old in files[:-keep] if keep > 0 else []:
                old.unlink()
