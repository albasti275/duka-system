from decimal import Decimal, InvalidOperation
import json
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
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
    StockPurchase,
    SupplierDebtPayment,
)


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
    wholesale_paid = (
        Sale.objects.filter(sale_type="wholesale").aggregate(total=Sum("amount_paid"))[
            "total"
        ]
        or Decimal("0.00")
    )
    retail_paid = (
        Sale.objects.filter(sale_type="retail").aggregate(total=Sum("amount_paid"))[
            "total"
        ]
        or Decimal("0.00")
    )
    total_debt_payments = (
        DebtPayment.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    )
    total_money_in = wholesale_paid + retail_paid + total_debt_payments

    total_expenses = (
        Expense.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    )
    net_after_expenses = total_money_in - total_expenses

    total_money_out_credit = (
        Customer.objects.aggregate(total=Sum("balance_due"))["total"] or Decimal("0.00")
    )
    total_supplier_debt = (
        StockPurchase.objects.aggregate(total=Sum("amount_due"))["total"]
        or Decimal("0.00")
    )

    total_return_inwards = (
        ReturnInward.objects.aggregate(total=Sum("refund_or_credit_amount"))["total"]
        or Decimal("0.00")
    )

    low_stock_products = Product.objects.filter(stock_qty__lte=F("min_stock")).order_by(
        "name"
    )
    recent_sales = Sale.objects.select_related(
        "product", "customer", "recorded_by"
    ).order_by("-created_at")[:10]

    owner_access = is_owner(request.user)
    wholesale_sales_value = Decimal("0.00")
    retail_sales_value = Decimal("0.00")
    total_sales_value = Decimal("0.00")
    total_profit = Decimal("0.00")
    product_trends = []

    if owner_access:
        wholesale_sales_value = (
            Sale.objects.filter(sale_type="wholesale").aggregate(
                total=Sum("total_amount")
            )["total"]
            or Decimal("0.00")
        )
        retail_sales_value = (
            Sale.objects.filter(sale_type="retail").aggregate(
                total=Sum("total_amount")
            )["total"]
            or Decimal("0.00")
        )
        total_sales_value = wholesale_sales_value + retail_sales_value

        sales_items = Sale.objects.select_related("product").all()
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
            Sale.objects.values("product__id", "product__name")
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
    products = (
        Product.objects.annotate(
            total_purchased_qty=Sum("purchases__quantity"),
            total_purchase_cost=Sum(F("purchases__quantity") * F("purchases__buying_price")),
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
                    elif payment_method == "credit" and not supplier_name:
                        error = "Weka jina la supplier kwa manunuzi ya mkopo."
                    else:
                        product = Product.objects.create(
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
                    product = get_object_or_404(Product, id=request.POST.get("product_id"))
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
                            product=product,
                            supplier_name=supplier_name or "Supplier Mkuu",
                            quantity=add_qty,
                            buying_price=buying_price,
                            payment_method=payment_method,
                            amount_paid=paid_val,
                            recorded_by=request.user,
                        )
                        Product.objects.filter(pk=product.pk).update(
                            stock_qty=F("stock_qty") + add_qty,
                            buying_price=buying_price,
                        )
                        success = f"Stock ya '{product.name}' imeongezwa kwa {add_qty}."
            except (InvalidOperation, ValueError):
                error = "Weka namba sahihi."

    product_rows = []
    for p in products:
        purchased_qty = p.total_purchased_qty if p.total_purchased_qty is not None else p.stock_qty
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
    products = Product.objects.order_by("name")
    customers = Customer.objects.order_by("name")
    error = None

    if request.method == "POST":
        try:
            product = get_object_or_404(Product, id=request.POST.get("product_id"))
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
                        name__iexact=customer_name
                    ).first()
                    if not customer:
                        customer = Customer.objects.create(
                            name=customer_name, phone=customer_phone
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
                        product=product,
                        customer=customer,
                        sale_type=sale_type,
                        quantity=quantity,
                        total_amount=total_amount,
                        amount_paid=amount_paid,
                        payment_method=payment_method,
                        recorded_by=request.user,
                    )

                    Product.objects.filter(pk=product.pk).update(
                        stock_qty=F("stock_qty") - quantity
                    )

                    if unpaid > 0 and customer:
                        Customer.objects.filter(pk=customer.pk).update(
                            balance_due=F("balance_due") + unpaid
                        )

                    return redirect("dashboard")
        except (InvalidOperation, ValueError):
            error = "Tafadhali weka namba sahihi."

    return render(
        request,
        "shop/record_sale.html",
        {"products": products, "customers": customers, "error": error},
    )


@login_required
@transaction.atomic
def customer_debts_view(request):
    customers = Customer.objects.prefetch_related("payments").order_by("name")
    supplier_purchases = (
        StockPurchase.objects.select_related("product", "recorded_by")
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
                else:
                    Customer.objects.create(name=name, phone=phone)
                    success = f"Mteja '{name}' ameongezwa."

            elif action == "record_payment":
                customer = get_object_or_404(
                    Customer, id=request.POST.get("customer_id")
                )
                amount = Decimal(request.POST.get("amount", "0"))
                payment_method = request.POST.get("payment_method", "cash")
                paid_date = request.POST.get("paid_date") or timezone.localdate()

                if amount <= 0:
                    error = "Kiasi cha malipo lazima kiwe kikubwa kuliko sifuri."
                else:
                    DebtPayment.objects.create(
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
                    StockPurchase, id=request.POST.get("purchase_id")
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
    products = Product.objects.order_by("name")
    returns = ReturnInward.objects.select_related(
        "product", "customer", "recorded_by"
    ).order_by("-created_at")[:15]
    error = None

    sales_with_customers = (
        Sale.objects.filter(customer__isnull=False)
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
            product = get_object_or_404(Product, id=request.POST.get("product_id"))
            customer_id = request.POST.get("customer_id", "").strip()
            customer = (
                Customer.objects.filter(id=customer_id).first() if customer_id else None
            )
            quantity = Decimal(request.POST.get("quantity", "0"))
            amount = Decimal(request.POST.get("refund_or_credit_amount", "0"))
            restock = request.POST.get("restock") == "on"
            reason = request.POST.get("reason", "").strip()

            bought_product = (
                Sale.objects.filter(product=product, customer=customer).exists()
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
                    product=product,
                    customer=customer,
                    quantity=quantity,
                    refund_or_credit_amount=amount,
                    restock=restock,
                    reason=reason,
                    recorded_by=request.user,
                )

                if restock:
                    Product.objects.filter(pk=product.pk).update(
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
            "products": products,
            "customers_by_product_json": json.dumps(customers_map),
            "returns": returns,
            "error": error,
        },
    )


@login_required
@transaction.atomic
def expenses_view(request):
    expenses = Expense.objects.select_related("recorded_by").order_by("-created_at")
    total_expenses = (
        Expense.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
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
            "expenses": expenses,
            "total_expenses": total_expenses,
            "error": error,
            "success": success,
        },
    )

@login_required
@transaction.atomic
def customer_orders_view(request):
    products = Product.objects.order_by("name")
    customers = Customer.objects.order_by("name")
    orders = (
        CustomerOrder.objects.select_related("customer", "recorded_by")
        .prefetch_related("items__product")
        .all()
    )
    error = None
    success = None

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create_order":
                customer_id = request.POST.get("customer_id", "").strip()
                customer_name = request.POST.get("customer_name", "").strip()
                customer_phone = request.POST.get("customer_phone", "").strip()
                status = request.POST.get("status", "pending")
                amount_paid = Decimal(request.POST.get("amount_paid", "0") or "0")
                note = request.POST.get("note", "").strip()

                customer = (
                    Customer.objects.filter(id=customer_id).first()
                    if customer_id
                    else None
                )
                if not customer_name and customer:
                    customer_name = customer.name
                if not customer and customer_name:
                    customer = Customer.objects.filter(
                        name__iexact=customer_name
                    ).first()

                product_ids = request.POST.getlist("product_id[]")
                quantities = request.POST.getlist("quantity[]")
                unit_prices = request.POST.getlist("unit_price[]")

                parsed_items = []
                order_total = Decimal("0.00")

                for pid, qty_str, price_str in zip(product_ids, quantities, unit_prices):
                    if not pid and not qty_str.strip() and not price_str.strip():
                        continue
                    prod = get_object_or_404(Product, id=pid)
                    qty = Decimal(qty_str or "0")
                    price = Decimal(price_str or "0")
                    if qty <= 0 or price <= 0:
                        error = "Kila bidhaa iliyoorodheshwa lazima iwe na idadi na bei kubwa kuliko sifuri."
                        break
                    parsed_items.append((prod, qty, price))
                    order_total += qty * price

                if not error and not customer_name:
                    error = "Weka au chagua jina la mteja."
                elif not error and not parsed_items:
                    error = "Orodhesha angalau bidhaa moja kwenye order ya mteja."
                elif not error and amount_paid < 0:
                    error = "Kiasi kilicholipwa hakiwezi kuwa hasi."

                if not error:
                    if status in ("paid", "completed") and amount_paid < order_total:
                        amount_paid = order_total

                    order = CustomerOrder.objects.create(
                        customer=customer,
                        customer_name=customer_name,
                        customer_phone=customer_phone
                        or (customer.phone if customer else ""),
                        status=status,
                        amount_paid=amount_paid,
                        note=note,
                        recorded_by=request.user,
                    )

                    for prod, qty, price in parsed_items:
                        CustomerOrderItem.objects.create(
                            order=order,
                            product=prod,
                            quantity=qty,
                            unit_price=price,
                        )

                    if status in ("collected", "completed") and not order.stock_deducted:
                        insufficient = [
                            f"{prod.name} (Inahitajika {qty}, Stock {prod.stock_qty})"
                            for prod, qty, _ in parsed_items
                            if qty > prod.stock_qty
                        ]
                        if insufficient:
                            error = "Order imehifadhiwa kama 'Bado' kwa sababu stock haitoshi kwa: " + ", ".join(
                                insufficient
                            )
                            order.status = "pending"
                            order.save(update_fields=["status"])
                        else:
                            for prod, qty, price in parsed_items:
                                Sale.objects.create(
                                    product=prod,
                                    customer=customer,
                                    sale_type="retail",
                                    quantity=qty,
                                    total_amount=qty * price,
                                    amount_paid=qty * price
                                    if status == "completed"
                                    else Decimal("0.00"),
                                    payment_method="cash",
                                    recorded_by=request.user,
                                )
                                Product.objects.filter(pk=prod.pk).update(
                                    stock_qty=F("stock_qty") - qty
                                )
                            order.stock_deducted = True
                            order.save(update_fields=["stock_deducted"])

                    if not error:
                        success = f"Order ya mteja '{customer_name}' imewekwa (Hali: {order.get_status_display()})."

            elif action == "update_order":
                order = get_object_or_404(
                    CustomerOrder.objects.prefetch_related("items__product"),
                    id=request.POST.get("order_id"),
                )
                new_status = request.POST.get("status", order.status)
                paid_raw = request.POST.get("amount_paid", "").strip()
                if paid_raw:
                    new_paid = Decimal(paid_raw)
                    if new_paid < 0:
                        error = "Kiasi kilicholipwa hakiwezi kuwa hasi."
                    else:
                        order.amount_paid = new_paid

                if not error:
                    if new_status in ("collected", "completed") and not order.stock_deducted:
                        insufficient = [
                            f"{item.product.name} (Inahitajika {item.quantity}, Stock {item.product.stock_qty})"
                            for item in order.items.all()
                            if item.quantity > item.product.stock_qty
                        ]
                        if insufficient:
                            error = "Stock haitoshi kuweka 'Imeshachukuliwa' kwa: " + ", ".join(
                                insufficient
                            )
                        else:
                            for item in order.items.all():
                                Sale.objects.create(
                                    product=item.product,
                                    customer=order.customer,
                                    sale_type="retail",
                                    quantity=item.quantity,
                                    total_amount=item.subtotal,
                                    amount_paid=item.subtotal
                                    if new_status == "completed"
                                    else Decimal("0.00"),
                                    payment_method="cash",
                                    recorded_by=request.user,
                                )
                                Product.objects.filter(pk=item.product_id).update(
                                    stock_qty=F("stock_qty") - item.quantity
                                )
                            order.stock_deducted = True
                            order.status = new_status
                            order.save(update_fields=["status", "amount_paid", "stock_deducted"])
                            success = f"Order #{order.id} imesasishwa kuwa '{order.get_status_display()}' na stock imepunguzwa."
                    else:
                        if new_status == "paid" and order.amount_paid < order.total_amount:
                            order.amount_paid = order.total_amount
                        order.status = new_status
                        order.save(update_fields=["status", "amount_paid"])
                        success = f"Hali ya Order #{order.id} imebadilishwa kuwa '{order.get_status_display()}'."

        except (InvalidOperation, ValueError):
            error = "Weka namba sahihi."

    return render(
        request,
        "shop/customer_orders.html",
        {
            "products": products,
            "customers": customers,
            "orders": orders,
            "error": error,
            "success": success,
        },
    )