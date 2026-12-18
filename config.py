import os
from local_settings import required, setting

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    # --- Core ---
    SECRET_KEY = required("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = setting(
        "DATABASE_URL", "sqlite:///" + os.path.join(BASE_DIR, "instance", "nls.db")
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # --- Mail (SMTP) ---
    MAIL_SERVER = setting("MAIL_SERVER", "smtp.gmail.com")
    MAIL_PORT = int(setting("MAIL_PORT", 587))
    MAIL_USE_TLS = True
    MAIL_USE_SSL = False
    MAIL_USERNAME = setting("MAIL_USERNAME")
    MAIL_PASSWORD = setting("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = setting("MAIL_DEFAULT_SENDER", MAIL_USERNAME)

    # --- Shop info ---
    OWNER_EMAIL = setting("OWNER_EMAIL")
    OWNER_NAME = setting("OWNER_NAME", "Shop Owner")
    SHOP_NAME = setting("SHOP_NAME", "National Livestock Services Center")
    # Urdu motto, shown in stylish Nastaliq right after the shop heading
    SHOP_MOTTO_URDU = setting("SHOP_MOTTO_URDU", "ہمارا نصب العین خوشحال فارمر")
    SHOP_ADDRESS = setting("SHOP_ADDRESS")
    SHOP_EMAIL = setting("SHOP_EMAIL")
    SHOP_PHONE = setting("SHOP_PHONE")
    SHOP_PHONE_2 = setting("SHOP_PHONE_2")
    # WhatsApp contact numbers (shown next to a WhatsApp icon on the receipt)
    SHOP_WHATSAPP_1 = setting("SHOP_WHATSAPP_1")
    SHOP_WHATSAPP_2 = setting("SHOP_WHATSAPP_2")
    # Put your logo file at static/img/logo.png (square logo, ~300x300px works best).
    # If the file doesn't exist, the receipt just skips it - nothing breaks.
    SHOP_LOGO = setting("SHOP_LOGO", "img/logo.png")
    # Printed near the bottom of every receipt. Edit freely.
    RECEIPT_NOTE_LINE1 = setting(
        "RECEIPT_NOTE_LINE1",
        "ہمارے ہاں تمام جانوروں کی ملکی و غیر ملکی ادویات، ویکسین، کیلشیم دستیاب ہے۔",
    )
    RECEIPT_NOTE_LINE2 = setting(
        "RECEIPT_NOTE_LINE2",
        "جانوروں کی نسل کشی کے لیے امپورٹڈ اور لوکل تمام سیمن دستیاب ہیں۔",
    )
    RECEIPT_NOTE_LINE3 = setting(
        "RECEIPT_NOTE_LINE3",
        "جانوروں کے بلڈ ٹیسٹ اور الٹرا ساؤنڈ کی سہولت موجود ہے۔",
    )
    # Default thermal paper width shown on the receipt screen (58 or 80).
    RECEIPT_DEFAULT_WIDTH_MM = int(setting("RECEIPT_DEFAULT_WIDTH_MM", 80))

    # --- Business rules ---
    LOW_STOCK_THRESHOLD = 3
    NEAR_LOW_STOCK_THRESHOLD = 5
    EXPIRY_WARNING_DAYS = 30
    INVOICE_PREFIX = "NLS-"

    # --- Developer credit (shown in the app footer and on printed receipts) ---
    DEVELOPER_NAME = "Muhammad Arham Khan"
    DEVELOPER_PHONE = setting("DEVELOPER_PHONE")

    # --- Licence / activation ---
    # The software needs an activation code the first time it runs. After the
    # trial period (1 year from activation) it locks again until the developer
    # is contacted and the unlock code is entered.
    # Preserve the original signing and maintenance keys for existing shops.
    # Public sources contain no deployment keys or activation code.
    LICENSE_PERIOD_DAYS = 365         # 1 year between unlocks
    LICENSE_WARNING_DAYS = 30         # show a "maintenance due soon" banner this many days before (0 = never)
    LICENSE_DB_LABEL = "SQL Server"      # database name shown on the "free trial ended" screen
    LICENSE_DB_USER = setting("LICENSE_DB_USER")
    LICENSE_RENT_PRICE = None            # USD shown on the "Annual Rent Due" screen from the 2nd year on (None = don't show)
    LICENSE_ACTIVATION_PRICE = None   # USD shown on the activation screen (None = don't show a price)
    LICENSE_MAINTENANCE_PRICE = 50    # USD - database maintenance every LICENSE_PERIOD_DAYS
