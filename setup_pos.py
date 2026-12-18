"""Initialize a new local installation without publishing any credentials."""
from getpass import getpass
import hashlib
import json
import os
import secrets

from local_settings import ROOT, SETTINGS_PATH


def activation_hash(code):
    code = code.strip()
    if not code:
        raise ValueError("Activation code cannot be blank.")
    return hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), b"nls-activation-v1", 200_000).hex()


def new_settings(code):
    data = {
        "SECRET_KEY": secrets.token_hex(32),
        "LICENSE_SIGN_KEY": secrets.token_hex(32),
        "LICENSE_MAINT_KEY": secrets.token_hex(32),
        "ACTIVATION_CODE_HASH": activation_hash(code),
    }
    for area in ("ADMIN", "MANAGER", "PERFORMANCE", "PURCHASE", "MONEY_EDIT", "STOCK_DECREASE"):
        data[f"{area}_PASSWORD"] = secrets.token_urlsafe(16)
    return data


def write_settings(path, data):
    with open(path, "x", encoding="utf-8",
              opener=lambda name, flags: os.open(name, flags, 0o600)) as out:
        json.dump(data, out, indent=2)
        out.write("\n")


def main():
    if SETTINGS_PATH.exists():
        raise SystemExit("Settings already exist. No changes made.")
    if any((ROOT / subdir / "nls.db").exists() for subdir in ("instance", "app_data/instance")):
        raise SystemExit("Existing shop found. Restore the original settings. See README.md.")
    code = getpass("Choose a private activation code (at least 12 characters): ").strip()
    if len(code) < 12 or code != getpass("Repeat activation code: ").strip():
        raise SystemExit("Codes must match and have at least 12 characters.")
    write_settings(SETTINGS_PATH, new_settings(code))
    print(f"Created {SETTINGS_PATH}. Keep a private backup.")
    print("Find the initial Admin and Password Manager passwords in this file.")
    print("Keep the activation code separately. Only its hash was saved.")


if __name__ == "__main__":
    main()
