from django.urls import path
from accounting_app.views.transaction import (
    TransactionListCreateAPIView,
    TransactionRetrieveUpdateDestroyAPIView,
    TransactionCategoryListCreateAPIView,
    TransactionCategoryRetrieveUpdateDestroyAPIView,
)
from accounting_app.views.cheque import (
    ChequeListCreateAPIView,
    ChequeRetrieveUpdateDestroyAPIView,
)
from accounting_app.views.report import (
    AccountingSummaryAPIView,
    AccountingTrendAPIView,
    AccountingChartsAPIView,
    DailyReportAPIView,
    DayReportAPIView,
    DebtorsAPIView,
    ExportCSVAPIView,
    StaffPerformanceAPIView,
    TopItemsAPIView,
)
from accounting_app.views.debtors import DebtorCustomerPayAPIView, DebtorCustomersAPIView
from accounting_app.views.payables import PayablesAPIView
from accounting_app.views.payment import (
    CashClosingDetailAPIView,
    CashClosingListCreateAPIView,
    PaymentDestroyAPIView,
    PaymentListCreateAPIView,
)

urlpatterns = [
    path('reports/summary/', AccountingSummaryAPIView.as_view(), name='accounting-summary'),
    path('reports/charts/', AccountingChartsAPIView.as_view(), name='accounting-charts'),
    path('reports/trend/', AccountingTrendAPIView.as_view(), name='accounting-trend'),
    path('reports/top-items/', TopItemsAPIView.as_view(), name='accounting-top-items'),
    path('reports/staff/', StaffPerformanceAPIView.as_view(), name='accounting-staff'),
    path('reports/daily/', DailyReportAPIView.as_view(), name='accounting-daily'),
    path('reports/day/', DayReportAPIView.as_view(), name='accounting-day'),
    path('debtors/', DebtorsAPIView.as_view(), name='accounting-debtors'),
    path('debtors/customers/', DebtorCustomersAPIView.as_view(), name='accounting-debtor-customers'),
    path('debtors/customers/<uuid:owner_id>/pay/', DebtorCustomerPayAPIView.as_view(), name='accounting-debtor-customer-pay'),
    path('payables/', PayablesAPIView.as_view(), name='accounting-payables'),
    path('export/<str:kind>/', ExportCSVAPIView.as_view(), name='accounting-export'),

    path('payments/', PaymentListCreateAPIView.as_view(), name='payment-list'),
    path('payments/<int:pk>/', PaymentDestroyAPIView.as_view(), name='payment-detail'),
    path('cash-closings/', CashClosingListCreateAPIView.as_view(), name='cash-closing-list'),
    path('cash-closings/<int:pk>/', CashClosingDetailAPIView.as_view(), name='cash-closing-detail'),

    path('transactions/', TransactionListCreateAPIView.as_view(), name='transaction-list'),
    path('transactions/<int:pk>/', TransactionRetrieveUpdateDestroyAPIView.as_view(), name='transaction-detail'),

    path('categories/', TransactionCategoryListCreateAPIView.as_view(), name='category-list'),
    path('categories/<int:pk>/', TransactionCategoryRetrieveUpdateDestroyAPIView.as_view(), name='category-detail'),

    path('cheques/', ChequeListCreateAPIView.as_view(), name='cheque-list'),
    path('cheques/<int:pk>/', ChequeRetrieveUpdateDestroyAPIView.as_view(), name='cheque-detail'),
]
