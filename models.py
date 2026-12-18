from datetime import datetime, date
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin

db = SQLAlchemy()

CATEGORY_CHOICES = [
    ("oral_syrup", "Oral Syrup"),
    ("herbal", "Herbal Medicine"),
    ("injection", "Injection"),
    ("vaccine", "Vaccine"),
    ("oil", "Oil"),
    ("spare_parts", "Spare Parts"),
    ("accessories", "Accessories"),
    ("powders", "Powders"),
    ("milking_machines", "Milking Machines"),
    ("other", "Other"),
]

UNIT_CHOICES = [
    ("tablet", "Tablet"),
    ("ml", "ml"),
    ("piece", "Piece"),
    ("bottle", "Bottle"),
    ("vial", "Vial"),
    ("kg", "kg"),
]

DISCOUNT_TYPE_CHOICES = [
    ("percentage", "Percentage (%)"),
    ("flat", "Flat Amount (Rs.)"),
]


class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    phone = db.Column(db.String(30), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, index=True)
    category = db.Column(db.String(30), nullable=False, index=True)
    unit = db.Column(db.String(20), nullable=False)
    batch_number = db.Column(db.String(100))
    expiry_date = db.Column(db.Date)
    purchase_price = db.Column(db.Float, nullable=False, default=0)
    selling_price = db.Column(db.Float, nullable=False, default=0)
    stock_qty = db.Column(db.Integer, nullable=False, default=0)
    barcode = db.Column(db.String(100), unique=True, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)

    purchases = db.relationship(
        "Purchase", backref="product", lazy=True, cascade="all, delete-orphan"
    )
    sale_items = db.relationship("SaleItem", backref="product", lazy=True)

    @property
    def category_label(self):
        return dict(CATEGORY_CHOICES).get(self.category, self.category)

    @property
    def unit_label(self):
        return dict(UNIT_CHOICES).get(self.unit, self.unit)

    @property
    def is_low_stock(self):
        from flask import current_app
        return self.stock_qty <= current_app.config["LOW_STOCK_THRESHOLD"]

    @property
    def is_near_low_stock(self):
        from flask import current_app
        return self.stock_qty <= current_app.config["NEAR_LOW_STOCK_THRESHOLD"]

    @property
    def is_expiring_soon(self):
        from flask import current_app
        if not self.expiry_date:
            return False
        days_left = (self.expiry_date - date.today()).days
        return 0 <= days_left <= current_app.config["EXPIRY_WARNING_DAYS"]

    @property
    def is_expired(self):
        if not self.expiry_date:
            return False
        return self.expiry_date < date.today()


class Purchase(db.Model):
    __tablename__ = "purchases"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    supplier_name = db.Column(db.String(200))
    # Optional link to a Company profile (Companies tab). When set, this
    # purchase's cost is automatically added to what we owe that company.
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=True, index=True)
    qty = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    # Flat discount (Rs.) the COMPANY gave us on this whole purchase/bill -
    # not per unit. total_cost is already AFTER this discount is taken off.
    discount = db.Column(db.Float, nullable=False, default=0)
    total_cost = db.Column(db.Float, nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today)
    created_at = db.Column(db.DateTime, default=datetime.now)


class Sale(db.Model):
    __tablename__ = "sales"

    id = db.Column(db.Integer, primary_key=True)
    invoice_number = db.Column(db.String(30), unique=True, nullable=False, index=True)
    customer_name = db.Column(db.String(200))
    customer_phone = db.Column(db.String(30))
    subtotal = db.Column(db.Float, nullable=False, default=0)
    discount_type = db.Column(db.String(20), default="flat")
    discount_value = db.Column(db.Float, default=0)
    discount_amount = db.Column(db.Float, default=0)
    grand_total = db.Column(db.Float, nullable=False, default=0)
    cost_of_goods = db.Column(db.Float, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    items = db.relationship("SaleItem", backref="sale", lazy=True, cascade="all, delete-orphan")


class SaleItem(db.Model):
    __tablename__ = "sale_items"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    product_name = db.Column(db.String(200), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    unit_cost = db.Column(db.Float, nullable=False, default=0)
    item_total = db.Column(db.Float, nullable=False)


class ExpenseCategory(db.Model):
    __tablename__ = "expense_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

    expenses = db.relationship("Expense", backref="category_ref", lazy=True)


class Expense(db.Model):
    __tablename__ = "expenses"

    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey("expense_categories.id"), nullable=False)
    description = db.Column(db.String(300))
    amount = db.Column(db.Float, nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    created_at = db.Column(db.DateTime, default=datetime.now)


class ShopLog(db.Model):
    __tablename__ = "shop_logs"

    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(10), nullable=False)  # 'open' or 'close'
    timestamp = db.Column(db.DateTime, default=datetime.now)


class CounterChange(db.Model):
    """Loose change left in the counter at the end of a day.
    It is added to the NEXT day's cash in counter."""
    __tablename__ = "counter_changes"

    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, nullable=False, unique=True, index=True)  # the day it was left over
    amount = db.Column(db.Float, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


class Counter(db.Model):
    """Used to keep the invoice number strictly incrementing and never reset."""
    __tablename__ = "counters"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)
    value = db.Column(db.Integer, nullable=False, default=0)


# ---------------------------------------------------------------------------
# Field Worker medicine tracking
# ---------------------------------------------------------------------------

class FieldWorker(db.Model):
    """A person who takes medicine out to the field.

    Workers are NOT charged for medicine. Whatever they take leaves the shop
    stock; whatever they bring back unused is restocked the same day from the
    Day-End Restock page.
    """
    __tablename__ = "field_workers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False, index=True)
    phone = db.Column(db.String(30))
    created_at = db.Column(db.DateTime, default=datetime.now)

    transactions = db.relationship(
        "FieldWorkerTransaction",
        backref="worker",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="FieldWorkerTransaction.created_at.desc()",
    )


class FieldWorkerTransaction(db.Model):
    """One 'take' by a field worker. May contain several medicines (items)."""
    __tablename__ = "field_worker_transactions"

    id = db.Column(db.Integer, primary_key=True)
    worker_id = db.Column(db.Integer, db.ForeignKey("field_workers.id"), nullable=False)
    # Legacy single-product columns. Kept so databases created by the earlier
    # single-medicine version keep working. New rows store a summary here
    # (e.g. "Oxytet x2, Calcium x1"); the real data lives in `items`.
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    product_name = db.Column(db.String(200), nullable=False, default="")
    qty = db.Column(db.Integer, nullable=False, default=0)
    unit_price = db.Column(db.Float, nullable=False, default=0)
    total_amount = db.Column(db.Float, nullable=False, default=0)
    # Legacy money columns: workers are no longer charged. New rows keep these
    # at 0 / "paid" so old databases keep loading without a migration.
    payment_status = db.Column(db.String(20), nullable=False, default="paid")
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    product = db.relationship("Product")
    items = db.relationship(
        "FieldWorkerTransactionItem",
        backref="transaction",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="FieldWorkerTransactionItem.id",
    )

    @property
    def total_qty(self):
        return sum(i.qty for i in self.items)

    @property
    def is_restocked(self):
        """True once every medicine line of this take has been checked at day-end."""
        return bool(self.items) and all(i.restocked_at is not None for i in self.items)

    @property
    def can_undo(self):
        """A take can be cancelled (stock put back) only on the day it was entered
        and only while nothing has been restocked yet."""
        return (
            bool(self.items)
            and self.created_at is not None
            and self.created_at.date() == date.today()
            and all(i.restocked_at is None for i in self.items)
        )

    @property
    def is_today(self):
        return self.created_at is not None and self.created_at.date() == date.today()


class FieldWorkerTransactionItem(db.Model):
    """A single medicine line inside one field worker transaction."""
    __tablename__ = "field_worker_transaction_items"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer, db.ForeignKey("field_worker_transactions.id"), nullable=False
    )
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    product_name = db.Column(db.String(200), nullable=False)
    qty = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Float, nullable=False, default=0)
    # Legacy money columns (unused now - workers are not charged).
    discount = db.Column(db.Float, nullable=False, default=0)
    item_total = db.Column(db.Float, nullable=False, default=0)
    # Day-end restock: how many units came back unused, and when that was checked.
    returned_qty = db.Column(db.Integer, nullable=False, default=0)
    restocked_at = db.Column(db.DateTime, nullable=True)

    product = db.relationship("Product")

    @property
    def used_qty(self):
        return self.qty - (self.returned_qty or 0)


# ---------------------------------------------------------------------------
# Customer credit & treatment records
# ---------------------------------------------------------------------------

class Customer(db.Model):
    __tablename__ = "customers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False, index=True)
    phone = db.Column(db.String(30))
    created_at = db.Column(db.DateTime, default=datetime.now)

    # `pets` / Pet and the disease / visit-type / fee columns are LEGACY: the
    # customer screen is now only "shop medicine purchases + payments". They stay
    # in the schema so existing databases and old records keep working.
    pets = db.relationship(
        "Pet", backref="customer", lazy=True, cascade="all, delete-orphan"
    )
    treatments = db.relationship(
        "TreatmentRecord",
        backref="customer",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="TreatmentRecord.created_at.desc()",
    )
    payments = db.relationship(
        "CustomerPayment",
        backref="customer",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="CustomerPayment.created_at.desc()",
    )

    @property
    def total_owed(self):
        return sum(t.total_cost for t in self.treatments)

    @property
    def total_paid(self):
        return sum(p.amount for p in self.payments)

    @property
    def balance(self):
        return round(self.total_owed - self.total_paid, 2)


class Pet(db.Model):
    __tablename__ = "pets"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    species = db.Column(db.String(100))
    created_at = db.Column(db.DateTime, default=datetime.now)

    treatments = db.relationship("TreatmentRecord", backref="pet", lazy=True)


class TreatmentRecord(db.Model):
    """One medicine purchase by a customer (table name kept for old databases)."""
    __tablename__ = "treatment_records"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    pet_id = db.Column(db.Integer, db.ForeignKey("pets.id"), nullable=True)
    disease = db.Column(db.String(300))  # free-text condition/disease name
    visit_type = db.Column(db.String(20), nullable=False, default="shop_purchase")
    # Fee charged for the visit itself (e.g. home treatment). Already included in total_cost.
    fee = db.Column(db.Float, nullable=False, default=0)
    total_cost = db.Column(db.Float, nullable=False, default=0)  # medicines + fee
    notes = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    medicines = db.relationship(
        "TreatmentMedicineItem", backref="treatment", lazy=True, cascade="all, delete-orphan"
    )

    @property
    def medicines_cost(self):
        return round((self.total_cost or 0) - (self.fee or 0), 2)


class TreatmentMedicineItem(db.Model):
    """A medicine used/sold as part of one treatment record."""
    __tablename__ = "treatment_medicine_items"

    id = db.Column(db.Integer, primary_key=True)
    treatment_id = db.Column(db.Integer, db.ForeignKey("treatment_records.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    product_name = db.Column(db.String(200), nullable=False)
    qty = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Float, nullable=False, default=0)
    # Flat discount (Rs.) taken off this medicine line. item_total is AFTER discount.
    discount = db.Column(db.Float, nullable=False, default=0)
    item_total = db.Column(db.Float, nullable=False, default=0)

    product = db.relationship("Product")


class CustomerPayment(db.Model):
    __tablename__ = "customer_payments"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False, default=0)
    running_balance = db.Column(db.Float, nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


# ---------------------------------------------------------------------------
# Company (supplier) profiles - credit we owe THEM for stock purchased
# ---------------------------------------------------------------------------

class Company(db.Model):
    """A supplier/company profile. Every purchase linked to a company adds to
    what we owe them; payments we make to the company reduce it."""
    __tablename__ = "companies"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False, index=True)
    phone = db.Column(db.String(30))
    created_at = db.Column(db.DateTime, default=datetime.now)

    # Stock purchases recorded against this company (see Purchase.company_id).
    purchases = db.relationship(
        "Purchase", backref="company", lazy=True, order_by="Purchase.date.desc()"
    )
    previous_amounts = db.relationship(
        "CompanyPreviousAmount",
        backref="company",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="CompanyPreviousAmount.created_at.desc()",
    )
    payments = db.relationship(
        "CompanyPayment",
        backref="company",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="CompanyPayment.created_at.desc()",
    )
    bills = db.relationship(
        "CompanyBill",
        backref="company",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="CompanyBill.created_at.desc()",
    )

    @property
    def total_purchased(self):
        return sum(p.total_cost for p in self.purchases)

    @property
    def total_previous(self):
        return sum(pa.amount for pa in self.previous_amounts)

    @property
    def total_bill_discounts(self):
        return sum(b.discount for b in self.bills)

    @property
    def total_owed(self):
        """What we owe = purchases + previous pending - any flat discounts
        the company gave us on a combined day-bill."""
        return round(self.total_purchased + self.total_previous - self.total_bill_discounts, 2)

    @property
    def total_paid(self):
        return sum(p.amount for p in self.payments)

    @property
    def balance(self):
        """What we still need to pay this company."""
        return round(self.total_owed - self.total_paid, 2)


class CompanyPreviousAmount(db.Model):
    """A pending amount we owed the company before/outside the app - typed in
    directly, no product/stock involved (mirrors customer 'previous pending')."""
    __tablename__ = "company_previous_amounts"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False, default=0)
    note = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class CompanyPayment(db.Model):
    """A payment WE made to a company. By default the money comes out of the
    Bag; if `source` is 'counter' it was paid from the cash counter instead
    and is subtracted from Net Cash in Counter (the Bag is untouched)."""
    __tablename__ = "company_payments"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False, default=0)
    running_balance = db.Column(db.Float, nullable=False, default=0)
    source = db.Column(db.String(10), nullable=False, default="bag", server_default="bag")  # 'bag' or 'counter'
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class CompanyBill(db.Model):
    """A combined bill made from ALL of that company's purchases on one day.

    We often enter some extra purchase price during the day and the company
    then gives us one flat discount on the whole day's bill (not per item).
    This records that discount plus whatever we paid them right then, so a
    printable receipt (gross - discount = net, amount paid, remaining) can
    be produced. The linked CompanyPayment is what actually moves the Bag.
    """
    __tablename__ = "company_bills"

    id = db.Column(db.Integer, primary_key=True)
    company_id = db.Column(db.Integer, db.ForeignKey("companies.id"), nullable=False, index=True)
    bill_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    gross_amount = db.Column(db.Float, nullable=False, default=0)
    # Flat discount (Rs.) the company gave us on this whole day's bill.
    discount = db.Column(db.Float, nullable=False, default=0)
    payment_id = db.Column(db.Integer, db.ForeignKey("company_payments.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)

    payment = db.relationship("CompanyPayment")

    @property
    def net_amount(self):
        """Bill total after the flat discount - what we owe FOR THIS BILL."""
        return round((self.gross_amount or 0) - (self.discount or 0), 2)

    @property
    def paid_amount(self):
        return self.payment.amount if self.payment else 0.0

    @property
    def remaining_amount(self):
        return round(self.net_amount - self.paid_amount, 2)


# ---------------------------------------------------------------------------
# Bag (cash reserve) - total sales money kept aside, minus what was paid out
# to companies, plus/minus manual adjustments.
# ---------------------------------------------------------------------------

class BagTransaction(db.Model):
    """Manual adjustment to the Bag: money physically added to it, or taken
    out of it for personal/shop use. Automatic movements (sales in, company
    payments out) are NOT stored here - they are computed live from Sale and
    CompanyPayment so the Bag never goes out of sync."""
    __tablename__ = "bag_transactions"

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(10), nullable=False)  # 'in' or 'out'
    amount = db.Column(db.Float, nullable=False, default=0)
    note = db.Column(db.String(300))
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


def picker_product_list():
    """Compact product list embedded in a page so the medicine search box can
    filter hundreds of items instantly in the browser (no server round-trip)."""
    return [
        {
            "id": p.id,
            "name": p.name,
            "unit": p.unit_label,
            "category": p.category_label,
            "price": p.selling_price,
            "stock": p.stock_qty,
            "barcode": p.barcode or "",
        }
        for p in Product.query.order_by(Product.name.asc()).all()
    ]


# ---------------------------------------------------------------------------
# App Passwords - stores local passwords for different protected areas
# ---------------------------------------------------------------------------

class AppPassword(db.Model):
    """Stores passwords for different protected sections of the app.
    key examples: 'performance', 'purchase_price', 'purchase_tab',
                  'admin_mode', 'products_tab', etc.
    """
    __tablename__ = "app_passwords"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(50), unique=True, nullable=False)
    label = db.Column(db.String(100), nullable=False)
    password = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)


# ---------------------------------------------------------------------------
# Cash Counter Payment Log - every cash payment during the day
# ---------------------------------------------------------------------------

class CashPaymentLog(db.Model):
    """Logs every payment received at the cash counter or from bag during the day.
    This supplements the existing customer payments with a timestamp screenshot."""
    __tablename__ = "cash_payment_logs"

    id = db.Column(db.Integer, primary_key=True)
    payment_type = db.Column(db.String(30), nullable=False)  # 'sale', 'customer_credit', 'company_out'
    description = db.Column(db.String(300))
    amount = db.Column(db.Float, nullable=False, default=0)
    source = db.Column(db.String(20), nullable=False, default='counter')  # 'counter' or 'bag'
    created_at = db.Column(db.DateTime, default=datetime.now, index=True)


class LicenseState(db.Model):
    """Single-row table that tracks activation and the 1-year trial period.

    `trial_start` is only the date this copy first ran (the old free trial no
    longer exists). The software stays locked until `activated_at` is set;
    each paid maintenance renewal sets `renewed_at` and bumps `renewals`.

    `signature` is an HMAC over the other security-relevant columns, so editing
    the database by hand (e.g. moving trial_start forward) is detected and the
    app stays locked. See routes/license.py.
    """
    __tablename__ = "license_state"

    id = db.Column(db.Integer, primary_key=True)
    install_id = db.Column(db.String(40), nullable=False)
    trial_start = db.Column(db.DateTime, nullable=False)
    last_seen = db.Column(db.DateTime, nullable=False)   # latest clock reading (guards against clock roll-back)
    activated_at = db.Column(db.DateTime, nullable=True)
    signature = db.Column(db.String(64), nullable=False, default="")
    renewals = db.Column(db.Integer, nullable=False, default=0)       # paid maintenance renewals so far
    renewed_at = db.Column(db.DateTime, nullable=True)                # when the latest renewal was entered
    # Expiry-email bookkeeping (not security relevant, so not signed)
    email_sent_at = db.Column(db.DateTime, nullable=True)
    email_attempt_at = db.Column(db.DateTime, nullable=True)


class SaleReturn(db.Model):
    """Cash refund, optionally linked to a paid sales invoice."""
    __tablename__ = "sale_returns"
    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.id"), nullable=True, index=True)
    request_token = db.Column(db.String(64), unique=True, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    calculated_subtotal = db.Column(db.Float, nullable=True)  # Internal value; never printed.
    restocked_cost = db.Column(db.Float, nullable=False, default=0)
    reason = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now, nullable=False, index=True)
    sale = db.relationship("Sale", backref="returns")
    items = db.relationship("SaleReturnItem", backref="return_record", cascade="all, delete-orphan")

    @property
    def receipt_number(self):
        return f"RET-{self.id:06d}"

    @property
    def customer_label(self):
        return (self.sale.customer_name if self.sale else None) or "Walk-in Customer"

    @property
    def invoice_label(self):
        return self.sale.invoice_number if self.sale else "No invoice"


class SaleReturnItem(db.Model):
    __tablename__ = "sale_return_items"
    id = db.Column(db.Integer, primary_key=True)
    return_id = db.Column(db.Integer, db.ForeignKey("sale_returns.id"), nullable=False)
    sale_item_id = db.Column(db.Integer, db.ForeignKey("sale_items.id"), nullable=True, index=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    product_name = db.Column(db.String(200), nullable=False)
    qty = db.Column(db.Integer, nullable=False)
    amount = db.Column(db.Float, nullable=False)
    restocked = db.Column(db.Boolean, nullable=False, default=False)
    sale_item = db.relationship("SaleItem")
