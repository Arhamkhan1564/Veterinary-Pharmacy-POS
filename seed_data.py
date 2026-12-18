"""
Run this once after the app has started (so the database tables exist)
to insert 10 sample products across all categories:

    python seed_data.py
"""
from datetime import date, timedelta

from app import create_app
from models import db, Product

SAMPLE_PRODUCTS = [
    dict(
        name="Amoxicillin Oral Syrup 60ml",
        category="oral_syrup",
        unit="bottle",
        batch_number="OS-101",
        expiry_date=date.today() + timedelta(days=20),
        purchase_price=180.0,
        selling_price=250.0,
        stock_qty=25,
        barcode="NLS00000001",
    ),
    dict(
        name="Cough Relief Syrup 100ml",
        category="oral_syrup",
        unit="bottle",
        batch_number="OS-102",
        expiry_date=date.today() + timedelta(days=200),
        purchase_price=140.0,
        selling_price=190.0,
        stock_qty=2,
        barcode="NLS00000002",
    ),
    dict(
        name="Neem Herbal Tonic 250ml",
        category="herbal",
        unit="bottle",
        batch_number="HB-201",
        expiry_date=date.today() + timedelta(days=365),
        purchase_price=220.0,
        selling_price=310.0,
        stock_qty=15,
        barcode=None,
    ),
    dict(
        name="Herbal Digestive Powder 500g",
        category="herbal",
        unit="kg",
        batch_number="HB-202",
        expiry_date=date.today() + timedelta(days=180),
        purchase_price=300.0,
        selling_price=420.0,
        stock_qty=8,
        barcode=None,
    ),
    dict(
        name="Oxytetracycline Injection 100ml",
        category="injection",
        unit="vial",
        batch_number="INJ-301",
        expiry_date=date.today() + timedelta(days=15),
        purchase_price=350.0,
        selling_price=480.0,
        stock_qty=3,
        barcode="NLS00000003",
    ),
    dict(
        name="Multivitamin Injection 30ml",
        category="injection",
        unit="vial",
        batch_number="INJ-302",
        expiry_date=date.today() + timedelta(days=250),
        purchase_price=260.0,
        selling_price=360.0,
        stock_qty=20,
        barcode=None,
    ),
    dict(
        name="FMD Vaccine (Cattle)",
        category="vaccine",
        unit="vial",
        batch_number="VAC-401",
        expiry_date=date.today() + timedelta(days=90),
        purchase_price=500.0,
        selling_price=700.0,
        stock_qty=12,
        barcode="NLS00000004",
    ),
    dict(
        name="Newcastle Disease Vaccine (Poultry)",
        category="vaccine",
        unit="vial",
        batch_number="VAC-402",
        expiry_date=date.today() + timedelta(days=10),
        purchase_price=150.0,
        selling_price=220.0,
        stock_qty=1,
        barcode=None,
    ),
    dict(
        name="Cow Milking Machine (Single Bucket)",
        category="other",
        unit="piece",
        batch_number="EQ-501",
        expiry_date=None,
        purchase_price=45000.0,
        selling_price=58000.0,
        stock_qty=4,
        barcode="NLS00000005",
    ),
    dict(
        name="Veterinary Examination Gloves (Box of 50)",
        category="other",
        unit="piece",
        batch_number="EQ-502",
        expiry_date=None,
        purchase_price=800.0,
        selling_price=1100.0,
        stock_qty=30,
        barcode=None,
    ),
]


def run():
    app = create_app()
    with app.app_context():
        if Product.query.count() > 0:
            print("Products already exist — skipping seed to avoid duplicates.")
            return

        for data in SAMPLE_PRODUCTS:
            db.session.add(Product(**data))

        db.session.commit()
        print(f"Seeded {len(SAMPLE_PRODUCTS)} sample products successfully.")


if __name__ == "__main__":
    run()
