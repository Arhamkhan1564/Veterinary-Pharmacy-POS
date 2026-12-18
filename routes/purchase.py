from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash

from models import db, Product, Purchase, Company, CompanyPayment, CATEGORY_CHOICES, UNIT_CHOICES
from routes.helpers import check_money_password, line_total_with_discount, to_amount, to_source

purchase_bp = Blueprint("purchase", __name__)


def _parse_date(value, default=None):
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return default


def _purchase_totals():
    """Total purchased / paid / remaining across ALL companies."""
    purchased = sum(c.total_owed for c in Company.query.all())
    paid = db.session.query(db.func.coalesce(db.func.sum(CompanyPayment.amount), 0.0)).scalar() or 0.0
    return {"purchased": purchased, "paid": paid, "remaining": round(purchased - paid, 2)}


def _company_breakdown():
    """Per-company purchased/paid/remaining, for the summary card drill-downs."""
    rows = []
    for c in Company.query.order_by(Company.name.asc()).all():
        if c.total_owed == 0 and c.total_paid == 0:
            continue
        rows.append({
            "id": c.id,
            "name": c.name,
            "purchased": c.total_owed,
            "paid": c.total_paid,
            "remaining": c.balance,
        })
    return rows


def _recent_payments(limit=15):
    """Most recent payments made to companies, for the 'Total Paid' drill-down."""
    payments = (
        CompanyPayment.query.order_by(CompanyPayment.created_at.desc()).limit(limit).all()
    )
    return payments


@purchase_bp.route("/purchase", methods=["GET", "POST"])
def purchase_page():
    if request.method == "POST":
        product_id = request.form.get("product_id")
        manual_product_name = request.form.get("manual_product_name", "").strip()
        company_id = request.form.get("company_id") or None
        company = Company.query.get(company_id) if company_id else None
        qty = int(request.form.get("qty") or 0)
        unit_price = float(request.form.get("unit_price") or 0)
        # Flat discount (Rs.) on THIS individual purchase line - not the
        # whole combined day-bill. Left blank or 0 when there's no discount.
        discount_raw = request.form.get("discount", "0")
        # Optional: let the user set/adjust the selling price at purchase time.
        # Left blank -> keep the product's current selling price (unless it
        # would cause a loss - see the auto-adjust check below).
        selling_price_raw = (request.form.get("selling_price") or "").strip()
        selling_price = float(selling_price_raw) if selling_price_raw else None
        # Checkbox: when unchecked, this purchase only tops up stock and the
        # existing purchase/selling price on the product are left untouched.
        update_prices = request.form.get("update_prices") == "on"
        purchase_date = _parse_date(request.form.get("date"), date.today())

        # Extra details for a brand-new product created via manual entry
        # (Basic Info / Batch-Expiry-Barcode tabs on the purchase form).
        new_category = request.form.get("new_category", "other").strip() or "other"
        new_unit = request.form.get("new_unit", "piece").strip() or "piece"
        new_batch_number = request.form.get("new_batch_number", "").strip()
        new_expiry_date = _parse_date(request.form.get("new_expiry_date"))
        new_barcode = request.form.get("new_barcode", "").strip()

        if not company:
            flash("Please select a company for this purchase (add its profile first if it's new).", "danger")
            return redirect(url_for("purchase.purchase_page"))

        product = None
        if product_id:
            product = Product.query.get(product_id)
        elif manual_product_name:
            # Manual entry: reuse an existing product with this name if
            # found, otherwise create a new one on the fly.
            product = Product.query.filter(Product.name.ilike(manual_product_name)).first()
            if not product:
                if new_barcode and Product.query.filter_by(barcode=new_barcode).first():
                    flash(f'Barcode "{new_barcode}" is already used by another product. Product was not created.', "danger")
                    return redirect(url_for("purchase.purchase_page"))
                product = Product(
                    name=manual_product_name,
                    category=new_category,
                    unit=new_unit,
                    batch_number=new_batch_number or None,
                    expiry_date=new_expiry_date,
                    barcode=new_barcode or None,
                    purchase_price=unit_price,
                    selling_price=unit_price,
                    stock_qty=0,
                )
                db.session.add(product)
                db.session.flush()

        if not product or qty <= 0:
            flash("Please select a product (or type its name) and a valid quantity.", "danger")
        else:
            gross, discount, total_cost = line_total_with_discount(unit_price, qty, discount_raw)
            record = Purchase(
                product_id=product.id,
                supplier_name=company.name,
                company_id=company.id,
                qty=qty,
                unit_price=unit_price,
                discount=discount,
                total_cost=total_cost,
                date=purchase_date,
            )
            product.stock_qty += qty

            price_note = ""
            if update_prices:
                # Keep purchase price current so cost-of-goods stays accurate.
                product.purchase_price = unit_price

                if selling_price is not None:
                    # User explicitly set a new selling price this time.
                    product.selling_price = selling_price
                elif product.selling_price < unit_price:
                    # Selling price wasn't touched but the new purchase price
                    # now exceeds it - auto-raise it so the product is never
                    # sold at a loss.
                    product.selling_price = unit_price
                    price_note = " Selling price was auto-updated because the purchase price now exceeds it."
            # else: "keep prices" was chosen - only stock quantity changes.

            db.session.add(record)
            db.session.commit()
            discount_note = f" A flat discount of Rs. {discount:,.2f} was applied." if discount else ""
            flash(
                f'Stock-in recorded: {qty} x "{product.name}" from {company.name}. Added to their profile.'
                + discount_note
                + price_note,
                "success",
            )
        return redirect(url_for("purchase.purchase_page"))

    date_from = request.args.get("date_from", "")
    date_to = request.args.get("date_to", "")
    selected_company_id = request.args.get("company_id", type=int)

    query = Purchase.query
    if date_from:
        df = _parse_date(date_from)
        if df:
            query = query.filter(Purchase.date >= df)
    if date_to:
        dt = _parse_date(date_to)
        if dt:
            query = query.filter(Purchase.date <= dt)

    purchases = query.order_by(Purchase.date.desc(), Purchase.id.desc()).all()
    total_value = sum(p.total_cost for p in purchases)

    products = Product.query.order_by(Product.name.asc()).all()
    companies = Company.query.order_by(Company.name.asc()).all()

    return render_template(
        "purchase.html",
        purchases=purchases,
        products=products,
        companies=companies,
        selected_company_id=selected_company_id,
        totals=_purchase_totals(),
        company_breakdown=_company_breakdown(),
        recent_payments=_recent_payments(),
        total_value=total_value,
        date_from=date_from,
        date_to=date_to,
        today=date.today().isoformat(),
        categories=CATEGORY_CHOICES,
        units=UNIT_CHOICES,
    )


@purchase_bp.route("/purchase/<int:purchase_id>/edit", methods=["POST"])
def edit_purchase(purchase_id):
    """Correct a purchase-history entry (e.g. wrong unit price or quantity).

    Keeps the rest of the system consistent:
      * total_cost is recalculated from qty x unit price
      * a changed quantity adjusts the product's stock by the difference
      * optionally re-syncs the product's purchase/selling price when they
        were set by the mistaken entry
    """
    record = Purchase.query.get_or_404(purchase_id)
    product = record.product

    if record.company_id and not check_money_password(request):
        # Only purchases linked to a company affect what we owe them, so
        # only those are password protected.
        flash("Wrong password. That purchase was not changed.", "danger")
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    try:
        new_qty = int(request.form.get("qty") or 0)
        new_unit_price = float(request.form.get("unit_price") or 0)
    except ValueError:
        flash("Please enter a valid quantity and unit price.", "danger")
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    if new_qty <= 0 or new_unit_price < 0:
        flash("Quantity must be at least 1 and the unit price cannot be negative.", "danger")
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    old_qty = record.qty
    old_unit_price = record.unit_price

    # Flat discount (Rs.) on this individual purchase line. If the form
    # didn't include the field, keep whatever was there.
    discount_raw = request.form.get("discount")
    if discount_raw is None:
        discount_raw = record.discount

    # Stock adjustment for a changed quantity.
    qty_diff = new_qty - old_qty
    if product and qty_diff and product.stock_qty + qty_diff < 0:
        flash(
            f"Cannot reduce quantity to {new_qty}: {product.stock_qty} in stock now and "
            f"{-qty_diff} would need to be removed (some of it has already been sold).",
            "danger",
        )
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    _, discount, total_cost = line_total_with_discount(new_unit_price, new_qty, discount_raw)

    record.supplier_name = request.form.get("supplier_name", "").strip()
    record.qty = new_qty
    record.unit_price = new_unit_price
    record.discount = discount
    record.total_cost = total_cost
    record.date = _parse_date(request.form.get("date"), record.date)

    notes = []
    if product:
        if qty_diff:
            product.stock_qty += qty_diff
            notes.append(f"Stock adjusted by {qty_diff:+d}.")

        # Re-sync the product's prices only if the user ticked the box.
        if request.form.get("sync_product_prices") == "on" and new_unit_price != old_unit_price:
            product.purchase_price = new_unit_price
            notes.append("Product purchase price updated.")

            sp_raw = (request.form.get("product_selling_price") or "").strip()
            if sp_raw:
                try:
                    product.selling_price = float(sp_raw)
                    notes.append("Product selling price updated.")
                except ValueError:
                    pass

    db.session.commit()
    flash("Purchase updated. " + " ".join(notes), "success")
    return redirect(request.referrer or url_for("purchase.purchase_page"))


@purchase_bp.route("/purchase/<int:purchase_id>/pay", methods=["POST"])
def pay_purchase(purchase_id):
    """Pay for one individual purchase line right away (green Pay button),
    like paying a customer - records the payment against the company and
    goes straight to a printable thermal receipt for it."""
    record = Purchase.query.get_or_404(purchase_id)
    if not record.company_id:
        flash("This purchase isn't linked to a company, so there's nothing to pay.", "danger")
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    amount = to_amount(request.form.get("amount"))
    if amount <= 0:
        flash("Please enter a valid amount.", "danger")
        return redirect(request.referrer or url_for("purchase.purchase_page"))

    company = record.company
    running_balance = round(company.balance - amount, 2)
    source = to_source(request.form.get("source"))
    payment = CompanyPayment(
        company_id=company.id, amount=round(amount, 2), running_balance=running_balance, source=source
    )
    db.session.add(payment)
    db.session.commit()
    where = "the cash counter" if source == "counter" else "the Bag"
    flash(f"Rs. {amount:,.2f} paid to {company.name} for this purchase (from {where}).", "success")
    return redirect(url_for("purchase.purchase_receipt", purchase_id=record.id, payment_id=payment.id))


@purchase_bp.route("/purchase/<int:purchase_id>/receipt/<int:payment_id>")
def purchase_receipt(purchase_id, payment_id):
    """Printable thermal receipt for a payment made against one purchase line."""
    record = Purchase.query.get_or_404(purchase_id)
    payment = CompanyPayment.query.get_or_404(payment_id)
    return render_template("purchase_receipt.html", purchase=record, payment=payment, company=record.company)
