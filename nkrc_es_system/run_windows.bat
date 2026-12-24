@echo off
echo ============================================================
echo  NKRC Expenditure Sanction Generator - first-time setup
echo  (only needs to run fully the first time; safe to re-run)
echo ============================================================

IF NOT EXIST venv (
    echo Creating virtual environment...
    python -m venv venv
)

call venv\Scripts\activate.bat

echo Installing/checking required Python packages (offline after first install)...
pip install -r requirements.txt

echo.
echo ============================================================
echo  Starting the app. Open this in your browser:
echo     http://127.0.0.1:5000
echo  Press CTRL+C in this window to stop the app.
echo ============================================================
python app.py
pause
