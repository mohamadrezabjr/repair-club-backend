from django.urls import path

from payroll_app import views

urlpatterns = [
    path('settings/', views.PayrollSettingsAPIView.as_view()),
    path('profiles/', views.StaffPayProfileListAPIView.as_view()),
    path('profiles/<int:staff_id>/', views.StaffPayProfileDetailAPIView.as_view()),
    path('items/', views.PayItemListCreateAPIView.as_view()),
    path('items/<int:pk>/', views.PayItemDetailAPIView.as_view()),
    path('loans/', views.LoanListCreateAPIView.as_view()),
    path('loans/<int:pk>/', views.LoanDetailAPIView.as_view()),
    path('loans/<int:pk>/repay/', views.LoanRepayAPIView.as_view()),
    path('preview/', views.PayrollPreviewAPIView.as_view()),
    path('runs/', views.PayRunListCreateAPIView.as_view()),
    path('runs/<int:pk>/', views.PayRunDetailAPIView.as_view()),
    path('runs/<int:pk>/<str:action>/', views.PayRunActionAPIView.as_view()),
    path('lines/', views.PayRunLineListAPIView.as_view()),
]
