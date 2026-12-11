@echo off
cd /d "%~dp0"
where py >nul 2>&1
if %errorlevel%==0 (
  py agy_dashboard.py --serve --open
) else (
  python agy_dashboard.py --serve --open
)
