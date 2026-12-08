from decimal import Decimal, InvalidOperation
import json
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .models import (
    Customer,
    CustomerOrder,
    CustomerOrderItem,
    DebtPayment,
    Expense,
    Product,
    Profile,
    ReturnInward,
    Sale,
    Shop,
    StockPurchase,
    SupplierDebtPayment,
)


def get_user_shop(user):
    if not user or not user.is_authenticated:
        return None
    profile = getattr(user, "profile", None)
    if not profile or not profile.shop:
        return None
    if not profile.shop.is_active and not user.is_superuser:
        return None
    return profile.shop


def require_user_shop(request):
    shop = get_user_shop(request.user)
    if not shop:
        raise PermissionDenied("Akaunti yako haijaunganishwa na duka lolote lililo hai.")
    return shop


def is_owner(user):
    return hasattr(user, "profile") and user.profile.role == "owner"


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")

    error = None
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect("dashboard")
        error = "Username au password si sahihi."

    return render(request, "shop/login.html", {"error": error})


@login_required
def logout_view(request):
    logout(request)
    return redirect("login")


@login_required
def dashboard_view(request):
    shop = require_user_shop(request)

    wholesale_paid = (
        Sale.objects.filter(shop=shop, sale_type="wholesale").aggregate(
            total=Sum("amount_paid")
        )["total"]
        or Decimal("0.00")
    )
    retail_paid = (
        Sale.objects.filter(shop=shop, sale_type="retail").aggregate(
            total=Sum("amount_paid")
        )["total"]
        or Decimal("0.00")
    )
    total_debt_payments = (
        DebtPayment.objects.filter(shop=shop).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    total_money_in = wholesale_paid + retail_paid + total_debt_payments

    total_expenses = (
        Expense.objects.filter(shop=shop).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    net_after_expenses = total_money_in - total_expenses

    total_money_out_credit = (
        Customer.objects.filter(shop=shop).aggregate(total=Sum("balance_due"))["total"]
        or Decimal("0.00")
    )
    total_supplier_debt = (
        StockPurchase.objects.filter(shop=shop).aggregate(total=Sum("amount_due"))[
            "total"
        ]
        or Decimal("0.00")
    )

    total_return_inwards = (
        ReturnInward.objects.filter(shop=shop).aggregate(
            total=Sum("refund_or_credit_amount")
        )["total"]
        or Decimal("0.00")
    )

    low_stock_products = Product.objects.filter(
        shop=shop, stock_qty__lte=F("min_stock")
    ).order_by("name")
    recent_sales = (
        Sale.objects.filter(shop=shop)
        .select_related("product", "customer", "recorded_by")
        .order_by("-created_at")[:10]
    )

    owner_access = is_owner(request.user)
    wholesale_sales_value = Decimal("0.00")
    retail_sales_value = Decimal("0.00")
    total_sales_value = Decimal("0.00")
    total_profit = Decimal("0.00")
    product_trends = []

    if owner_access:
        wholesale_sales_value = (
            Sale.objects.filter(shop=shop, sale_type="wholesale").aggregate(
                total=Sum("total_amount")
            )["total"]
            or Decimal("0.00")
        )
        retail_sales_value = (
            Sale.objects.filter(shop=shop, sale_type="retail").aggregate(
                total=Sum("total_amount")
            )["total"]
            or Decimal("0.00")
        )
        total_sales_value = wholesale_sales_value + retail_sales_value

        sales_items = Sale.objects.filter(shop=shop).select_related("product")
        gross_margin = Decimal("0.00")
        for s in sales_items:
            unit_cost = s.product.buying_price
            if unit_cost <= Decimal("0.00"):
                unit_cost = (
                    s.product.wholesale_price
                    if s.sale_type == "retail"
                    else Decimal("0.00")
                )
            unit_sale_price = (
                s.total_amount / s.quantity if s.quantity > 0 else Decimal("0.00")
            )
            gross_margin += (unit_sale_price - unit_cost) * s.quantity

        total_profit = gross_margin - total_return_inwards - total_expenses

        raw_trends = list(
            Sale.objects.filter(shop=shop)
            .values("product__id", "product__name")
            .annotate(
                total_qty=Sum("quantity"),
                total_revenue=Sum("total_amount"),
            )
            .order_by("-total_qty")[:8]
        )
        max_qty = max(
            (item["total_qty"] for item in raw_trends if item["total_qty"]),
            default=Decimal("1"),
        )
        for item in raw_trends:
            qty = item["total_qty"] or Decimal("0.00")
            pct = int((qty / max_qty) * 100) if max_qty > 0 else 0
            product_trends.append(
                {
                    "name": item["product__name"],
                    "total_qty": qty,
                    "total_revenue": item["total_revenue"] or Decimal("0.00"),
                    "trend_pct": max(5, min(100, pct)) if qty > 0 else 0,
                }
            )

    context = {
        "shop": shop,
        "wholesale_paid": wholesale_paid,
        "retail_paid": retail_paid,
        "total_debt_payments": total_debt_payments,
        "total_money_in": total_money_in,
        "total_expenses": total_expenses,
        "net_after_expenses": net_after_expenses,
        "total_money_out_credit": total_money_out_credit,
        "total_supplier_debt": total_supplier_debt,
        "total_return_inwards": total_return_inwards,
        "low_stock_products": low_stock_products,
        "low_stock_count": low_stock_products.count(),
        "recent_sales": recent_sales,
        "is_owner": owner_access,
        "wholesale_sales_value": wholesale_sales_value,
        "retail_sales_value": retail_sales_value,
        "total_sales_value": total_sales_value,
        "total_profit": total_profit,
        "product_trends": product_trends,
    }
    return render(request, "shop/dashboard.html", context)

@login_required
@transaction.atomic
def products_view(request):
    shop = require_user_shop(request)
    products = (
        Product.objects.filter(shop=shop)
        .annotate(
            total_purchased_qty=Sum("purchases__quantity"),
            total_purchase_cost=Sum(
                F("purchases__quantity") * F("purchases__buying_price")
            ),
        )
        .order_by("name")
    )
    owner_access = is_owner(request.user)
    error = None
    success = None

    if request.method == "POST":
        if not owner_access:
            error = "Huna ruhusa ya kuongeza bidhaa au kubadilisha stock (Read-only kwa Cashier)."
        else:
            action = request.POST.get("action")
            try:
                if action == "add_product":
                    name = request.POST.get("name", "").strip()
                    buying_price = Decimal(request.POST.get("buying_price", "0"))
                    stock_qty = Decimal(request.POST.get("stock_qty", "0"))
                    min_stock = Decimal(request.POST.get("min_stock", "5"))
                    supplier_name = request.POST.get("supplier_name", "").strip()
                    payment_method = request.POST.get("payment_method", "cash")
                    amount_paid_raw = request.POST.get("amount_paid", "").strip()

                    if (
                        not name
                        or buying_price < 0
                        or stock_qty < 0
                        or min_stock < 0
                    ):
                        error = "Tafadhali jaza taarifa za bidhaa kwa usahihi."
                    elif Product.objects.filter(shop=shop, name__iexact=name).exists():
                        error = f"Bidhaa '{name}' tayari ipo kwenye duka hili."
                    elif payment_method == "credit" and not supplier_name:
                        error = "Weka jina la supplier kwa manunuzi ya mkopo."
                    else:
                        product = Product.objects.create(
                            shop=shop,
                            name=name,
                            buying_price=buying_price,
                            wholesale_price=Decimal("0.00"),
                            retail_price=Decimal("0.00"),
                            stock_qty=stock_qty,
                            min_stock=min_stock,
                        )
                        if stock_qty > 0:
                            total_cost = stock_qty * buying_price
                            if payment_method in ("cash", "mobile_money"):
                                paid_val = total_cost
                            else:
                                paid_val = (
                                    Decimal(amount_paid_raw)
                                    if amount_paid_raw
                                    else Decimal("0.00")
                                )
                            StockPurchase.objects.create(
                                shop=shop,
                                product=product,
                                supplier_name=supplier_name or "Supplier Mkuu",
                                quantity=stock_qty,
                                buying_price=buying_price,
                                payment_method=payment_method,
                                amount_paid=paid_val,
                                recorded_by=request.user,
                            )
                        success = f"Bidhaa '{name}' imeongezwa."

                elif action == "restock":
                    product = get_object_or_404(
                        Product, id=request.POST.get("product_id"), shop=shop
                    )
                    add_qty = Decimal(request.POST.get("add_qty", "0"))
                    buying_price_raw = request.POST.get("buying_price", "").strip()
                    buying_price = (
                        Decimal(buying_price_raw)
                        if buying_price_raw
                        else product.buying_price
                    )
                    supplier_name = request.POST.get("supplier_name", "").strip()
                    payment_method = request.POST.get("payment_method", "cash")
                    amount_paid_raw = request.POST.get("amount_paid", "").strip()

                    if add_qty <= 0 or buying_price < 0:
                        error = "Idadi ya kuongeza stock na bei ya kununulia lazima ziwe sahihi."
                    elif payment_method == "credit" and not supplier_name:
                        error = "Weka jina la supplier kwa manunuzi ya mkopo."
                    else:
                        total_cost = add_qty * buying_price
                        if payment_method in ("cash", "mobile_money"):
                            paid_val = total_cost
                        else:
                            paid_val = (
                                Decimal(amount_paid_raw)
                                if amount_paid_raw
                                else Decimal("0.00")
                            )

                        StockPurchase.objects.create(
                            shop=shop,
                            product=product,
                            supplier_name=supplier_name or "Supplier Mkuu",
                            quantity=add_qty,
                            buying_price=buying_price,
                            payment_method=payment_method,
                            amount_paid=paid_val,
                            recorded_by=request.user,
                        )
                        Product.objects.filter(pk=product.pk, shop=shop).update(
                            stock_qty=F("stock_qty") + add_qty,
                            buying_price=buying_price,
                        )
                        success = f"Stock ya '{product.name}' imeongezwa kwa {add_qty}."
            except (InvalidOperation, ValueError):
                error = "Weka namba sahihi."

    product_rows = []
    for p in products:
        purchased_qty = (
            p.total_purchased_qty if p.total_purchased_qty is not None else p.stock_qty
        )
        total_buying_amount = (
            p.total_purchase_cost
            if p.total_purchase_cost is not None
            else (purchased_qty * p.buying_price)
        )
        product_rows.append(
            {
                "product": p,
                "name": p.name,
                "qty": p.stock_qty,
                "total_buying_price": total_buying_amount,
                "purchased_stock": purchased_qty,
                "current_stock": p.stock_qty,
                "is_low_stock": p.is_low_stock,
            }
        )

    return render(
        request,
        "shop/products.html",
        {
            "shop": shop,
            "products": products,
            "product_rows": product_rows,
            "error": error,
            "success": success,
            "is_owner": owner_access,
        },
    )


@login_required
@transaction.atomic
def record_sale_view(request):
    shop = require_user_shop(request)
    products = Product.objects.filter(shop=shop).order_by("name")
    customers = Customer.objects.filter(shop=shop).order_by("name")
    error = None

    if request.method == "POST":
        try:
            product = get_object_or_404(
                Product, id=request.POST.get("product_id"), shop=shop
            )
            sale_type = request.POST.get("sale_type", "retail")
            quantity = Decimal(request.POST.get("quantity", "0"))
            unit_price = Decimal(request.POST.get("unit_price", "0"))
            amount_paid = Decimal(request.POST.get("amount_paid", "0"))
            payment_method = request.POST.get("payment_method", "cash")
            customer_name = request.POST.get("customer_name", "").strip()
            customer_phone = request.POST.get("customer_phone", "").strip()

            if payment_method == "credit":
                amount_paid = Decimal("0.00")

            total_amount = unit_price * quantity
            unpaid = (
                (total_amount - amount_paid)
                if payment_method == "credit"
                else Decimal("0.00")
            )

            customer = None
            if unpaid > 0 or payment_method == "credit":
                if not customer_name:
                    error = "Andika jina la mteja kwa mauzo ya mkopo au yenye baki."
                else:
                    customer = Customer.objects.filter(
                        shop=shop, name__iexact=customer_name
                    ).first()
                    if not customer:
                        customer = Customer.objects.create(
                            shop=shop, name=customer_name, phone=customer_phone
                        )
                    elif customer_phone and not customer.phone:
                        customer.phone = customer_phone
                        customer.save(update_fields=["phone"])

            if not error:
                if unit_price <= 0:
                    error = "Weka bei ya kuuzia iliyo kubwa kuliko sifuri."
                elif quantity <= 0 or quantity > product.stock_qty:
                    error = "Idadi si sahihi au stock haitoshi."
                elif amount_paid < 0 or amount_paid > total_amount:
                    error = "Kiasi kilicholipwa hakiko sahihi."
                else:
                    Sale.objects.create(
                        shop=shop,
                        product=product,
                        customer=customer,
                        sale_type=sale_type,
                        quantity=quantity,
                        total_amount=total_amount,
                        amount_paid=amount_paid,
                        payment_method=payment_method,
                        recorded_by=request.user,
                    )

                    Product.objects.filter(pk=product.pk, shop=shop).update(
                        stock_qty=F("stock_qty") - quantity
                    )

                    if unpaid > 0 and customer:
                        Customer.objects.filter(pk=customer.pk, shop=shop).update(
                            balance_due=F("balance_due") + unpaid
                        )

                    return redirect("dashboard")
        except (InvalidOperation, ValueError):
            error = "Tafadhali weka namba sahihi."

    return render(
        request,
        "shop/record_sale.html",
        {
            "shop": shop,
            "products": products,
            "customers": customers,
            "error": error,
        },
    )


@login_required
@transaction.atomic
def customer_debts_view(request):
    shop = require_user_shop(request)
    customers = Customer.objects.filter(shop=shop).prefetch_related("payments").order_by(
        "name"
    )
    supplier_purchases = (
        StockPurchase.objects.filter(shop=shop)
        .select_related("product", "recorded_by")
        .prefetch_related("debt_payments")
        .order_by("-created_at")
    )
    supplier_debts = supplier_purchases.filter(amount_due__gt=Decimal("0.00"))
    total_supplier_debt = (
        supplier_debts.aggregate(total=Sum("amount_due"))["total"]
        or Decimal("0.00")
    )
    error = None
    success = None

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "add_customer":
                name = request.POST.get("name", "").strip()
                phone = request.POST.get("phone", "").strip()
                if not name:
                    error = "Weka jina la mteja."
                elif Customer.objects.filter(shop=shop, name__iexact=name).exists():
                    error = f"Mteja '{name}' tayari yupo kwenye duka hili."
                else:
                    Customer.objects.create(shop=shop, name=name, phone=phone)
                    success = f"Mteja '{name}' ameongezwa."

            elif action == "record_payment":
                customer = get_object_or_404(
                    Customer, id=request.POST.get("customer_id"), shop=shop
                )
                amount = Decimal(request.POST.get("amount", "0"))
                payment_method = request.POST.get("payment_method", "cash")
                paid_date = request.POST.get("paid_date") or timezone.localdate()

                if amount <= 0:
                    error = "Kiasi cha malipo lazima kiwe kikubwa kuliko sifuri."
                else:
                    DebtPayment.objects.create(
                        shop=shop,
                        customer=customer,
                        amount=amount,
                        payment_method=payment_method,
                        paid_date=paid_date,
                        recorded_by=request.user,
                    )
                    new_balance = max(Decimal("0.00"), customer.balance_due - amount)
                    customer.balance_due = new_balance
                    customer.save(update_fields=["balance_due"])
                    success = f"Malipo ya {amount} kwa {customer.name} yamerekodiwa."

            elif action == "pay_supplier_debt":
                purchase = get_object_or_404(
                    StockPurchase, id=request.POST.get("purchase_id"), shop=shop
                )
                amount = Decimal(request.POST.get("amount", "0"))
                payment_method = request.POST.get("payment_method", "cash")
                paid_date = request.POST.get("paid_date") or timezone.localdate()
                note = request.POST.get("note", "").strip()

                if amount <= 0:
                    error = "Kiasi cha kulipa deni la supplier lazima kiwe kikubwa kuliko sifuri."
                elif purchase.amount_due <= Decimal("0.00"):
                    error = "Manunuzi haya hayana deni lililobaki."
                else:
                    actual_paid = min(amount, purchase.amount_due)
                    SupplierDebtPayment.objects.create(
                        shop=shop,
                        purchase=purchase,
                        amount=actual_paid,
                        payment_method=payment_method,
                        paid_date=paid_date,
                        note=note,
                        recorded_by=request.user,
                    )
                    purchase.amount_paid = purchase.amount_paid + actual_paid
                    purchase.amount_due = max(
                        Decimal("0.00"), purchase.amount_due - actual_paid
                    )
                    purchase.save(update_fields=["amount_paid", "amount_due"])
                    success = (
                        f"Malipo ya {actual_paid} kwa supplier '{purchase.supplier_name}' yamerekodiwa."
                    )
        except (InvalidOperation, ValueError):
            error = "Weka kiasi sahihi."

    return render(
        request,
        "shop/debts.html",
        {
            "shop": shop,
            "customers": customers,
            "supplier_purchases": supplier_purchases,
            "supplier_debts": supplier_debts,
            "total_supplier_debt": total_supplier_debt,
            "error": error,
            "success": success,
            "today": timezone.localdate().isoformat(),
        },
    )


@login_required
@transaction.atomic
def record_return_inward_view(request):
    shop = require_user_shop(request)
    products = Product.objects.filter(shop=shop).order_by("name")
    returns = (
        ReturnInward.objects.filter(shop=shop)
        .select_related("product", "customer", "recorded_by")
        .order_by("-created_at")[:15]
    )
    error = None

    sales_with_customers = (
        Sale.objects.filter(shop=shop, customer__isnull=False)
        .select_related("customer")
        .order_by("customer__name")
    )
    customers_map = {str(p.id): [] for p in products}
    seen_pairs = set()
    for s in sales_with_customers:
        pid = str(s.product_id)
        key = (pid, s.customer_id)
        if pid in customers_map and key not in seen_pairs:
            seen_pairs.add(key)
            customers_map[pid].append(
                {
                    "id": s.customer.id,
                    "name": s.customer.name,
                    "balance_due": str(s.customer.balance_due),
                }
            )

    if request.method == "POST":
        try:
            product = get_object_or_404(
                Product, id=request.POST.get("product_id"), shop=shop
            )
            customer_id = request.POST.get("customer_id", "").strip()
            customer = (
                Customer.objects.filter(id=customer_id, shop=shop).first()
                if customer_id
                else None
            )
            quantity = Decimal(request.POST.get("quantity", "0"))
            amount = Decimal(request.POST.get("refund_or_credit_amount", "0"))
            restock = request.POST.get("restock") == "on"
            reason = request.POST.get("reason", "").strip()

            bought_product = (
                Sale.objects.filter(shop=shop, product=product, customer=customer).exists()
                if customer
                else False
            )

            if not customer:
                error = "Chagua mteja aliyenunua bidhaa hii (kuchagua mteja ni lazima)."
            elif not bought_product:
                error = "Mteja uliyemchagua hajanunua bidhaa hii."
            elif quantity <= 0 or amount < 0:
                error = "Weka idadi na kiasi sahihi cha bidhaa iliyorudishwa."
            else:
                ReturnInward.objects.create(
                    shop=shop,
                    product=product,
                    customer=customer,
                    quantity=quantity,
                    refund_or_credit_amount=amount,
                    restock=restock,
                    reason=reason,
                    recorded_by=request.user,
                )

                if restock:
                    Product.objects.filter(pk=product.pk, shop=shop).update(
                        stock_qty=F("stock_qty") + quantity
                    )

                if amount > 0 and customer.balance_due > 0:
                    new_balance = max(Decimal("0.00"), customer.balance_due - amount)
                    customer.balance_due = new_balance
                    customer.save(update_fields=["balance_due"])

                return redirect("return_inward")
        except (InvalidOperation, ValueError):
            error = "Weka namba sahihi."

    return render(
        request,
        "shop/return_inward.html",
        {
            "shop": shop,
            "products": products,
            "customers_by_product_json": json.dumps(customers_map),
            "returns": returns,
            "error": error,
        },
    )

@login_required
@transaction.atomic
def expenses_view(request):
    shop = require_user_shop(request)
    expenses = (
        Expense.objects.filter(shop=shop)
        .select_related("recorded_by")
        .order_by("-created_at")
    )
    total_expenses = (
        Expense.objects.filter(shop=shop).aggregate(total=Sum("amount"))["total"]
        or Decimal("0.00")
    )
    error = None
    success = None

    if request.method == "POST":
        try:
            title = request.POST.get("title", "").strip()
            amount = Decimal(request.POST.get("amount", "0"))
            payment_method = request.POST.get("payment_method", "cash")
            note = request.POST.get("note", "").strip()

            if not title or amount <= 0:
                error = "Weka maelezo ya matumizi na kiasi kikubwa kuliko sifuri."
            else:
                Expense.objects.create(
                    shop=shop,
                    title=title,
                    amount=amount,
                    payment_method=payment_method,
                    note=note,
                    recorded_by=request.user,
                )
                success = f"Matumizi '{title}' ({amount}) yamerekodiwa."
                return redirect("expenses")
        except (InvalidOperation, ValueError):
            error = "Weka kiasi sahihi."

    return render(
        request,
        "shop/expenses.html",
        {
            "shop": shop,
            "expenses": expenses,
            "total_expenses": total_expenses,
            "error": error,
            "success": success,
        },
    )


@login_required
@transaction.atomic
def customer_orders_view(request):
    shop = require_user_shop(request)
    products = Product.objects.filter(shop=shop).order_by("name")
    customers = Customer.objects.filter(shop=shop).order_by("name")
    orders = (
        CustomerOrder.objects.filter(shop=shop)
        .select_related("customer", "recorded_by")
        .prefetch_related("items__product")
        .all()
    )
    error = None
    success = None

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_order":
                customer_name = request.POST.get("customer_name", "").strip()
                customer_phone = request.POST.get("customer_phone", "").strip()
                payment_type = request.POST.get("payment_type", "cash")
                amount_paid = Decimal(request.POST.get("amount_paid", "0") or "0")
                note = request.POST.get("note", "").strip()

                customer = (
                    Customer.objects.filter(shop=shop, name__iexact=customer_name).first()
                    if customer_name
                    else None
                )

                product_ids = request.POST.getlist("product_id[]")
                quantities = request.POST.getlist("quantity[]")
                unit_prices = request.POST.getlist("unit_price[]")

                parsed_items = []
                order_total = Decimal("0.00")

                for pid, qty_str, price_str in zip(product_ids, quantities, unit_prices):
                    if not pid and not qty_str.strip() and not price_str.strip():
                        continue
                    prod = get_object_or_404(Product, id=pid, shop=shop)
                    qty = Decimal(qty_str or "0")
                    price = Decimal(price_str or "0")
                    if qty <= 0 or price <= 0:
                        error = "Kila bidhaa iliyoorodheshwa lazima iwe na idadi na bei kubwa kuliko sifuri."
                        break
                    parsed_items.append((prod, qty, price))
                    order_total += qty * price

                if not error and not customer_name:
                    error = "Weka jina la mteja."
                elif not error and not parsed_items:
                    error = "Orodhesha angalau bidhaa moja kwenye order ya mteja."
                elif not error and amount_paid < 0:
                    error = "Kiasi kilicholipwa hakiwezi kuwa hasi."

                if not error:
                    insufficient = [
                        f"{prod.name} (Inahitajika {qty}, Stock {prod.stock_qty})"
                        for prod, qty, _ in parsed_items
                        if qty > prod.stock_qty
                    ]
                    if insufficient:
                        error = "Stock haitoshi kwa: " + ", ".join(insufficient)

                if not error:
                    if payment_type == "cash":
                        amount_paid = order_total
                        status_code = "completed"
                    else:
                        if amount_paid > order_total:
                            amount_paid = order_total
                        status_code = "collected"

                    if not customer:
                        customer, _ = Customer.objects.get_or_create(
                            shop=shop,
                            name__iexact=customer_name,
                            defaults={
                                "shop": shop,
                                "name": customer_name,
                                "phone": customer_phone,
                            },
                        )
                    elif customer_phone and not customer.phone:
                        customer.phone = customer_phone
                        customer.save(update_fields=["phone"])

                    order = CustomerOrder.objects.create(
                        shop=shop,
                        customer=customer,
                        customer_name=customer_name,
                        customer_phone=customer_phone or customer.phone,
                        status=status_code,
                        amount_paid=amount_paid,
                        note=note,
                        stock_deducted=True,
                        recorded_by=request.user,
                    )

                    paid_remaining = amount_paid
                    for prod, qty, price in parsed_items:
                        CustomerOrderItem.objects.create(
                            order=order,
                            product=prod,
                            quantity=qty,
                            unit_price=price,
                        )
                        line_total = qty * price
                        line_paid = min(line_total, paid_remaining)
                        paid_remaining -= line_paid

                        Sale.objects.create(
                            shop=shop,
                            product=prod,
                            customer=customer,
                            sale_type="retail",
                            quantity=qty,
                            total_amount=line_total,
                            amount_paid=line_paid,
                            payment_method="cash" if payment_type == "cash" else "credit",
                            recorded_by=request.user,
                        )
                        Product.objects.filter(pk=prod.pk, shop=shop).update(
                            stock_qty=F("stock_qty") - qty
                        )

                    balance_unpaid = order_total - amount_paid
                    if payment_type == "credit" and balance_unpaid > Decimal("0.00"):
                        Customer.objects.filter(pk=customer.pk, shop=shop).update(
                            balance_due=F("balance_due") + balance_unpaid
                        )

                    if payment_type == "cash":
                        success = f"Order ya '{customer_name}' (Cash: {order_total}) imerekodiwa, stock imepungua, na mauzo yameingia."
                    else:
                        success = f"Order ya '{customer_name}' (Mkopo — Amelipa {amount_paid}, Baki {balance_unpaid}) imerekodiwa, stock imepungua, na baki limeingia kwenye madeni."

            elif action == "record_credit_payment":
                order = get_object_or_404(
                    CustomerOrder.objects.filter(shop=shop)
                    .select_related("customer")
                    .prefetch_related("items__product"),
                    id=request.POST.get("order_id"),
                )
                extra_paid = Decimal(request.POST.get("extra_paid", "0") or "0")
                if extra_paid <= 0:
                    error = "Weka kiasi kilicholipwa kilicho kikubwa kuliko sifuri."
                else:
                    current_balance = order.balance_due
                    actual_paid = min(extra_paid, current_balance)
                    order.amount_paid += actual_paid
                    if order.balance_due <= Decimal("0.00"):
                        order.status = "completed"
                    order.save(update_fields=["amount_paid", "status"])

                    if order.customer and actual_paid > Decimal("0.00"):
                        Customer.objects.filter(pk=order.customer.pk, shop=shop).update(
                            balance_due=F("balance_due") - actual_paid
                        )
                    success = f"Malipo ya {actual_paid} kwa order ya '{order.customer_name}' yamerekodiwa."

        except (InvalidOperation, ValueError):
            error = "Weka namba sahihi."

    return render(
        request,
        "shop/customer_orders.html",
        {
            "shop": shop,
            "products": products,
            "customers": customers,
            "orders": orders,
            "error": error,
            "success": success,
        },
    )