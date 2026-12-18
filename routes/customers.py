from datetime import datetime, timedelta
from itertools import zip_longest

from flask import Blueprint, render_template, request, redirect, url_for, flash, abort

from models import (
    db,
    Customer,
    TreatmentRecord,
    TreatmentMedicineItem,
    CustomerPayment,
    Product,
    picker_product_list,
)
from routes.helpers import line_total_with_discount, to_amount

customers_bp = Blueprint("customers", __name__)

# Customers are kept deliberately simple. A bill entry is either:
#   - medicines bought from the shop (taken out of stock), or
#   - a PREVIOUS PENDING AMOUNT typed in directly (no medicines involved).
# The total is added to the customer's bill, and they pay whenever they like.


def recalc_running_balances(customer):
    """Rebuild every payment's 'remaining balance after this payment' figure by
    replaying the customer's bills and payments in time order. Needed after a
    payment is edited or deleted, because later payments' stored balances change."""
    events = [(t.created_at, 0, t.id, t.total_cost or 0) for t in customer.treatments]
    events += [(p.created_at, 1, p.id, p) for p in customer.payments]
    events.sort(key=lambda e: (e[0], e[1], e[2]))
    balance = 0.0
    for _, kind, _, val in events:
        if kind == 0:
            balance += val
        else:
            balance -= val.amount
            val.running_balance = round(balance, 2)


@customers_bp.route("/customers")
def customer_list():
    customers = Customer.query.order_by(Customer.name.asc()).all()
    return render_template("customers.html", customers=customers)


@customers_bp.route("/customers/add", methods=["POST"])
def add_customer():
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Customer name is required.", "danger")
        return redirect(url_for("customers.customer_list"))

    customer = Customer(name=name, phone=phone)
    db.session.add(customer)
    db.session.commit()
    flash(f'Customer "{customer.name}" added.', "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>")
def customer_profile(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    return render_template(
        "customer_profile.html",
        customer=customer,
        picker_products=picker_product_list(),
    )


@customers_bp.route("/customers/<int:customer_id>/edit", methods=["POST"])
def edit_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    name = request.form.get("name", "").strip()
    phone = request.form.get("phone", "").strip()

    if not name:
        flash("Customer name is required.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    customer.name = name
    customer.phone = phone
    db.session.commit()
    flash("Customer profile updated.", "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/delete", methods=["POST"])
def delete_customer(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    name = customer.name
    db.session.delete(customer)
    db.session.commit()
    flash(f'Customer "{name}" deleted.', "info")
    return redirect(url_for("customers.customer_list"))


@customers_bp.route("/customers/<int:customer_id>/purchases/add", methods=["POST"])
def add_purchase(customer_id):
    """Add medicines to the customer's bill. Medicines are taken out of stock."""
    customer = Customer.query.get_or_404(customer_id)

    product_ids = request.form.getlist("product_id[]")
    qtys = request.form.getlist("qty[]")
    discounts = request.form.getlist("discount[]")

    items = []
    total_cost = 0.0
    used_qty = {}  # product_id -> qty already requested on this form (stock check)
    for pid, qty_raw, discount_raw in zip_longest(product_ids, qtys, discounts, fillvalue=""):
        if not pid:
            continue
        try:
            qty = int(qty_raw or 0)
        except ValueError:
            qty = 0
        if qty <= 0:
            continue

        product = Product.query.get(pid)
        if not product:
            continue
        if used_qty.get(product.id, 0) + qty > product.stock_qty:
            flash(f'Not enough stock for "{product.name}" (available: {product.stock_qty}).', "danger")
            return redirect(url_for("customers.customer_profile", customer_id=customer.id))
        used_qty[product.id] = used_qty.get(product.id, 0) + qty

        _, discount, item_total = line_total_with_discount(product.selling_price, qty, discount_raw)
        total_cost += item_total
        items.append(
            {
                "product": product,
                "qty": qty,
                "unit_price": product.selling_price,
                "discount": discount,
                "item_total": item_total,
            }
        )

    if not items:
        flash("Select at least one medicine.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    grand_total = round(total_cost, 2)
    record = TreatmentRecord(
        customer_id=customer.id,
        visit_type="shop_purchase",
        fee=0,
        total_cost=grand_total,
    )
    db.session.add(record)
    db.session.flush()

    for item in items:
        product = item["product"]
        db.session.add(
            TreatmentMedicineItem(
                treatment_id=record.id,
                product_id=product.id,
                product_name=product.name,
                qty=item["qty"],
                unit_price=item["unit_price"],
                discount=item["discount"],
                item_total=item["item_total"],
            )
        )
        product.stock_qty -= item["qty"]

    db.session.commit()
    flash(f"Added to {customer.name}'s bill: {len(items)} medicine(s) = Rs. {grand_total:,.2f}.", "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/medicine-items/<int:item_id>/edit", methods=["POST"])
def edit_medicine_item(customer_id, item_id):
    """Fix a medicine line that was billed to a customer by mistake (wrong
    medicine picked, wrong quantity, etc). Stock is corrected automatically:
    the old medicine/quantity is put back in stock and the new one is taken
    back out, and the customer's bill total is adjusted by the difference."""
    customer = Customer.query.get_or_404(customer_id)
    item = TreatmentMedicineItem.query.get_or_404(item_id)
    treatment = item.treatment
    if treatment.customer_id != customer.id:
        abort(404)

    new_product = Product.query.get(request.form.get("product_id"))
    try:
        qty = int(request.form.get("qty") or 0)
    except ValueError:
        qty = 0
    discount_raw = request.form.get("discount", "0")

    if not new_product or qty <= 0:
        flash("Please choose a medicine and a valid quantity.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    old_product = item.product
    old_qty = item.qty

    # Put the old medicine's quantity back in stock first, so the stock
    # check below is against the true available stock either way.
    if old_product:
        old_product.stock_qty += old_qty

    # Stock now includes the old quantity back, so this is the true amount
    # available for whatever medicine/quantity is being corrected to.
    available = new_product.stock_qty
    if qty > available:
        # Not enough stock for the corrected medicine - undo the restock and bail out.
        if old_product:
            old_product.stock_qty -= old_qty
        flash(f'Not enough stock for "{new_product.name}" (available: {available}).', "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    new_product.stock_qty -= qty

    _, discount, item_total = line_total_with_discount(new_product.selling_price, qty, discount_raw)

    treatment.total_cost = round((treatment.total_cost or 0) - item.item_total + item_total, 2)

    item.product_id = new_product.id
    item.product_name = new_product.name
    item.qty = qty
    item.unit_price = new_product.selling_price
    item.discount = discount
    item.item_total = item_total

    db.session.commit()
    flash("Medicine entry corrected.", "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/medicine-items/<int:item_id>/delete", methods=["POST"])
def delete_medicine_item(customer_id, item_id):
    """Remove a medicine line that was added to a customer's bill by mistake."""
    customer = Customer.query.get_or_404(customer_id)
    item = TreatmentMedicineItem.query.get_or_404(item_id)
    treatment = item.treatment
    if treatment.customer_id != customer.id:
        abort(404)

    if item.product:
        item.product.stock_qty += item.qty

    treatment.total_cost = round((treatment.total_cost or 0) - item.item_total, 2)
    db.session.delete(item)

    # If the whole bill entry is now empty (no medicines, no fee, and it
    # wasn't a typed-in previous balance), drop the empty entry too.
    remaining_items = [m for m in treatment.medicines if m.id != item.id]
    if not remaining_items and not treatment.fee and treatment.visit_type != "previous_balance":
        db.session.delete(treatment)

    db.session.commit()
    flash("Medicine entry removed from the bill.", "info")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/pending/add", methods=["POST"])
def add_pending(customer_id):
    """Add an amount straight to the customer's payable balance - no medicines,
    no stock change. Used for previous pending / sold amounts."""
    customer = Customer.query.get_or_404(customer_id)
    amount = to_amount(request.form.get("amount"))
    note = request.form.get("note", "").strip()[:300]

    if amount <= 0:
        flash("Please enter a valid amount.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    db.session.add(
        TreatmentRecord(
            customer_id=customer.id,
            visit_type="previous_balance",
            fee=0,
            total_cost=round(amount, 2),
            notes=note or None,
        )
    )
    db.session.commit()
    flash(f"Rs. {amount:,.2f} added to {customer.name}'s pending amount.", "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/payments/add", methods=["POST"])
def add_payment(customer_id):
    customer = Customer.query.get_or_404(customer_id)
    amount = to_amount(request.form.get("amount"))

    if amount <= 0:
        flash("Please enter a valid payment amount.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    running_balance = round(customer.balance - amount, 2)
    payment = CustomerPayment(customer_id=customer.id, amount=amount, running_balance=running_balance)
    db.session.add(payment)
    db.session.commit()
    flash(f"Rs. {amount:,.2f} received from {customer.name}.", "success")
    # Goes to the printable receipt page - it has its own Print button and a
    # Back link if you don't want to print.
    return redirect(url_for("customers.payment_receipt", customer_id=customer.id, payment_id=payment.id))


@customers_bp.route("/customers/<int:customer_id>/payments/<int:payment_id>/receipt")
def payment_receipt(customer_id, payment_id):
    """Receiving receipt (thermal printer) for one customer payment."""
    customer = Customer.query.get_or_404(customer_id)
    payment = CustomerPayment.query.filter_by(id=payment_id, customer_id=customer.id).first_or_404()
    return render_template("payment_receipt.html", customer=customer, payment=payment)


@customers_bp.route("/customers/<int:customer_id>/payments/<int:payment_id>/edit", methods=["POST"])
def edit_payment(customer_id, payment_id):
    """Fix a payment that was entered with the wrong amount."""
    customer = Customer.query.get_or_404(customer_id)
    payment = CustomerPayment.query.filter_by(id=payment_id, customer_id=customer.id).first_or_404()
    amount = to_amount(request.form.get("amount"))

    if amount <= 0:
        flash("Please enter a valid payment amount.", "danger")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    payment.amount = round(amount, 2)
    db.session.flush()
    recalc_running_balances(customer)
    db.session.commit()
    flash(f"Payment corrected to Rs. {amount:,.2f}.", "success")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/payments/<int:payment_id>/delete", methods=["POST"])
def delete_payment(customer_id, payment_id):
    """Remove a payment that was added by mistake. The balance goes back up."""
    customer = Customer.query.get_or_404(customer_id)
    payment = CustomerPayment.query.filter_by(id=payment_id, customer_id=customer.id).first_or_404()
    amount = payment.amount
    db.session.delete(payment)
    db.session.flush()
    db.session.refresh(customer)
    recalc_running_balances(customer)
    db.session.commit()
    flash(f"Payment of Rs. {amount:,.2f} deleted.", "info")
    return redirect(url_for("customers.customer_profile", customer_id=customer.id))


@customers_bp.route("/customers/<int:customer_id>/receipt/<day>")
def daily_receipt(customer_id, day):
    """One receipt for everything the customer took on a single date.

    Items show only the price AFTER discount (no original price / discount
    line). Also shows previous balance, today's bill, paid today, remaining."""
    customer = Customer.query.get_or_404(customer_id)
    try:
        start = datetime.strptime(day, "%Y-%m-%d")
    except ValueError:
        abort(404)
    end = start + timedelta(days=1)

    todays = [t for t in customer.treatments if start <= t.created_at < end]
    todays.sort(key=lambda t: t.created_at)

    lines = []      # medicines bought that day
    pending = []    # typed-in previous pending amounts added that day
    fees = []
    for t in todays:
        for m in t.medicines:
            net_unit = round(m.item_total / m.qty, 2) if m.qty else 0
            lines.append({"name": m.product_name, "qty": m.qty, "unit": net_unit, "total": m.item_total})
        if t.fee:
            fees.append({"label": t.disease or "Treatment fee", "total": t.fee})
        if t.visit_type == "previous_balance":
            pending.append({"label": t.notes or "Previous pending", "total": t.total_cost})

    day_bill = round(sum(t.total_cost or 0 for t in todays), 2)
    paid_today_list = sorted(
        [p for p in customer.payments if start <= p.created_at < end], key=lambda p: p.created_at
    )
    paid_today = round(sum(p.amount for p in paid_today_list), 2)

    before_owed = sum(t.total_cost or 0 for t in customer.treatments if t.created_at < start)
    before_paid = sum(p.amount for p in customer.payments if p.created_at < start)
    previous_balance = round(before_owed - before_paid, 2)

    remaining = round(previous_balance + day_bill - paid_today, 2)

    if not todays and not paid_today_list:
        flash("Nothing was billed or paid on that date.", "info")
        return redirect(url_for("customers.customer_profile", customer_id=customer.id))

    return render_template(
        "daily_receipt.html",
        customer=customer,
        day=start,
        now=datetime.now(),
        lines=lines,
        fees=fees,
        pending=pending,
        day_bill=day_bill,
        previous_balance=previous_balance,
        payments_today=paid_today_list,
        paid_today=paid_today,
        remaining=remaining,
    )
