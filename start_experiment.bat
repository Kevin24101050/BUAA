@echo off
setlocal

set "PYTHON=C:\Users\Lenovo\AppData\Local\Microsoft\WindowsApps\python3.11.exe"
set "DEFAULT_PROJECT_DIR=C:\biosignal_bridge"
set "BRIDGE=unified_biosignal_bridge.py"
set "ESP32_URL=http://192.168.137.2/"
set "BRIDGE_STATUS_URL=http://127.0.0.1:8765/status_all"

set "PROJECT_DIR=%~dp0"
if exist "%PROJECT_DIR%%BRIDGE%" goto project_dir_ready
set "PROJECT_DIR=%DEFAULT_PROJECT_DIR%\"

:project_dir_ready
if not exist "%PROJECT_DIR%%BRIDGE%" (
  echo Cannot find %BRIDGE% in:
  echo %PROJECT_DIR%
  echo.
  echo Please keep this launcher in the bridge folder, or check DEFAULT_PROJECT_DIR.
  pause
  exit /b 1
)

cd /d "%PROJECT_DIR%"
if errorlevel 1 (
  echo Failed to enter project directory:
  echo %PROJECT_DIR%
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

echo Checking whether the bridge is already running...
"%PYTHON%" -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1',8765))==0 else 1)"
if errorlevel 1 (
  echo Starting unified biosignal bridge in a new window...
  start "Unified Biosignal Bridge" cmd /k ""%PYTHON%" "%PROJECT_DIR%%BRIDGE%""
  ping -n 4 127.0.0.1 >nul
) else (
  echo Bridge is already running on port 8765.
)

echo Opening ESP32 web page...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process '%ESP32_URL%'" >nul 2>nul
if errorlevel 1 (
  explorer "%ESP32_URL%"
)

echo.
echo Ready.
echo Keep the "Unified Biosignal Bridge" window open while collecting data.
echo Use the ESP32 web page Start All / Stop All / Export CSV buttons.
ping -n 6 127.0.0.1 >nul

endlocal
