from decimal import Decimal
from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class Profile(models.Model):
    ROLE_CHOICES = [
        ("owner", "Owner"),
        ("cashier", "Cashier"),
    ]
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="cashier")

    def __str__(self):
        return f"{self.user.username} ({self.role})"


@receiver(post_save, sender=User)
def create_or_save_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)
    else:
        Profile.objects.get_or_create(user=instance)


class Product(models.Model):
    name = models.CharField(max_length=120)
    buying_price = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    wholesale_price = models.DecimalField(max_digits=12, decimal_places=2)
    retail_price = models.DecimalField(max_digits=12, decimal_places=2)
    stock_qty = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    min_stock = models.DecimalField(max_digits=12, decimal_places=2, default=5)

    @property
    def is_low_stock(self):
        return self.stock_qty <= self.min_stock

    def __str__(self):
        return self.name


class StockPurchase(models.Model):
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("mobile_money", "Mobile Money"),
        ("credit", "Mkopo"),
    ]
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="purchases"
    )
    supplier_name = models.CharField(max_length=150)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    buying_price = models.DecimalField(max_digits=12, decimal_places=2)
    total_cost = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="cash"
    )
    amount_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    amount_due = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def credit_amount(self):
        diff = self.total_cost - self.amount_paid
        return diff if diff > Decimal("0.00") else Decimal("0.00")

    def save(self, *args, **kwargs):
        qty = Decimal(str(self.quantity or 0))
        price = Decimal(str(self.buying_price or 0))
        self.total_cost = qty * price

        if self.payment_method in ("cash", "mobile_money"):
            self.amount_paid = self.total_cost
            self.amount_due = Decimal("0.00")
        else:
            paid = Decimal(str(self.amount_paid or 0))
            if paid < Decimal("0.00"):
                paid = Decimal("0.00")
            if paid > self.total_cost:
                paid = self.total_cost
            self.amount_paid = paid
            self.amount_due = self.total_cost - self.amount_paid

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.product.name} - {self.supplier_name} ({self.quantity})"


class SupplierDebtPayment(models.Model):
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("mobile_money", "Mobile Money"),
    ]
    purchase = models.ForeignKey(
        StockPurchase, on_delete=models.CASCADE, related_name="debt_payments"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="cash"
    )
    paid_date = models.DateField()
    note = models.CharField(max_length=250, blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.purchase.supplier_name} - {self.amount} ({self.paid_date})"


class Customer(models.Model):
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    balance_due = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    def __str__(self):
        return self.name


class Sale(models.Model):
    SALE_TYPE_CHOICES = [
        ("retail", "Rejareja"),
        ("wholesale", "Jumla"),
    ]
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("mobile_money", "Mobile Money"),
        ("credit", "Mkopo"),
    ]
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True
    )
    sale_type = models.CharField(
        max_length=20, choices=SALE_TYPE_CHOICES, default="retail"
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="cash"
    )
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def credit_amount(self):
        diff = self.total_amount - self.amount_paid
        return diff if diff > 0 else 0

    def __str__(self):
        return f"{self.product.name} - {self.quantity}"


class DebtPayment(models.Model):
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("mobile_money", "Mobile Money"),
    ]
    customer = models.ForeignKey(
        Customer, on_delete=models.CASCADE, related_name="payments"
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="cash"
    )
    paid_date = models.DateField()
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.customer.name} - {self.amount} ({self.paid_date})"


class ReturnInward(models.Model):
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    refund_or_credit_amount = models.DecimalField(max_digits=12, decimal_places=2)
    restock = models.BooleanField(default=True)
    reason = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Return: {self.product.name} ({self.quantity})"


class Expense(models.Model):
    PAYMENT_CHOICES = [
        ("cash", "Cash"),
        ("mobile_money", "Mobile Money"),
    ]
    title = models.CharField(max_length=150)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(
        max_length=20, choices=PAYMENT_CHOICES, default="cash"
    )
    note = models.CharField(max_length=250, blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} - {self.amount}"