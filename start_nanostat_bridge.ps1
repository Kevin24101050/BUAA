$Python = "C:\Users\Lenovo\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
$Bridge = "C:\Users\Lenovo\Documents\BUAA\nanostat_bridge.py"
$NanostatHost = "http://172.20.10.3"
$Esp32Host = "http://172.20.10.2"

Write-Host "Starting Nanostat -> ESP32 bridge" -ForegroundColor Cyan
Write-Host "Nanostat: $NanostatHost"
Write-Host "ESP32:    $Esp32Host"
Write-Host "Keep this window open while collecting. Press Ctrl+C to stop."
& $Python $Bridge --cli --push --nanostat-host $NanostatHost --esp32-push-base $Esp32Host --hz 15
