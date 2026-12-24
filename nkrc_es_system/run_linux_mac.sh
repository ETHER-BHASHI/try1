#!/bin/bash
set -e
echo "============================================================"
echo " NKRC Expenditure Sanction Generator - first-time setup"
echo " (only needs to run fully the first time; safe to re-run)"
echo "============================================================"

if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

source venv/bin/activate

echo "Installing/checking required Python packages (offline after first install)..."
pip install -r requirements.txt

echo ""
echo "============================================================"
echo " Starting the app. Open this in your browser:"
echo "    http://127.0.0.1:5000"
echo " Press CTRL+C in this terminal to stop the app."
echo "============================================================"
python3 app.py
