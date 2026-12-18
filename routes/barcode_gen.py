import os
import io
from datetime import datetime
from flask import Blueprint, render_template, render_template_string, redirect, url_for, flash, current_app, send_file, request

from models import db, Product, CATEGORY_CHOICES, UNIT_CHOICES

barcode_bp = Blueprint("barcode", __name__)


def _parse_date(value):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def _barcode_dir():
    path = os.path.join(current_app.static_folder, "barcodes")
    os.makedirs(path, exist_ok=True)
    return path


def _next_barcode_value(product):
    """Generate a simple unique barcode string, e.g. NLS0000012."""
    return f"NLS{product.id:08d}"


def _save_barcode_image(product):
    """Render and save the barcode image for a product.

    python-barcode's ImageWriter needs Pillow installed to produce PNGs.
    If Pillow is missing/broken, ImageWriter is set to None internally by
    that library, and calling ImageWriter() raises
    "'NoneType' object is not callable". We detect that case and raise a
    clear, actionable error instead of the confusing raw exception.
    """
    import barcode as barcode_lib
    from barcode.writer import ImageWriter

    if ImageWriter is None:
        raise RuntimeError(
            "Barcode images require the 'Pillow' package, which is not "
            "installed in this app's environment. Please run: "
            "pip install Pillow  (then restart the app) and try again."
        )

    code128 = barcode_lib.get("code128", product.barcode, writer=ImageWriter())
    out_path = os.path.join(_barcode_dir(), f"product_{product.id}")
    code128.save(out_path)


@barcode_bp.route("/barcodes")
def barcode_page():
    products = Product.query.order_by(Product.name.asc()).all()
    return render_template(
        "barcode.html", products=products, categories=CATEGORY_CHOICES, units=UNIT_CHOICES
    )


@barcode_bp.route("/barcodes/custom-generate", methods=["POST"])
def generate_custom_barcode():
    """Let the user type in medicine details directly on the Barcode tab
    and generate a printable barcode label for it, without needing to
    go through the full Add Product form first."""
    name = request.form.get("med_name", "").strip()
    batch_number = request.form.get("med_batch", "").strip()
    expiry_date = _parse_date(request.form.get("med_expiry", ""))
    category = request.form.get("med_category") or "other"
    unit = request.form.get("med_unit") or "piece"
    purchase_price = float(request.form.get("med_purchase_price") or 0)
    selling_price = float(request.form.get("med_selling_price") or 0)

    if not name:
        flash("Please enter the medicine name to generate a barcode.", "danger")
        return redirect(url_for("barcode.barcode_page"))

    product = Product.query.filter(Product.name.ilike(name)).first()
    if not product:
        product = Product(
            name=name,
            category=category,
            unit=unit,
            batch_number=batch_number,
            expiry_date=expiry_date,
            purchase_price=purchase_price,
            selling_price=selling_price,
            stock_qty=0,
        )
        db.session.add(product)
        db.session.commit()
    else:
        # Keep existing medicine's batch/expiry current if provided.
        if batch_number:
            product.batch_number = batch_number
        if expiry_date:
            product.expiry_date = expiry_date
        db.session.commit()

    if not product.barcode:
        product.barcode = _next_barcode_value(product)
        db.session.commit()

    try:
        _save_barcode_image(product)
    except Exception as exc:
        flash(f"Could not generate barcode: {exc}", "danger")
        return redirect(url_for("barcode.barcode_page"))

    flash(f'Barcode generated for "{product.name}". Ready to print.', "success")
    return redirect(url_for("barcode.print_label", product_id=product.id))


@barcode_bp.route("/barcodes/<int:product_id>/generate", methods=["POST"])
def generate_barcode(product_id):
    product = Product.query.get_or_404(product_id)

    if not product.barcode:
        product.barcode = _next_barcode_value(product)
        db.session.commit()

    try:
        _save_barcode_image(product)
        flash(f'Barcode generated for "{product.name}".', "success")
    except Exception as exc:
        flash(f"Could not generate barcode: {exc}", "danger")

    return redirect(url_for("barcode.barcode_page"))


@barcode_bp.route("/barcodes/<int:product_id>/generate-qr", methods=["POST"])
def generate_qr(product_id):
    product = Product.query.get_or_404(product_id)

    if not product.barcode:
        product.barcode = _next_barcode_value(product)
        db.session.commit()

    try:
        import qrcode

        payload = f"{product.name}|{product.barcode}|batch:{product.batch_number or ''}"
        img = qrcode.make(payload)
        out_path = os.path.join(_barcode_dir(), f"product_{product.id}_qr.png")
        img.save(out_path)
        flash(f'QR code generated for "{product.name}".', "success")
    except Exception as exc:
        flash(f"Could not generate QR code: {exc}", "danger")

    return redirect(url_for("barcode.barcode_page"))


_LABEL_TEMPLATE = """
{% extends 'base.html' %}
{% block title %}Print Label - {{ product.name }}{% endblock %}
{% block content %}
<div class="label-card p-3 border rounded d-inline-block">
  <h5 class="mb-1">{{ product.name }}</h5>
  <p class="mb-1 small text-muted">Batch: {{ product.batch_number or 'N/A' }}</p>
  <p class="mb-2 small text-muted">Expiry: {{ product.expiry_date.strftime('%d-%m-%Y') if product.expiry_date else 'N/A' }}</p>
  {% if product.barcode %}
    <img src="{{ url_for('static', filename='barcodes/product_' ~ product.id ~ '.png') }}" alt="barcode" class="img-fluid mb-1" style="max-width:260px;">
    <p class="text-center mb-0">{{ product.barcode }}</p>
  {% else %}
    <p class="text-danger">No barcode generated yet.</p>
  {% endif %}
</div>
<div class="mt-3 no-print">
  <button class="btn btn-primary" onclick="window.print()"><i class="bi bi-printer"></i> Print Label</button>
  <a href="{{ url_for('barcode.barcode_page') }}" class="btn btn-outline-secondary">Back</a>
</div>
<style>
  @media print {
    .no-print, .sidebar, .navbar, .topbar { display: none !important; }
    .label-card { border: 1px dashed #333 !important; }
  }
</style>
<script>
  // Open the print dialog automatically as soon as the label is ready.
  window.addEventListener('load', function () {
    setTimeout(function () { window.print(); }, 300);
  });
</script>
{% endblock %}
"""


@barcode_bp.route("/barcodes/<int:product_id>/label")
def print_label(product_id):
    product = Product.query.get_or_404(product_id)
    return render_template_string(_LABEL_TEMPLATE, product=product)
