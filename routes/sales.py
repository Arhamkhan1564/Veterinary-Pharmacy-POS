import json
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from sqlalchemy import or_

from models import db, Product, Sale, SaleItem, Counter

sales_bp = Blueprint("sales", __name__)


def _next_invoice_number():
    """Strictly incrementing invoice number that never resets, e.g. NLS-0001."""
    from flask import current_app

    counter = Counter.query.filter_by(name="invoice").first()
    if not counter:
        counter = Counter(name="invoice", value=0)
        db.session.add(counter)

    counter.value += 1
    db.session.flush()
    prefix = current_app.config["INVOICE_PREFIX"]
    return f"{prefix}{counter.value:04d}"


@sales_bp.route("/sales")
def sales_page():
    return render_template("sales.html")


@sales_bp.route("/sales/product-search")
def product_search():
    """AJAX endpoint used by the sales page to look up a product by
    barcode (exact match) or by partial name, for live cart entry."""
    term = request.args.get("q", "").strip()
    if not term:
        return jsonify([])

    # Exact barcode match first (what a barcode scanner produces)
    exact = Product.query.filter_by(barcode=term).first()
    if exact:
        return jsonify([_serialize_product(exact)])

    matches = (
        Product.query.filter(
            or_(Product.name.ilike(f"%{term}%"), Product.barcode.ilike(f"%{term}%"))
        )
        .order_by(Product.name.asc())
        .limit(10)
        .all()
    )
    return jsonify([_serialize_product(p) for p in matches])


def _serialize_product(p):
    return {
        "id": p.id,
        "name": p.name,
        "unit": p.unit_label,
        "selling_price": p.selling_price,
        "purchase_price": p.purchase_price,
        "stock_qty": p.stock_qty,
        "barcode": p.barcode,
        "batch_number": p.batch_number,
    }


@sales_bp.route("/sales/checkout", methods=["POST"])
def checkout():
    payload = request.get_json(silent=True) or {}
    cart = payload.get("cart", [])
    customer_name = (payload.get("customer_name") or "").strip()
    customer_phone = (payload.get("customer_phone") or "").strip()
    if len(customer_phone) > 30:
        return jsonify(success=False, message="Phone number must be 30 characters or fewer."), 400
    discount_type = payload.get("discount_type", "flat")
    discount_value = float(payload.get("discount_value") or 0)

    if not cart:
        return jsonify({"success": False, "message": "Cart is empty."}), 400

    subtotal = 0.0
    cogs = 0.0
    validated_items = []

    for row in cart:
        product = Product.query.get(row.get("product_id"))
        qty = int(row.get("qty") or 0)
        if not product or qty <= 0:
            continue
        if qty > product.stock_qty:
            return jsonify(
                {"success": False, "message": f'Not enough stock for "{product.name}" (available: {product.stock_qty}).'}
            ), 400

        unit_price = float(row.get("unit_price") or product.selling_price)
        item_total = round(unit_price * qty, 2)
        subtotal += item_total
        cogs += product.purchase_price * qty

        validated_items.append(
            {
                "product": product,
                "qty": qty,
                "unit_price": unit_price,
                "item_total": item_total,
            }
        )

    if not validated_items:
        return jsonify({"success": False, "message": "No valid items in cart."}), 400

    subtotal = round(subtotal, 2)
    if discount_type == "percentage":
        discount_value = max(0.0, min(discount_value, 100.0))
        discount_amount = round(subtotal * (discount_value / 100.0), 2)
    else:
        discount_amount = round(min(discount_value, subtotal), 2)

    grand_total = round(subtotal - discount_amount, 2)

    invoice_number = _next_invoice_number()

    sale = Sale(
        invoice_number=invoice_number,
        customer_name=customer_name or None,
        customer_phone=customer_phone or None,
        subtotal=subtotal,
        discount_type=discount_type,
        discount_value=discount_value,
        discount_amount=discount_amount,
        grand_total=grand_total,
        cost_of_goods=round(cogs, 2),
    )
    db.session.add(sale)
    db.session.flush()

    for item in validated_items:
        product = item["product"]
        db.session.add(
            SaleItem(
                sale_id=sale.id,
                product_id=product.id,
                product_name=product.name,
                qty=item["qty"],
                unit_price=item["unit_price"],
                unit_cost=product.purchase_price,
                item_total=item["item_total"],
            )
        )
        product.stock_qty -= item["qty"]

    db.session.commit()

    return jsonify(
        {
            "success": True,
            "invoice_number": sale.invoice_number,
            "redirect_url": url_for("sales.view_invoice", sale_id=sale.id, new=1),
        }
    )


@sales_bp.route("/sales/invoice/<int:sale_id>")
def view_invoice(sale_id):
    sale = Sale.query.get_or_404(sale_id)
    # new=1 is set right after checkout so the page can offer "Back to Sales"
    return render_template("invoice.html", sale=sale, is_new=request.args.get("new") == "1")


@sales_bp.route("/sales/invoice/<int:sale_id>/receipt")
def view_receipt(sale_id):
    """Compact receipt formatted for small thermal printers (58/80mm rolls)."""
    sale = Sale.query.get_or_404(sale_id)
    return render_template("receipt.html", sale=sale, is_new=request.args.get("new") == "1")


@sales_bp.route("/bills")
def bills():
    q = request.args.get("q", "").strip()
    date_from = request.args.get("date_from", "")
    date_to = request.args.get("date_to", "")

    query = Sale.query
    if q:
        query = query.filter(
            or_(Sale.invoice_number.ilike(f"%{q}%"), Sale.customer_name.ilike(f"%{q}%"), Sale.customer_phone.ilike(f"%{q}%"))
        )
    if date_from:
        try:
            df = datetime.strptime(date_from, "%Y-%m-%d")
            query = query.filter(Sale.created_at >= df)
        except ValueError:
            pass
    if date_to:
        try:
            dt = datetime.strptime(date_to, "%Y-%m-%d")
            dt = dt.replace(hour=23, minute=59, second=59)
            query = query.filter(Sale.created_at <= dt)
        except ValueError:
            pass

    sales = query.order_by(Sale.created_at.desc()).all()
    return render_template("bills.html", sales=sales, q=q, date_from=date_from, date_to=date_to)


@sales_bp.route('/sales/customer-phones')
def customer_phones():
    """Saved billing contacts, grouped by phone; no phone is required to buy."""
    import csv
    import io
    import re
    from flask import Response
    q = request.args.get('q', '').strip()
    records = Sale.query.filter(Sale.customer_phone.isnot(None), Sale.customer_phone != '').order_by(Sale.created_at.desc(), Sale.id.desc()).all()
    contacts = {}
    for sale in records:
        key = re.sub(r'\D', '', sale.customer_phone) or sale.customer_phone.casefold()
        if key not in contacts:
            contacts[key] = dict(phone=sale.customer_phone, name=sale.customer_name or '', count=0, last_sale=sale.created_at)
        contacts[key]['count'] += 1
        if not contacts[key]['name'] and sale.customer_name:
            contacts[key]['name'] = sale.customer_name
    rows = list(contacts.values())
    if q:
        digits = re.sub(r'\D', '', q)
        rows = [row for row in rows if q.casefold() in (row['phone']+' '+row['name']).casefold() or (digits and digits in re.sub(r'\D', '', row['phone']))]
    if request.args.get('export') == 'csv':
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['Customer', 'Phone', 'Bills', 'Last purchase'])
        def safe_cell(value):
            value = str(value)
            return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value
        for row in rows:
            writer.writerow([safe_cell(row['name']), safe_cell(row['phone']), row['count'], row['last_sale'].strftime('%Y-%m-%d %H:%M')])
        return Response('\ufeff'+output.getvalue(), mimetype='text/csv; charset=utf-8', headers={'Content-Disposition': 'attachment; filename=customer_phones.csv'})
    return render_template('customer_phones.html', contacts=rows, q=q)
