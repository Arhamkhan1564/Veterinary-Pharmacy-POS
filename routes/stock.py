from flask import Blueprint, render_template

from models import Product, CATEGORY_CHOICES

stock_bp = Blueprint("stock", __name__)


@stock_bp.route("/stock")
def stock_page():
    all_products = Product.query.order_by(Product.stock_qty.asc(), Product.name.asc()).all()

    by_category = {key: [] for key, _ in CATEGORY_CHOICES}
    for p in all_products:
        by_category.setdefault(p.category, []).append(p)

    low_stock_alerts = sorted(
        [p for p in all_products if p.stock_qty <= 3],
        key=lambda p: p.stock_qty,
    )

    return render_template(
        "stock.html",
        all_products=all_products,
        by_category=by_category,
        categories=CATEGORY_CHOICES,
        low_stock_alerts=low_stock_alerts,
    )
