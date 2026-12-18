@echo off
REM Run this on the customer PC if NLS-Shop.exe shows a plain/default icon.
REM It clears Windows' icon cache and restarts Explorer. Nothing is deleted from the app or its data.
echo Refreshing Windows icon cache...
taskkill /f /im explorer.exe >nul 2>&1
del /a /q "%localappdata%\IconCache.db" >nul 2>&1
del /a /f /q "%localappdata%\Microsoft\Windows\Explorer\iconcache*" >nul 2>&1
del /a /f /q "%localappdata%\Microsoft\Windows\Explorer\thumbcache*" >nul 2>&1
start explorer.exe
echo Done. If the icon is still plain, restart the PC once.
pause
