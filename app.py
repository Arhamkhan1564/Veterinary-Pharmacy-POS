import os
from datetime import date, timedelta
from flask import Flask, url_for, request, session, redirect, flash, jsonify
from flask_mail import Mail

from config import Config
from models import db

mail = Mail()


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Ensure instance folder exists for the SQLite file
    os.makedirs(os.path.join(app.instance_path), exist_ok=True)
    os.makedirs(os.path.join(app.static_folder, "barcodes"), exist_ok=True)

    db.init_app(app)
    mail.init_app(app)

    # --- Register blueprints ---
    # NOTE: login/signup has been removed - the app now opens straight to
    # the dashboard, so the auth blueprint is intentionally not registered.
    from routes.dashboard import dashboard_bp
    from routes.products import products_bp
    from routes.sales import sales_bp
    from routes.purchase import purchase_bp
    from routes.stock import stock_bp
    from routes.expenses import expenses_bp
    from routes.barcode_gen import barcode_bp
    from routes.field_workers import field_workers_bp
    from routes.customers import customers_bp
    from routes.performance import performance_bp
    from routes.companies import companies_bp
    from routes.bag import bag_bp
    from routes.passwords import passwords_bp
    from routes.license import license_bp, enforce_license

    app.register_blueprint(dashboard_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(sales_bp)
    from routes.returns import returns_bp
    app.register_blueprint(returns_bp)
    app.register_blueprint(purchase_bp)
    app.register_blueprint(stock_bp)
    app.register_blueprint(expenses_bp)
    app.register_blueprint(barcode_bp)
    app.register_blueprint(field_workers_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(performance_bp)
    app.register_blueprint(companies_bp)
    app.register_blueprint(bag_bp)
    app.register_blueprint(passwords_bp)
    app.register_blueprint(license_bp)

    # Activation / maintenance lock: until the software is activated (and again
    # when each 1-year trial period ends) every page except the
    # activation screen itself redirects to the lock screen.
    app.before_request(enforce_license)

    @app.before_request
    def enforce_admin_mode():
        endpoint = request.endpoint or ""
        protected = endpoint.startswith(("products.", "stock.", "barcode.", "performance.")) or endpoint in {
            "passwords.password_manager", "dashboard.summaries_list", "dashboard.download_summary"
        }
        if protected and session.get("app_mode") != "admin":
            if request.is_json:
                return jsonify(success=False, message="Admin mode required."), 403
            flash("Switch to Admin mode to open this section.", "warning")
            return redirect(url_for("dashboard.index"))

    @app.after_request
    def prevent_stale_mode_pages(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store, private, max-age=0"
        return response

    # Jinja helper filters
    @app.template_filter("money")
    def money_format(value):
        try:
            return "Rs.\u00a0{:,.2f}".format(float(value))   # non-breaking space: a price never splits across two lines
        except (TypeError, ValueError):
            return value

    @app.context_processor
    def inject_globals():
        logo_rel_path = app.config.get("SHOP_LOGO", "")
        logo_abs_path = os.path.join(app.static_folder, logo_rel_path) if logo_rel_path else ""
        return {
            "shop_name": app.config["SHOP_NAME"],
            "current_year": date.today().year,
            "shop_logo_url": url_for("static", filename=logo_rel_path) if logo_rel_path else "",
            "shop_logo_exists": bool(logo_rel_path) and os.path.isfile(logo_abs_path),
            "developer_name": app.config.get("DEVELOPER_NAME", ""),
            "developer_phone": app.config.get("DEVELOPER_PHONE", ""),
        }

    with app.app_context():
        db.create_all()
        from schema_updates import ensure_returns_and_phone_schema
        ensure_returns_and_phone_schema()
        # Seed default passwords for all protected sections
        from routes.passwords import seed_default_passwords
        seed_default_passwords()
        # Older databases need the renewal columns before the licence row is read
        _ensure_license_columns()
        # Records the first run (software stays locked until activated)
        from routes.license import ensure_license_row
        ensure_license_row()
        _ensure_treatment_fee_column()
        _ensure_line_discount_columns()
        _ensure_worker_return_columns()
        _ensure_default_expense_categories()
        _backfill_worker_transaction_items()
        _ensure_purchase_company_column()
        _ensure_purchase_discount_column()
        _ensure_company_payment_source_column()

    return app


def _ensure_default_expense_categories():
    from models import ExpenseCategory

    defaults = [
        "Tea / Meals",
        "Internet Bill",
        "Monthly Rent",
        "Electricity Bill",
        "Staff Salary",
        "Miscellaneous",
    ]
    existing = {c.name for c in ExpenseCategory.query.all()}
    changed = False
    for name in defaults:
        if name not in existing:
            db.session.add(ExpenseCategory(name=name))
            changed = True
    if changed:
        db.session.commit()


def _ensure_treatment_fee_column():
    """Databases created before the treatment fee existed lack the `fee` column.
    db.create_all() doesn't alter existing tables, so add it here (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "treatment_records" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("treatment_records")}
    if "fee" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE treatment_records ADD COLUMN fee FLOAT NOT NULL DEFAULT 0"))


def _ensure_line_discount_columns():
    """Per-medicine flat discount was added later. Add the `discount` column to
    databases created before it existed (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    for table in ("treatment_medicine_items", "field_worker_transaction_items"):
        if table not in tables:
            continue
        columns = {c["name"] for c in inspector.get_columns(table)}
        if "discount" not in columns:
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN discount FLOAT NOT NULL DEFAULT 0"))


def _ensure_worker_return_columns():
    """Day-end restock added `returned_qty` and `restocked_at` to worker medicine
    lines. Add them to databases created before (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "field_worker_transaction_items" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("field_worker_transaction_items")}
    with db.engine.begin() as conn:
        if "returned_qty" not in columns:
            conn.execute(text(
                "ALTER TABLE field_worker_transaction_items ADD COLUMN returned_qty INTEGER NOT NULL DEFAULT 0"
            ))
        if "restocked_at" not in columns:
            conn.execute(text(
                "ALTER TABLE field_worker_transaction_items ADD COLUMN restocked_at DATETIME"
            ))
            # Medicine given out BEFORE this feature existed has no return info.
            # Treat it as already checked so it doesn't show up as "still out" forever.
            conn.execute(text(
                "UPDATE field_worker_transaction_items SET restocked_at = CURRENT_TIMESTAMP"
            ))


def _backfill_worker_transaction_items():
    """Older databases stored one medicine directly on each field-worker
    transaction. Convert those into a line item so history displays correctly."""
    from models import FieldWorkerTransaction, FieldWorkerTransactionItem

    changed = False
    for t in FieldWorkerTransaction.query.all():
        if t.items or not t.product_name or not t.qty:
            continue
        db.session.add(
            FieldWorkerTransactionItem(
                transaction_id=t.id,
                product_id=t.product_id,
                product_name=t.product_name,
                qty=t.qty,
                unit_price=t.unit_price,
                item_total=t.total_amount,
            )
        )
        changed = True
    if changed:
        db.session.commit()


def _ensure_purchase_company_column():
    """Databases created before Companies existed lack purchases.company_id.
    db.create_all() doesn't alter existing tables, so add it here (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "purchases" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("purchases")}
    if "company_id" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE purchases ADD COLUMN company_id INTEGER"))


def _ensure_purchase_discount_column():
    """Flat whole-bill discount on a stock purchase was added later. Add the
    `discount` column to databases created before it existed (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "purchases" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("purchases")}
    if "discount" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE purchases ADD COLUMN discount FLOAT NOT NULL DEFAULT 0"))


def _ensure_license_columns():
    """Maintenance renewals added `renewals` and `renewed_at` to license_state.
    Add them to older databases (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "license_state" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("license_state")}
    with db.engine.begin() as conn:
        if "renewals" not in columns:
            conn.execute(text("ALTER TABLE license_state ADD COLUMN renewals INTEGER NOT NULL DEFAULT 0"))
        if "renewed_at" not in columns:
            conn.execute(text("ALTER TABLE license_state ADD COLUMN renewed_at DATETIME"))


def _ensure_company_payment_source_column():
    """Company payments can now be paid from the Bag or from the cash counter.
    Add the `source` column to older databases; every existing payment stays
    'bag' so nothing changes for old data (safe to re-run)."""
    from sqlalchemy import inspect, text

    inspector = inspect(db.engine)
    if "company_payments" not in inspector.get_table_names():
        return
    columns = {c["name"] for c in inspector.get_columns("company_payments")}
    if "source" not in columns:
        with db.engine.begin() as conn:
            conn.execute(text("ALTER TABLE company_payments ADD COLUMN source VARCHAR(10) NOT NULL DEFAULT 'bag'"))


if __name__ == "__main__":
    app = create_app()
    app.run(host="127.0.0.1", debug=False)
