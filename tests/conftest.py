"""Never use a live shop's keys, database or SMTP account in these tests."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory

_test_dir = TemporaryDirectory()
os.environ["POS_SETTINGS_FILE"] = str(Path(_test_dir.name) / "test-settings.json")
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
for name in ("MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_DEFAULT_SENDER", "OWNER_EMAIL"):
    os.environ[name] = ""

from setup_pos import new_settings  # noqa: E402

os.environ.update(new_settings("temporary test code"))
