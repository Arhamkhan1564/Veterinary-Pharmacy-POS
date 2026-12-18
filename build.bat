@echo off
setlocal

echo ============================================
echo  Building NLS Desktop App (Windows .exe)
echo ============================================

REM 0) Remove old build output so PyInstaller can never reuse a stale/cached icon
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist NLS-Shop.spec del /q NLS-Shop.spec

REM 1) Create a clean virtual environment
python -m venv build_env
call build_env\Scripts\activate.bat

REM 2) Install dependencies
pip install --upgrade pip
pip install -r requirements.txt
pip install pywebview pyinstaller

REM 3) Build a single-file, windowed .exe
REM    --add-data bundles templates/static as read-only resources inside the exe
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name "NLS-Shop" ^
  --icon "%~dp0assets\nls_vet_icon.ico" ^
  --add-data "templates;templates" ^
  --add-data "static;static" ^
  --hidden-import=flask_login ^
  --hidden-import=flask_mail ^
  --hidden-import=flask_wtf ^
  --hidden-import=flask_sqlalchemy ^
  --hidden-import=engineio.async_drivers.threading ^
  --collect-all barcode ^
  --collect-all qrcode ^
  --collect-all reportlab ^
  desktop_app.py

echo.
echo ============================================
echo  Done! Your app is at: dist\NLS-Shop.exe
echo  Copy that single file and send it to your client.
echo ============================================
pause
