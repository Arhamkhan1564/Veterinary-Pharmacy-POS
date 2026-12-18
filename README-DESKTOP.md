# Windows desktop installation

The Windows launcher starts Flask on a free loopback port and opens a native pywebview window. The development server and desktop launcher use different database paths by default.

## Build on a Windows PC

1. Install Python 3.11 or 3.12 with the Python executable on your PATH. Use a clean checkout with no shop files under `static/`. The build bundles the entire static folder.
2. Run `build.bat` from the repository root. It recreates `build/` and `dist/`, prepares a build environment and packages the templates, frontend assets and icon.
3. Check for `dist\NLS-Shop.exe`. Copy the executable to a writable installation folder outside `dist/`. Keep live settings and data out of the build directory.
4. For a **new installation**, run `python setup_pos.py` from a clean checkout. Store the activation code privately. Place the generated `.pos-settings.json` next to the executable using a secure transfer, or configure `POS_SETTINGS_FILE` with the absolute path to a private copy. Limit file access to authorized operators.
5. Launch the executable. On the activation screen select the person icon next to the developer name and enter the activation code. Confirm that the dashboard opens, then close and reopen the app to verify persistence.

Keep a separate settings file for each independent installation. The executable alone has no private credentials. For a local source launch, run `python desktop_app.py` after installing `requirements.txt` and configuring settings beside the script.

## Backups and upgrades

- Close the app. Back up the complete `app_data/` directory and private settings together. Retain the activation code separately.
- The SQLite database normally lives in `app_data/instance/nls.db`. Desktop barcodes and custom branding are under `app_data/static/`. A `DATABASE_URL` environment override can change the database location.
- Preserve the existing signing key when upgrading. Changing it can cause existing license records to fail verification. For an older build with embedded keys, follow the migration instructions in the main README before launching.
- Replace the executable only after confirming your backup. The launcher refreshes bundled CSS, JavaScript and vendor files while preserving client images and barcodes.
- Verify one existing invoice, the stock count and the counter balance before taking new sales.

## Troubleshooting

If the app closes immediately, check the private settings location and launch the Python version from a console to read errors. If the desktop icon is stale, try a fresh shortcut first. The optional `fix-icon-cache.bat` restarts Explorer and clears icon and thumbnail caches, so close other work before running it.
