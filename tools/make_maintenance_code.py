"""Create the database-maintenance code for one shop.

Usage (from the project folder):
    python -m tools.make_maintenance_code CUSTOMER_ID [RENEWAL_NUMBER]

CUSTOMER_ID is shown on the software's lock screen ("Your Customer ID").
RENEWAL_NUMBER is 1 for the first maintenance payment (1 year after
activation), 2 for the next one (2 years), and so on. It defaults to 1.

Give the printed code to the shop owner after they have paid the maintenance
fee. A code only works for that shop and that renewal number.
"""
import hashlib
import hmac
import sys

from local_settings import required

MAINT_KEY = bytes.fromhex(required("LICENSE_MAINT_KEY"))

if len(sys.argv) not in (2, 3) or not sys.argv[1].strip():
    sys.exit("Usage: python -m tools.make_maintenance_code CUSTOMER_ID [RENEWAL_NUMBER]")

cust_id = sys.argv[1].strip().upper()
cycle = int(sys.argv[2]) if len(sys.argv) == 3 else 1
d = hmac.new(MAINT_KEY, f"{cust_id}|{cycle}".encode(), hashlib.sha256).hexdigest()[:12].upper()
print(f"Maintenance code for {cust_id} (renewal #{cycle}): {d[:4]}-{d[4:8]}-{d[8:]}")
