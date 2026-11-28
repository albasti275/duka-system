from django.contrib import admin
from .models import Customer, DebtPayment, Expense, Product, Profile, ReturnInward, Sale


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role")
    list_filter = ("role",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "wholesale_price",
        "retail_price",
        "stock_qty",
        "min_stock",
        "is_low_stock",
    )
    search_fields = ("name",)


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "balance_due")
    search_fields = ("name", "phone")


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "customer",
        "sale_type",
        "quantity",
        "total_amount",
        "amount_paid",
        "payment_method",
        "recorded_by",
        "created_at",
    )
    list_filter = ("sale_type", "payment_method")


@admin.register(DebtPayment)
class DebtPaymentAdmin(admin.ModelAdmin):
    list_display = ("customer", "amount", "payment_method", "paid_date", "recorded_by")


@admin.register(ReturnInward)
class ReturnInwardAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "customer",
        "quantity",
        "refund_or_credit_amount",
        "restock",
        "recorded_by",
        "created_at",
    )

@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("title", "amount", "payment_method", "recorded_by", "created_at")
    list_filter = ("payment_method",)