# Veterinary-Pharmacy-POS

A local point-of-sale and inventory system for a veterinary pharmacy. The same Flask application runs in a browser on the shop computer or in a Windows desktop window. SQLite stores the shop records, and the interface, fonts and charts are bundled for offline use.

## What the shop can do

| Workflow | Capabilities |
| --- | --- |
| Stock | Track medicine batches, expiry dates and low quantities. Print barcode and QR labels. |
| Sales | Search products, apply discounts, issue invoices and print 58 mm or 80 mm receipts. |
| Returns | Look up an invoice or search by medicine. Record full or partial returns, update stock and deduct the actual cash refund. |
| Accounts | Track customer credit, supplier purchases, outstanding balances, payments and expenses. |
| Field work | Issue medicine to workers and reconcile unused quantities at the end of the day. |
| Reporting | Review sales and profit trends, save daily PDFs and optionally email summaries. |

## Run a new shop locally

Use Python 3.11 or 3.12. From the repository root, create and activate a virtual environment.

```sh
python -m venv .venv
```

On Windows PowerShell run `.\.venv\Scripts\Activate.ps1`. On macOS or Linux run `source .venv/bin/activate`. Then run the following commands.

```sh
python -m pip install -r requirements-web.txt
python setup_pos.py
python app.py
```

1. During setup, choose and save a private activation code of at least 12 characters. The setup tool saves its hash and generates the remaining secrets in `.pos-settings.json`.
2. Open **http://127.0.0.1:5000**. Select the person icon beside the developer name and enter the activation code. The initial activation period is 365 days.
3. For inventory administration, switch to **Admin** using `ADMIN_PASSWORD` from the private file. The password manager uses a separate `MANAGER_PASSWORD`.
4. To explore sample inventory, stop the app and run `python seed_data.py` on a fresh demo database. It skips an inventory that already contains products.

See [Windows desktop installation](README-DESKTOP.md) for the native window, executable build and backup locations.

## Record a medicine return

Open **Medicine Returns** below **Sales & Billing**. Use **Find invoice (optional)** or search by name or barcode. Enter the quantity and confirm the cash amount. The subtotal is a suggestion and the actual refund is editable. Confirming the return adds the quantity to stock, records the refund against the counter and opens a printable receipt. The cashier pays the customer separately.

## Configuration and backups

- Keep the private settings, database and backups out of Git. The web version uses `instance/nls.db` by default. Protect that file because the existing password manager stores section passwords in the database as readable values. Use a trusted local workstation and restrict file access.
- Environment variables override matching JSON settings. To use a different private settings file, set `POS_SETTINGS_FILE` to its absolute path. All JSON values must be strings.
- Set `SHOP_NAME`, `SHOP_ADDRESS`, `SHOP_EMAIL`, `SHOP_PHONE` and `DEVELOPER_PHONE` privately as needed. A custom receipt logo can be placed at `static/img/logo.png`.
- For optional email, configure `OWNER_EMAIL`, `MAIL_USERNAME` and `MAIL_PASSWORD`. The mail sender defaults to the username. The SMTP host and port can be changed through `MAIL_SERVER` and `MAIL_PORT`.
- The initial section passwords are used to seed missing records. Change existing section passwords in the password manager. Stock reductions and supplier corrections use `STOCK_DECREASE_PASSWORD` and `MONEY_EDIT_PASSWORD` respectively.

### Existing installations

Close the application and back up the existing database and settings before an upgrade. Keep the original installation intact until you have verified a backup copy. Do not generate new license keys for a live database.

For a legacy build with embedded settings, the authorized maintainer must privately transfer the original signing and maintenance keys as hexadecimal strings to `LICENSE_SIGN_KEY` and `LICENSE_MAINT_KEY`, and retain `ACTIVATION_CODE_HASH`. Supply a private `SECRET_KEY` and the six password settings listed in [setup_pos.py](setup_pos.py). Restore any shop contact and mail settings separately. Existing password records remain in the database. Changing the license signing key can lock an existing installation.

## Run the checks

Use the activated virtual environment and Node.js 18 or newer. The test suite uses temporary SQLite databases and independent test keys.

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
node tests/test_returns_ui.cjs
```

## Project layout

| Path | Purpose |
| --- | --- |
| `app.py`, `config.py`, `local_settings.py` | Flask startup and private configuration |
| `models.py`, `schema_updates.py` | SQLAlchemy records and SQLite upgrades |
| `routes/` | Pharmacy workflows, access controls and reporting |
| `templates/`, `static/` | Jinja views, local JavaScript, styles and bundled assets |
| `desktop_app.py`, `build.bat` | Windows launcher and packaging |
| `tests/` | Backend, installation and returns UI checks |

The bundled Bootstrap, Bootstrap Icons and Chart.js files retain their upstream MIT notices. The font licenses are included in [static/vendor/fonts](static/vendor/fonts).
