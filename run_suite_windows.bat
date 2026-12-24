@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto :nopython

echo Using:
%PY% --version
if exist venv\Scripts\python.exe goto :haveenv
echo Creating virtual environment ...
%PY% -m venv venv
if errorlevel 1 goto :venvfail
:haveenv
call venv\Scripts\activate.bat
echo Installing / checking required packages (internet is needed the first time) ...
python -m pip install -r requirements.txt
if errorlevel 1 goto :pipfail
echo.
python run_suite.py
if errorlevel 1 echo. & echo The workbench stopped with an error - please read the message above.
pause
exit /b 0

:nopython
echo Python was not found. Install Python 3.12 from python.org and tick "Add python.exe to PATH", then run this again.
pause
exit /b 1

:venvfail
echo Could not create the virtual environment ^(folder venv^). Delete the venv folder if it exists and try again.
pause
exit /b 1

:pipfail
echo.
echo Installing the packages failed - please read the message above.
pause
exit /b 1
