"""Licence / activation / database maintenance.

How it works
------------
* The first time the app starts there is NO free trial: every page is replaced
  by the "Activation Required" lock screen until the correct activation code is
  entered.
* Activation covers LICENSE_PERIOD_DAYS (1 year, see config.py).
* When that year is over, every page is locked again with a
  "Trial Period Over" screen telling the owner to contact the developer. The
  developer enters the unlock code (the same code as the activation code, or a
  per-shop maintenance code); it covers another 1 year (and so on, every year). Nothing is deleted or changed in the
  shop's data - the lock only blocks access.
* The owner is e-mailed once when a maintenance lock starts (retried hourly if
  there was no internet).
* Maintenance codes are different for every shop and every renewal (they are
  made from the shop's Customer ID and the renewal number with
  python -m tools.make_maintenance_code), so an old code can't be reused.

Tamper protection (stops casual tricks, not a determined programmer)
--------------------------------------------------------------------
* The licence dates are signed (HMAC), so editing nls.db by hand locks the app.
  A locked-for-tampering app needs a maintenance-style code from the developer.
* The latest clock reading is remembered, so winding the PC clock back does
  not extend the period.
* The activation code is stored only as a salted PBKDF2 hash, never in plain text.

Do NOT change _SIGN_KEY or _MAINT_KEY after software has been delivered -
existing installations would see their (valid) records as tampered.
"""
import hashlib
import hmac
import math
import os
import threading
import time
import uuid
from collections import namedtuple
from datetime import datetime, timedelta

from flask import (
    Blueprint, current_app, flash, g, jsonify, redirect, render_template,
    request, url_for,
)

from local_settings import required
from models import db, LicenseState

license_bp = Blueprint("license", __name__)

# ---------------------------------------------------------------------------
# The private settings file and environment values stay outside the source tree.
# ---------------------------------------------------------------------------
_SIGN_KEY = bytes.fromhex(required("LICENSE_SIGN_KEY"))
_CODE_SALT = b"nls-activation-v1"
_CODE_ITERATIONS = 200_000
ACTIVATION_CODE_HASH = required("ACTIVATION_CODE_HASH")
# Key for the per-shop, per-renewal maintenance codes (tools.make_maintenance_code uses the same key)
_MAINT_KEY = bytes.fromhex(required("LICENSE_MAINT_KEY"))

# Wrong-code throttle: after this many misses in a row, wait before allowing more.
_MAX_MISSES = 5
_COOLDOWN_SECONDS = 60
_throttle = {"misses": 0, "blocked_until": 0.0}

Status = namedtuple("Status", "state locked period_start period_end days_left")
# state: "inactive" (never activated) | "active" | "maintenance" (period over) | "tampered"


# ---------------------------------------------------------------------------
# Record keeping
# ---------------------------------------------------------------------------
def _now():
    return datetime.now().replace(microsecond=0)


def _sign(row):
    activated = row.activated_at.isoformat() if row.activated_at else "-"
    payload = f"{row.install_id}|{row.trial_start.isoformat()}|{row.last_seen.isoformat()}|{activated}"
    if row.renewals:                      # old rows (no renewals) keep their original signature
        renewed = row.renewed_at.isoformat() if row.renewed_at else "-"
        payload += f"|{row.renewals}|{renewed}"
    return hmac.new(_SIGN_KEY, payload.encode(), hashlib.sha256).hexdigest()


def _signature_ok(row):
    return hmac.compare_digest(row.signature or "", _sign(row))


def _save(row):
    row.signature = _sign(row)
    db.session.commit()


def ensure_license_row():
    """Return the licence row, creating it on the very first run (the software
    then stays locked until an activation code is entered)."""
    row = LicenseState.query.first()
    if row is None:
        now = _now()
        row = LicenseState(install_id=uuid.uuid4().hex, trial_start=now, last_seen=now)
        db.session.add(row)
        _save(row)
    return row


def customer_id(row=None):
    """Short, readable shop ID shown on the lock screen. The developer needs it
    to make the maintenance code for this shop."""
    row = row or ensure_license_row()
    return row.install_id[:12].upper()


def _period_bounds(row):
    period_days = current_app.config.get("LICENSE_PERIOD_DAYS", 365)
    start = row.renewed_at or row.activated_at
    return start, start + timedelta(days=period_days)


def get_status():
    """Current licence status (cached per request)."""
    cached = getattr(g, "_license_status", None)
    if cached is not None:
        return cached

    row = ensure_license_row()

    if not _signature_ok(row):
        status = Status("tampered", True, None, None, 0)
    else:
        now = _now()
        effective_now = max(now, row.last_seen)      # clock roll-back guard
        if effective_now - row.last_seen >= timedelta(hours=1):
            try:
                row.last_seen = effective_now
                _save(row)
            except Exception:  # noqa: BLE001 - never break the app over this
                db.session.rollback()
        if not row.activated_at:
            status = Status("inactive", True, None, None, 0)
        else:
            start, end = _period_bounds(row)
            if effective_now >= end:
                status = Status("maintenance", True, start, end, 0)
            else:
                days_left = max(1, math.ceil((end - effective_now).total_seconds() / 86400))
                status = Status("active", False, start, end, days_left)

    g._license_status = status
    return status


def _check_code(entered):
    derived = hashlib.pbkdf2_hmac(
        "sha256", (entered or "").strip().encode("utf-8"), _CODE_SALT, _CODE_ITERATIONS
    ).hex()
    return hmac.compare_digest(derived, ACTIVATION_CODE_HASH)


def maintenance_code(cust_id, cycle):
    """The maintenance code for a shop and renewal number (1 = first renewal,
    1 year after activation). Shown as XXXX-XXXX-XXXX."""
    digest = hmac.new(_MAINT_KEY, f"{cust_id.upper()}|{int(cycle)}".encode(), hashlib.sha256).hexdigest()
    d = digest[:12].upper()
    return f"{d[:4]}-{d[4:8]}-{d[8:]}"


def _check_maintenance_code(entered, row):
    # The developer's unlock code (same secret as the activation code) always works.
    if _check_code(entered):
        return True
    cleaned = (entered or "").strip().upper().replace("-", "").replace(" ", "")
    expected = maintenance_code(customer_id(row), row.renewals + 1).replace("-", "")
    return hmac.compare_digest(cleaned, expected)


def _activate():
    row = ensure_license_row()
    now = _now()
    row.last_seen = max(now, row.last_seen)
    row.activated_at = now
    row.renewals = 0
    row.renewed_at = None
    row.email_sent_at = None
    row.email_attempt_at = None
    _save(row)
    g._license_status = None


def _renew():
    """A valid maintenance code was entered: start a new maintenance period."""
    row = ensure_license_row()
    now = _now()
    row.last_seen = max(now, row.last_seen)
    if not row.activated_at:
        row.activated_at = now
    row.renewals = (row.renewals or 0) + 1
    row.renewed_at = now
    row.email_sent_at = None           # so the NEXT maintenance lock e-mails again
    row.email_attempt_at = None
    _save(row)          # also re-signs, which repairs a "tampered" record
    g._license_status = None


# ---------------------------------------------------------------------------
# Owner e-mail (sent in the background so the lock screen opens instantly)
# ---------------------------------------------------------------------------
_email_busy = threading.Lock()


def _maybe_send_expiry_email(status):
    if status.state != "maintenance":
        return                                   # only the maintenance lock sends an e-mail
    row = LicenseState.query.first()
    if row is None or row.email_sent_at:
        return
    now = datetime.now()
    if row.email_attempt_at and now - row.email_attempt_at < timedelta(hours=1):
        return                                   # tried recently (e.g. no internet)
    if not _email_busy.acquire(blocking=False):
        return                                   # one is already on its way

    try:
        row.email_attempt_at = now
        db.session.commit()
    except Exception:  # noqa: BLE001
        db.session.rollback()
        _email_busy.release()
        return

    app = current_app._get_current_object()
    period_start, period_end = status.period_start, status.period_end

    def worker():
        try:
            from routes.email_service import try_send_maintenance_email

            with app.app_context():
                sent, _err = try_send_maintenance_email(period_start, period_end)
                if sent:
                    r = LicenseState.query.first()
                    r.email_sent_at = datetime.now()
                    db.session.commit()
        except Exception:  # noqa: BLE001
            app.logger.exception("Could not send licence-expiry email")
        finally:
            _email_busy.release()

    threading.Thread(target=worker, daemon=True).start()


# ---------------------------------------------------------------------------
# Enforcement - registered as app.before_request in app.py
# ---------------------------------------------------------------------------
def enforce_license():
    endpoint = request.endpoint
    if endpoint is None or endpoint == "static" or endpoint.startswith("license."):
        return None

    status = get_status()
    if not status.locked:
        return None

    _maybe_send_expiry_email(status)

    # fetch()/XHR calls (sales search, checkout) get JSON instead of a redirect
    if (
        request.is_json
        or request.headers.get("Sec-Fetch-Dest") == "empty"
        or request.path.startswith("/sales/product-search")
        or request.path == "/sales/checkout"
    ):
        return jsonify({
            "success": False,
            "message": "Software activation required. Please contact the developer.",
        }), 402
    return redirect(url_for("license.locked"))


@license_bp.app_context_processor
def inject_license_banner():
    """Gives base.html the 'maintenance due soon' info (only in the last N days)."""
    warn_days = current_app.config.get("LICENSE_WARNING_DAYS", 30)
    try:
        status = get_status()
    except Exception:  # noqa: BLE001
        return {"license_warning": None}
    if warn_days and status.state == "active" and status.days_left <= warn_days:
        return {"license_warning": {
            "days_left": status.days_left,
            "period_end": status.period_end,
            "price": current_app.config.get("LICENSE_MAINTENANCE_PRICE", 50),
        }}
    return {"license_warning": None}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def _render_lock(error=None, show_bar=False):
    status = get_status()
    cfg = current_app.config
    return render_template(
        "license_locked.html",
        status=status,
        error=error,
        show_bar=False,
        owner_name=cfg.get("OWNER_NAME", ""),
        customer_id=customer_id(),
        renewals=(ensure_license_row().renewals or 0),
        rent_price=cfg.get("LICENSE_RENT_PRICE"),
        shop_email=cfg.get("SHOP_EMAIL", ""),
        db_label=cfg.get("LICENSE_DB_LABEL", "SQL Server"),
        db_user=cfg.get("LICENSE_DB_USER", ""),
        activation_price=cfg.get("LICENSE_ACTIVATION_PRICE"),
        maintenance_price=cfg.get("LICENSE_MAINTENANCE_PRICE", 50),
        period_years=max(1, round(cfg.get("LICENSE_PERIOD_DAYS", 365) / 365)),
    )


@license_bp.route("/license/locked")
def locked():
    status = get_status()
    if not status.locked:
        return redirect(url_for("dashboard.index"))
    _maybe_send_expiry_email(status)
    return _render_lock()


@license_bp.route("/license/activate", methods=["POST"])
def activate():
    status = get_status()
    if not status.locked:
        return redirect(url_for("dashboard.index"))

    now = time.monotonic()
    if now < _throttle["blocked_until"]:
        wait = int(_throttle["blocked_until"] - now) + 1
        return _render_lock(f"Too many wrong attempts. Please wait {wait} seconds and try again.", True)

    entered = request.form.get("code", "")
    if status.state == "inactive":
        ok, success_msg = _check_code(entered), "Software activated successfully. Thank you!"
        apply_fn = _activate
    else:  # "maintenance" or "tampered": needs the developer's maintenance code
        ok = _check_maintenance_code(entered, ensure_license_row())
        success_msg = "Software unlocked. Thank you!"
        apply_fn = _renew

    if ok:
        _throttle.update(misses=0, blocked_until=0.0)
        apply_fn()
        flash(success_msg, "success")
        return redirect(url_for("dashboard.index"))

    _throttle["misses"] += 1
    if _throttle["misses"] >= _MAX_MISSES:
        _throttle.update(misses=0, blocked_until=now + _COOLDOWN_SECONDS)
    return _render_lock("Invalid code. Please check it and try again.", True)


def _terminate():
    """Close the desktop window (pywebview) and stop the app."""
    try:
        import webview

        for w in list(webview.windows):
            w.destroy()
    except Exception:  # noqa: BLE001 - not running inside the desktop window
        pass
    time.sleep(0.5)
    os._exit(0)


@license_bp.route("/license/exit", methods=["POST"])
def exit_software():
    threading.Timer(0.6, _terminate).start()
    return (
        "<!doctype html><meta charset='utf-8'><title>Closed</title>"
        "<body style='font-family:sans-serif;background:#212529;color:#adb5bd;"
        "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
        "<p>Closing software&hellip; you can close this window.</p></body>"
    )
