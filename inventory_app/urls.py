from django.urls import path
from inventory_app.views.product import ProductSetCategoryAPIView
from inventory_app.views.product import ProductListCreateAPIView, ProductTypeListCreateAPIView,\
    ProductRetrieveUpdateDestroyAPIView, ProductTypeRetrieveUpdateDestroyAPIView, \
    ProductTypeRetrieveUpdateDestroyAPIView,ProductOrderListCreateAPIView, ProductOrderRetrieveUpdateDestroyAPIView
from inventory_app.views.stock import StockEntryListCreateAPIView, StockEntryRetrieveDestroyAPIView, \
    InventoryReportAPIView, SupplierListCreateAPIView, SupplierDetailAPIView, \
    SupplierPaymentListCreateAPIView, SupplierPaymentDestroyAPIView

from inventory_app.views.ledger import ProductAdjustAPIView, StockAdjustmentListAPIView, \
    ProductLedgerAPIView, ProductExportCSVAPIView, ProductImportAPIView

urlpatterns = [
    path('products/export/', ProductExportCSVAPIView.as_view(), name='product-export'),
    path('products/set-category/', ProductSetCategoryAPIView.as_view(), name='product-set-category'),
    path('products/import/', ProductImportAPIView.as_view(), name='product-import'),
    path('products/<int:pk>/adjust/', ProductAdjustAPIView.as_view(), name='product-adjust'),
    path('products/<int:pk>/ledger/', ProductLedgerAPIView.as_view(), name='product-ledger'),
    path('adjustments/', StockAdjustmentListAPIView.as_view(), name='stock-adjustment-list'),
    path('report/', InventoryReportAPIView.as_view(), name='inventory-report'),

    path('suppliers/', SupplierListCreateAPIView.as_view(), name='supplier-list'),
    path('suppliers/<int:pk>/', SupplierDetailAPIView.as_view(), name='supplier-detail'),
    path('supplier_payments/', SupplierPaymentListCreateAPIView.as_view(), name='supplier-payment-list'),
    path('supplier_payments/<int:pk>/', SupplierPaymentDestroyAPIView.as_view(), name='supplier-payment-detail'),

    path('stock_entries/', StockEntryListCreateAPIView.as_view(), name='stock-entry-list'),
    path('stock_entries/<int:pk>/', StockEntryRetrieveDestroyAPIView.as_view(), name='stock-entry-detail'),

    path('products/', ProductListCreateAPIView.as_view(), name='product-list'),
    path('products/<int:pk>/', ProductRetrieveUpdateDestroyAPIView.as_view(), name='product-detail'),

    path('product_types/', ProductTypeListCreateAPIView.as_view(), name='product-type-list'),
    path('product_types/<int:pk>/', ProductTypeRetrieveUpdateDestroyAPIView.as_view(), name='product-type-detail'),

    path('product_orders/', ProductOrderListCreateAPIView.as_view(), name='product-order-list'),
    path('product_orders/<int:pk>/', ProductOrderRetrieveUpdateDestroyAPIView.as_view(), name='product-order-detail'),
]