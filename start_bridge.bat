@echo off
setlocal

set "PYTHON=C:\Users\Lenovo\AppData\Local\Microsoft\WindowsApps\python3.11.exe"
set "PROJECT_DIR=%~dp0"
set "BRIDGE=unified_biosignal_bridge.py"

cd /d "%PROJECT_DIR%"
if errorlevel 1 (
  echo Failed to enter project directory:
  echo %PROJECT_DIR%
  pause
  exit /b 1
)

if not exist "%BRIDGE%" (
  echo Cannot find %BRIDGE% in:
  echo %CD%
  echo Please put start_bridge.bat and unified_biosignal_bridge.py in the same folder.
  pause
  exit /b 1
)

echo Checking Python packages...
"%PYTHON%" -c "import importlib.util,sys; missing=[p for p,m in [('bleak','bleak'),('websocket-client','websocket')] if importlib.util.find_spec(m) is None]; print('Missing packages: '+', '.join(missing) if missing else 'All required packages are installed.'); sys.exit(1 if missing else 0)"
if errorlevel 1 (
  echo.
  echo Please install missing packages with:
  echo "%PYTHON%" -m pip install bleak websocket-client
  echo.
  pause
  exit /b 1
)

echo.
echo Starting unified biosignal bridge...
echo Project: %CD%
echo Python:  %PYTHON%
echo.
"%PYTHON%" "%BRIDGE%"

echo.
echo Bridge stopped.
pause