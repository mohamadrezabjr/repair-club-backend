"""ثبت پرداخت‌های حقوق، مساعده و وام در هزینه‌های حسابداری."""
from accounting_app.models import Transaction, TransactionCategory

CAT_SALARY = 'حقوق و دستمزد'
CAT_ADVANCE = 'مساعده کارکنان'
CAT_LOAN = 'وام کارکنان'
CAT_LOAN_REPAY = 'بازپرداخت وام کارکنان'

VALID_METHODS = {'cash', 'card', 'transfer'}


def record(kind, category, title, amount, date, method='cash', description=''):
    if not amount or amount <= 0:
        return None
    cat, _ = TransactionCategory.objects.get_or_create(name=category, kind=kind)
    return Transaction.objects.create(
        kind=kind, title=title[:150], amount=amount, category=cat,
        payment_method=method if method in VALID_METHODS else 'cash',
        occurred_at=date, description=description or None,
    )
