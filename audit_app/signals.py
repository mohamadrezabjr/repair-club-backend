from django.apps import apps
from django.db.models.signals import post_delete, post_save, pre_save

from audit_app.context import get_current_user

TRACKED = [
    'accounting_app.Transaction', 'accounting_app.Cheque', 'accounting_app.Payment', 'accounting_app.CashClosing',
    'garage_app.Visit', 'garage_app.ServiceOrder', 'garage_app.Staff',
    'inventory_app.Product', 'inventory_app.ProductOrder', 'inventory_app.StockEntry',
    'inventory_app.Supplier', 'inventory_app.SupplierPayment', 'inventory_app.StockAdjustment',
    'payroll_app.PayrollSettings', 'payroll_app.StaffPayProfile', 'payroll_app.PayItem', 'payroll_app.Loan',
    'payroll_app.PayRun', 'payroll_app.PayRunLine',
]
IGNORED_FIELDS = {'created_at', 'updated_at', 'checklist', 'breakdown'}


def _snapshot(instance):
    data = {}
    for f in instance._meta.concrete_fields:
        if f.name in IGNORED_FIELDS:
            continue
        v = getattr(instance, f.attname)
        data[f.name] = v if isinstance(v, (int, float, str, bool, type(None))) else str(v)
    return data


def _log(instance, action, changes):
    from audit_app.models import AuditLog
    user = get_current_user()
    try:
        AuditLog.objects.create(
            user=user if user is not None and user.pk else None,
            action=action,
            model=instance._meta.label,
            model_label=str(instance._meta.verbose_name),
            object_id=str(instance.pk),
            object_repr=str(instance)[:255],
            changes=changes,
        )
    except Exception:  # ثبت سابقه نباید عملیات اصلی را خراب کند
        pass


def on_pre_save(sender, instance, **kwargs):
    if instance.pk:
        old = sender._default_manager.filter(pk=instance.pk).first()
        instance._audit_old = _snapshot(old) if old else None
    else:
        instance._audit_old = None


def on_post_save(sender, instance, created, **kwargs):
    new = _snapshot(instance)
    if created:
        _log(instance, 'create', {k: [None, v] for k, v in new.items() if v not in (None, '')})
        return
    old = getattr(instance, '_audit_old', None) or {}
    diff = {k: [old.get(k), v] for k, v in new.items() if old.get(k) != v}
    if diff:
        _log(instance, 'update', diff)


def on_post_delete(sender, instance, **kwargs):
    _log(instance, 'delete', {k: [v, None] for k, v in _snapshot(instance).items() if v not in (None, '')})


def register():
    for label in TRACKED:
        model = apps.get_model(label)
        uid = f'audit_{label}'
        pre_save.connect(on_pre_save, sender=model, dispatch_uid=uid + '_pre')
        post_save.connect(on_post_save, sender=model, dispatch_uid=uid + '_post')
        post_delete.connect(on_post_delete, sender=model, dispatch_uid=uid + '_del')
