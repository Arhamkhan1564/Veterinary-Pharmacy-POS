"""Password Manager - manage passwords for different protected sections."""
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, session

from local_settings import required
from models import db, AppPassword

passwords_bp = Blueprint("passwords", __name__)

# Only seed missing rows. Passwords edited by the shop stay in its database.
DEFAULT_PASSWORDS = {
    "admin_mode": ("Admin Mode (Full Access)", required("ADMIN_PASSWORD")),
    "performance": ("Performance Tab", required("PERFORMANCE_PASSWORD")),
    "purchase_price": ("Purchase Price (visible)", required("PURCHASE_PASSWORD")),
    "purchase_tab": ("Purchase (Stock In) Tab", required("PURCHASE_PASSWORD")),
    "products_tab": ("Products Tab", required("ADMIN_PASSWORD")),
    "expenses_tab": ("Expenses Tab", required("ADMIN_PASSWORD")),
    "bag_tab": ("Bag Tab", required("ADMIN_PASSWORD")),
    "companies_tab": ("Companies Tab", required("ADMIN_PASSWORD")),
    "barcode_tab": ("Barcode Generator Tab", required("ADMIN_PASSWORD")),
    "stock_tab": ("Remaining Stock Tab", required("ADMIN_PASSWORD")),
}

MANAGER_PASSWORD_KEY = "password_manager"
MANAGER_DEFAULT_PASSWORD = required("MANAGER_PASSWORD")


def seed_default_passwords():
    """Called at startup to ensure all default passwords exist."""
    existing = {p.key for p in AppPassword.query.all()}
    changed = False
    for key, (label, pw) in DEFAULT_PASSWORDS.items():
        if key not in existing:
            db.session.add(AppPassword(key=key, label=label, password=pw))
            changed = True
    if MANAGER_PASSWORD_KEY not in existing:
        db.session.add(AppPassword(
            key=MANAGER_PASSWORD_KEY,
            label="Password Manager Access",
            password=MANAGER_DEFAULT_PASSWORD,
        ))
        changed = True
    if changed:
        db.session.commit()


def get_password(key):
    """Return the stored password for a key, or default if missing."""
    row = AppPassword.query.filter_by(key=key).first()
    if row:
        return row.password
    _, default_pw = DEFAULT_PASSWORDS.get(key, ("", ""))
    return default_pw


def check_password(key, entered):
    """Return True if the entered password matches the stored one for key."""
    return entered == get_password(key)


@passwords_bp.route("/passwords", methods=["GET", "POST"])
def password_manager():
    """The password manager page - protected by its own master password."""
    unlocked = session.get("password_manager_unlocked", False)

    if request.method == "POST":
        action = request.form.get("action")

        if action == "unlock":
            entered = request.form.get("master_password", "")
            manager_row = AppPassword.query.filter_by(key=MANAGER_PASSWORD_KEY).first()
            correct = manager_row.password if manager_row else MANAGER_DEFAULT_PASSWORD
            if entered == correct:
                session["password_manager_unlocked"] = True
                return redirect(url_for("passwords.password_manager"))
            flash("Incorrect password.", "danger")
            return render_template("password_manager_lock.html")

        if not unlocked:
            flash("Please unlock the password manager first.", "danger")
            return render_template("password_manager_lock.html")

        if action == "update":
            key = request.form.get("key", "").strip()
            new_pw = request.form.get("new_password", "").strip()
            confirm_pw = request.form.get("confirm_password", "").strip()

            if not key or not new_pw:
                flash("Key and new password are required.", "danger")
            elif new_pw != confirm_pw:
                flash("Passwords do not match.", "danger")
            elif len(new_pw) < 4:
                flash("Password must be at least 4 characters.", "danger")
            else:
                row = AppPassword.query.filter_by(key=key).first()
                if row:
                    row.password = new_pw
                    row.updated_at = datetime.now()
                else:
                    label = dict((k, l) for k, (l, _) in DEFAULT_PASSWORDS.items()).get(key, key)
                    db.session.add(AppPassword(key=key, label=label, password=new_pw))
                db.session.commit()
                flash(f"Password for '{key}' updated successfully.", "success")

        elif action == "lock":
            session.pop("password_manager_unlocked", None)
            return redirect(url_for("passwords.password_manager"))

    if not unlocked:
        return render_template("password_manager_lock.html")

    passwords = AppPassword.query.order_by(AppPassword.key.asc()).all()
    return render_template("password_manager.html", passwords=passwords)


@passwords_bp.route("/mode/set", methods=["POST"])
def set_mode():
    """Set app mode; entering Admin mode requires its password."""
    mode = request.form.get("mode", "salesman")
    if mode == "admin":
        entered = request.form.get("password", "")
        if not check_password("admin_mode", entered):
            flash("Incorrect admin password.", "danger")
            return redirect(url_for("dashboard.index"))
        session["app_mode"] = "admin"
        flash("Switched to Admin mode.", "success")
    else:
        session.pop("password_manager_unlocked", None)
        session["app_mode"] = "salesman"
        flash("Switched to Salesman mode.", "info")
    return redirect(url_for("dashboard.index"))


@passwords_bp.route('/mode/current')
def current_mode():
    from flask import jsonify
    return jsonify(mode=session.get('app_mode', 'salesman'))
