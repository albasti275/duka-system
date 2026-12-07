from django.urls import path
from . import views

urlpatterns = [
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("", views.dashboard_view, name="dashboard"),
    path("bidhaa/", views.products_view, name="products"),
    path("mauzo/mpya/", views.record_sale_view, name="record_sale"),
    path("madeni/", views.customer_debts_view, name="customer_debts"),
    path("return-inward/", views.record_return_inward_view, name="return_inward"),
    path("matumizi/", views.expenses_view, name="expenses"),
    path("orders/", views.customer_orders_view, name="customer_orders"),
]