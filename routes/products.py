from datetime import datetime
from types import SimpleNamespace
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify, current_app
from sqlalchemy import or_

from local_settings import required
from models import db, Product, CATEGORY_CHOICES, UNIT_CHOICES

products_bp = Blueprint("products", __name__)

STOCK_DECREASE_PASSWORD = required("STOCK_DECREASE_PASSWORD")


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


@products_bp.post("/products/purchase-price")
def purchase_price():
    """Reveal one purchase price after the admin and section checks."""
    from routes.passwords import check_password
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not check_password("purchase_price", payload.get("password")):
        return jsonify(error="Incorrect password."), 403
    if type(payload.get("id")) is not int:
        return jsonify(error="Invalid product."), 400
    product = db.get_or_404(Product, payload["id"])
    return jsonify(price=current_app.jinja_env.filters["money"](product.purchase_price))


@products_bp.route("/products")
def list_products():
    q = request.args.get("q", "").strip()
    category = request.args.get("category", "")
    sort = request.args.get("sort", "name")

    query = Product.query
    if q:
        query = query.filter(
            or_(Product.name.ilike(f"%{q}%"), Product.barcode.ilike(f"%{q}%"))
        )
    if category:
        query = query.filter(Product.category == category)

    if sort == "category":
        query = query.order_by(Product.category.asc(), Product.name.asc())
    elif sort == "stock":
        query = query.order_by(Product.stock_qty.asc())
    else:
        query = query.order_by(Product.name.asc())

    products = query.all()
    return render_template(
        "products.html",
        products=products,
        q=q,
        category=category,
        sort=sort,
        categories=CATEGORY_CHOICES,
    )


@products_bp.route("/products/add", methods=["GET", "POST"])
def add_product():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "")
        unit = request.form.get("unit", "")
        batch_number = request.form.get("batch_number", "").strip()
        expiry_date = _parse_date(request.form.get("expiry_date", ""))
        purchase_price = float(request.form.get("purchase_price") or 0)
        selling_price = float(request.form.get("selling_price") or 0)
        stock_qty = int(request.form.get("stock_qty") or 0)
        barcode = request.form.get("barcode", "").strip() or None

        if not name or not category or not unit:
            flash("Name, category and unit are required.", "danger")
            return render_template(
                "add_product.html", categories=CATEGORY_CHOICES, units=UNIT_CHOICES, form=request.form
            )

        if barcode:
            existing = Product.query.filter_by(barcode=barcode).first()
            if existing:
                flash("That barcode is already assigned to another product.", "danger")
                return render_template(
                    "add_product.html", categories=CATEGORY_CHOICES, units=UNIT_CHOICES, form=request.form
                )

        product = Product(
            name=name,
            category=category,
            unit=unit,
            batch_number=batch_number,
            expiry_date=expiry_date,
            purchase_price=purchase_price,
            selling_price=selling_price,
            stock_qty=stock_qty,
            barcode=barcode,
        )
        db.session.add(product)
        db.session.commit()
        flash(f'Product "{product.name}" added successfully.', "success")
        return redirect(url_for("products.list_products"))

    return render_template("add_product.html", categories=CATEGORY_CHOICES, units=UNIT_CHOICES, form={})


@products_bp.route("/products/<int:product_id>/edit", methods=["GET", "POST"])
def edit_product(product_id):
    product = Product.query.get_or_404(product_id)

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "")
        unit = request.form.get("unit", "")
        batch_number = request.form.get("batch_number", "").strip()
        expiry_date = _parse_date(request.form.get("expiry_date", ""))
        purchase_price = float(request.form.get("purchase_price") or 0)
        selling_price = float(request.form.get("selling_price") or 0)
        stock_qty = int(request.form.get("stock_qty") or 0)
        barcode = request.form.get("barcode", "").strip() or None

        if not name or not category or not unit:
            flash("Name, category and unit are required.", "danger")
            return render_template(
                "edit_product.html", product=product, categories=CATEGORY_CHOICES, units=UNIT_CHOICES
            )

        if barcode:
            existing = Product.query.filter(Product.barcode == barcode, Product.id != product.id).first()
            if existing:
                flash("That barcode is already assigned to another product.", "danger")
                return render_template(
                    "edit_product.html", product=product, categories=CATEGORY_CHOICES, units=UNIT_CHOICES
                )

        if stock_qty < product.stock_qty:
            entered_password = request.form.get("stock_password", "")
            if entered_password != STOCK_DECREASE_PASSWORD:
                flash("Password required to decrease the stock quantity.", "danger")
                preview = SimpleNamespace(
                    id=product.id,
                    name=name,
                    category=category,
                    unit=unit,
                    batch_number=batch_number,
                    expiry_date=expiry_date,
                    purchase_price=purchase_price,
                    selling_price=selling_price,
                    stock_qty=stock_qty,
                    barcode=barcode,
                )
                return render_template(
                    "edit_product.html", product=preview, categories=CATEGORY_CHOICES, units=UNIT_CHOICES
                )

        product.name = name
        product.category = category
        product.unit = unit
        product.batch_number = batch_number
        product.expiry_date = expiry_date
        product.purchase_price = purchase_price
        product.selling_price = selling_price
        product.stock_qty = stock_qty
        product.barcode = barcode

        db.session.commit()
        flash(f'Product "{product.name}" updated successfully.', "success")
        return redirect(url_for("products.list_products"))

    return render_template("edit_product.html", product=product, categories=CATEGORY_CHOICES, units=UNIT_CHOICES)


@products_bp.route("/products/<int:product_id>/delete", methods=["POST"])
def delete_product(product_id):
    product = Product.query.get_or_404(product_id)
    name = product.name
    db.session.delete(product)
    db.session.commit()
    flash(f'Product "{name}" deleted.', "info")
    return redirect(url_for("products.list_products"))
