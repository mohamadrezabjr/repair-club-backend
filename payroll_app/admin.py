from django.contrib import admin

from payroll_app.models import Loan, PayItem, PayrollSettings, PayRun, PayRunLine, StaffPayProfile

admin.site.register([PayrollSettings, StaffPayProfile, PayItem, Loan, PayRun, PayRunLine])
