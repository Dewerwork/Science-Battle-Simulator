@echo off
rem Opens the Science Battle Simulator GUI. Needs Python 3.8+ from python.org (tkinter included).
cd /d "%~dp0"
where pyw >nul 2>nul && (start "" pyw -3 run_gui.pyw & exit /b)
where pythonw >nul 2>nul && (start "" pythonw run_gui.pyw & exit /b)
python run_gui.pyw
if errorlevel 1 pause
