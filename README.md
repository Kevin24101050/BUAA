# BUAA Biosignal Nanostat Bridge

This repository contains an ESP32/Arduino and Python bridge system for synchronized biosignal and electrochemical data collection.

The current system integrates:

- RT333 GSR/EDA data forwarded from Python to ESP32
- MAX30100 raw PPG IR/RED samples
- MPU6050 IMU attitude and six-axis motion data
- Nanostat electrochemical workstation data forwarded from Python to ESP32

Detailed protocol notes are in [docs/nanostat_integration_protocol.md](docs/nanostat_integration_protocol.md).

## Project Layout

- `heart_sensor_wifi_example/success_show_bmp_spo2_in_browser/success_show_bmp_spo2_in_browser.ino`  
  ESP32 Arduino firmware. It serves the web UI and exposes `/push_gsr`, `/push_echem`, `/data`, `/debug`, and `/export`.

- `heart_sensor_wifi_example/success_show_bmp_spo2_in_browser/index_html.h`  
  Embedded ESP32 web UI.

- `unified_biosignal_bridge.py`  
  Unified RT333 and electrochemical workstation bridge.

- `nanostat_bridge.py`  
  Standalone Nanostat-to-ESP32 bridge.

- `start_experiment.bat` and `start_bridge.bat`  
  Windows launchers for local data collection.

- `plot_lijiashu_ecg.py`  
  Helper script for plotting exported ECG data.

## Local Setup

Install Python dependencies:

```powershell
python -m pip install -r requirements.txt
```

Upload the Arduino firmware to the ESP32 after editing the local network settings near the top of the `.ino` file:

```cpp
const char* ssid = "ESP32_BioSignal";
const char* password = "CHANGE_ME_12345678";
const char* staSsid = "";
const char* staPassword = "";
const char* PC_BRIDGE_URL = "http://YOUR_PC_LAN_IP:8765";
```

Do not commit real WiFi names, WiFi passwords, device tokens, or private IP settings. Generated plots, CSV exports, backups, and local cache folders are intentionally ignored by Git.

## Basic Workflow

1. Put ESP32, Nanostat, and the computer on the same 2.4 GHz WiFi or phone hotspot.
2. Upload the ESP32 Arduino firmware.
3. Open the ESP32 web page.
4. Start the Python bridge with `start_experiment.bat` or `start_bridge.bat`.
5. Collect GSR, PPG, IMU, and Nanostat data from the ESP32 web page.
6. Export CSV data from the ESP32 web page when the experiment is complete.

## Repository Hygiene

The repository tracks source code, documentation, and launch scripts. It ignores:

- raw CSV exports
- generated PNG/SVG/PDF figures
- `.bak` backup snapshots
- Python bytecode and plotting caches
- local output folders
