@echo off
"%~dp0.venv\Scripts\python.exe" -I "%~dp0card_audit\card_writeback_service.py" --root "%~dp0." --usgs "%~dp0usgs_splib07" --report-dir "%~dp0reports" --open-browser
