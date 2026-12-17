@echo off
pushd "%~dp0" || exit /b 1
where py >nul 2>nul
if errorlevel 1 (
  python -I install.py
) else (
  py -3 -I install.py
)
if errorlevel 1 echo Install failed. Check Python 3.10+ and the message above.
popd
pause
