from decimal import Decimal
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class Shop(models.Model):
    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, blank=True)
    location = models.CharField(max_length=150, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Profile(models.Model):
    ROLE_OWNER = "owner"
    ROLE_CASHIER = "cashier"
    ROLE_CHOICES = [
        (ROLE_OWNER, "Shop Owner"),
        (ROLE_CASHIER, "Cashier"),
    ]

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="profiles",
        null=True,
        blank=True,
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_CASHIER)

    def __str__(self):
        shop_name = self.shop.name if self.shop else "No Shop"
        return f"{self.user.username} - {shop_name} ({self.get_role_display()})"


@receiver(post_save, sender=User)
def create_or_save_user_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)
    else:
        Profile.objects.get_or_create(user=instance)


class Product(models.Model):
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=120)
    buying_price = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    wholesale_price = models.DecimalField(max_digits=12, decimal_places=2)
    retail_price = models.DecimalField(max_digits=12, decimal_places=2)
    stock_qty = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    min_stock = models.DecimalField(max_digits=12, decimal_places=2, default=5)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["shop", "name"],
                name="unique_product_name_per_shop",
            )
        ]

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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=30, blank=True)
    balance_due = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["shop", "name"],
                name="unique_customer_name_per_shop",
            )
        ]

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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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
    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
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


class CustomerOrder(models.Model):
    STATUS_CHOICES = [
        ("pending", "Bado"),
        ("paid", "Imeshalipiwa"),
        ("collected", "Imeshachukuliwa"),
        ("completed", "Imeshalipiwa & Imeshachukuliwa"),
    ]

    shop = models.ForeignKey(
        Shop,
        on_delete=models.CASCADE,
        related_name="%(class)ss",
        null=True,
        blank=True,
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="customer_orders",
    )
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=30, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    amount_paid = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    note = models.CharField(max_length=255, blank=True)
    stock_deducted = models.BooleanField(default=False)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    @property
    def total_amount(self):
        total = sum(
            (item.quantity * item.unit_price for item in self.items.all()),
            Decimal("0.00"),
        )
        return total

    @property
    def balance_due(self):
        diff = self.total_amount - self.amount_paid
        return diff if diff > Decimal("0.00") else Decimal("0.00")

    def __str__(self):
        return f"Order #{self.id} - {self.customer_name} ({self.get_status_display()})"


class CustomerOrderItem(models.Model):
    order = models.ForeignKey(
        CustomerOrder, on_delete=models.CASCADE, related_name="items"
    )
    product = models.ForeignKey(
        Product, on_delete=models.CASCADE, related_name="customer_order_items"
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)

    @property
    def subtotal(self):
        return self.quantity * self.unit_price

    def __str__(self):
        return f"{self.product.name} x {self.quantity}"