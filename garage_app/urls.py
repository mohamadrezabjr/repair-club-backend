from garage_app.views.counter_sale import CounterSaleAPIView, CounterSaleCancelAPIView
from django.urls import path
from garage_app.views.car import CarListCreateAPIView, CarRetrieveUpdateDestroyAPIView, CarModelListCreateAPIView, \
    CarModelRetrieveUpdateDestroyAPIView, car_is_in_garage, CarSearchAPIView, CarHistoryAPIView
from garage_app.views.service import ServiceCategoryDetailAPIView, ServiceCategoryListCreateAPIView, \
    ServiceRetrieveUpdateDestroyAPIView, ServiceListCreateAPIView, \
    ServiceOrderListCreateAPIView, ServiceOrderRetrieveUpdateDestroyAPIView
from garage_app.views.staff import StaffListCreateAPIView, StaffRetrieveUpdateDestroyAPIView, StaffRoleListCreateAPIView, StaffRoleRetrieveUpdateDestroyAPIView
from garage_app.views.plate import PlateRecognizeAPIView
from garage_app.views.visit_import import VisitImportAPIView
from garage_app.views.board import WorkshopBoardStatsAPIView
from garage_app.views.customer import CustomerListAPIView, CustomerDetailAPIView, CustomerExportAPIView
from garage_app.views.visit import VisitListCreateAPIView, VistRetrieveUpdateDestroyAPIView, VisitAddOrdersAPIView, VisitSearchAPIView, VisitIssueInvoiceAPIView, VisitPhotoUploadAPIView, VisitPhotoDeleteAPIView

urlpatterns = [
    path('cars/', CarListCreateAPIView.as_view(), name="car_list"),
    path('cars/<int:pk>', CarRetrieveUpdateDestroyAPIView.as_view(), name="car_retrieve"),
    path('cars/search/', CarSearchAPIView.as_view(), name="car_search"),
    path('cars/<int:pk>/history/', CarHistoryAPIView.as_view(), name="car_history"),

    path('models/', CarModelListCreateAPIView.as_view(), name="car_model_list_create"),
    path('models/<int:pk>', CarModelRetrieveUpdateDestroyAPIView.as_view(), name="car_model_retrieve_update_destroy"),

    path('services/', ServiceListCreateAPIView.as_view(), name="service_list_create"),
    path('service-categories/', ServiceCategoryListCreateAPIView.as_view(), name='service_category_list'),
    path('service-categories/<int:pk>/', ServiceCategoryDetailAPIView.as_view(), name='service_category_detail'),
    path('services/<int:pk>', ServiceRetrieveUpdateDestroyAPIView.as_view(), name="service_retrieve_update_destroy"),

    path('service_orders/', ServiceOrderListCreateAPIView.as_view(), name="service_order_list_create"),
    path('service_orders/<int:pk>/', ServiceOrderRetrieveUpdateDestroyAPIView.as_view(), name="service_order_retrieve_update_destroy"),

    path('staff/', StaffListCreateAPIView.as_view(), name="staff_list_create"),
    path('staff/<int:pk>/', StaffRetrieveUpdateDestroyAPIView.as_view(), name="staff_retrieve_update_destroy"),
    path('staff/roles/', StaffRoleListCreateAPIView.as_view(), name="staff_role_list_create"),
    path('staff/roles/<int:pk>/', StaffRoleRetrieveUpdateDestroyAPIView.as_view(), name="staff_role_retrieve_update_destroy"),

    path('customers/', CustomerListAPIView.as_view(), name="customer_list"),
    path('customers/export/', CustomerExportAPIView.as_view(), name="customer_export"),
    path('customers/<uuid:pk>/', CustomerDetailAPIView.as_view(), name="customer_detail"),
    path('board/', WorkshopBoardStatsAPIView.as_view(), name="workshop_board"),
    path('visits/import/', VisitImportAPIView.as_view(), name="visit_import"),
    path('counter-sales/', CounterSaleAPIView.as_view(), name="counter_sales"),
    path('counter-sales/<int:pk>/cancel/', CounterSaleCancelAPIView.as_view(), name="counter_sale_cancel"),
    path('visits/search/', VisitSearchAPIView.as_view(), name="visit_search"),
    path('visits/', VisitListCreateAPIView.as_view(), name="visit_list_create"),
    path('visits/<int:pk>/', VistRetrieveUpdateDestroyAPIView.as_view(), name="visit_retrieve_update_destroy"),
    path('visits/<int:visit_id>/orders/', VisitAddOrdersAPIView.as_view(), name="visit_add_orders"),
    path('visits/<int:pk>/invoice/', VisitIssueInvoiceAPIView.as_view(), name="visit_issue_invoice"),
    path('visits/<int:pk>/photos/', VisitPhotoUploadAPIView.as_view(), name="visit_photo_upload"),
    path('visit-photos/<int:pk>/', VisitPhotoDeleteAPIView.as_view(), name="visit_photo_delete"),

    path('cars/is_in_garage/', car_is_in_garage, name="car_is_in_garage"),
    path('plate-recognize/', PlateRecognizeAPIView.as_view(), name="plate_recognize"),
]
