"""
Desktop launcher for National Livestock and Services Center.

This turns the Flask web app into a standalone Windows desktop app:
- Runs the Flask server in a background thread on 127.0.0.1
- Opens a native window (via pywebview) pointing at it - no browser needed
- Keeps the database and barcode images in a persistent "app_data" folder
  next to the .exe, so nothing is lost when the app is closed/updated.

Build it into a single .exe with build.bat (see README-DESKTOP.md).
"""
import os
import sys
import filecmp
import shutil
import socket
import threading
import time


def resource_path():
    """Folder containing the bundled read-only source (templates, code).
    When frozen by PyInstaller this is the temp extraction folder."""
    if getattr(sys, "frozen", False):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def app_dir():
    """Folder next to the .exe (or this script) where the exe lives."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def data_dir():
    """Persistent, writable folder for the database, uploads, and barcodes.
    Lives next to the .exe so it survives app restarts and reinstalls."""
    path = os.path.join(app_dir(), "app_data")
    os.makedirs(path, exist_ok=True)
    return path


RES_DIR = resource_path()
DATA_DIR = data_dir()
INSTANCE_DIR = os.path.join(DATA_DIR, "instance")
STATIC_DIR = os.path.join(DATA_DIR, "static")
os.makedirs(INSTANCE_DIR, exist_ok=True)

# Make sure the bundled source (config.py, models.py, routes/, etc.) is importable.
if RES_DIR not in sys.path:
    sys.path.insert(0, RES_DIR)

# Copy the bundled static assets (css/js/images) into the persistent data folder.
#  - css / js / vendor (app code): refreshed whenever the bundled copy differs, so an
#    updated version of the app really shows its new look on a PC that already has an
#    older copy.
#  - everything else (saved barcodes, a logo the shop dropped into static/img, ...):
#    copied only if missing, so user-generated files are never overwritten.
_REFRESH_DIRS = {"css", "js", "vendor"}
bundled_static = os.path.join(RES_DIR, "static")
for root, _dirs, files in os.walk(bundled_static):
    rel = os.path.relpath(root, bundled_static)
    target_root = os.path.join(STATIC_DIR, rel) if rel != "." else STATIC_DIR
    os.makedirs(target_root, exist_ok=True)
    refresh = rel.split(os.sep)[0] in _REFRESH_DIRS
    for f in files:
        src = os.path.join(root, f)
        dst = os.path.join(target_root, f)
        if not os.path.exists(dst) or (refresh and not filecmp.cmp(src, dst, shallow=False)):
            shutil.copy2(src, dst)

# Point the database at the persistent data folder (config.py already
# supports this override via the DATABASE_URL environment variable).
os.environ.setdefault(
    "DATABASE_URL", "sqlite:///" + os.path.join(INSTANCE_DIR, "nls.db")
)

from app import create_app  # noqa: E402
from config import Config  # noqa: E402


def find_free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    flask_app = create_app(Config)
    # Route templates/static lookups to the right places: templates are
    # read-only bundled assets, static assets live in the persistent folder
    # (so uploaded barcodes/logo survive across runs).
    flask_app.template_folder = os.path.join(RES_DIR, "templates")
    flask_app.static_folder = STATIC_DIR
    flask_app.instance_path = INSTANCE_DIR
    os.makedirs(os.path.join(STATIC_DIR, "barcodes"), exist_ok=True)

    port = find_free_port()

    def run_server():
        flask_app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)

    server_thread = threading.Thread(target=run_server, daemon=True)
    server_thread.start()

    # Give Flask a moment to start before pointing the window at it.
    time.sleep(1.0)

    import webview

    webview.create_window(
        "National Livestock and Services Center",
        f"http://127.0.0.1:{port}/",
        width=1300,
        height=820,
        min_size=(1024, 640),
    )
    webview.start()


if __name__ == "__main__":
    main()
