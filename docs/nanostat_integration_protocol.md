# Nanostat 集成协议

## 1. 系统目标

本协议用于把 Nanostat 微型电化学工作站接入现有多传感器系统，使电化学数据可以和 GSR、PPG、IMU 数据在 ESP32 网页中统一显示、记录和导出。

系统不改硬件线路。Nanostat 数据由电脑端 Python 读取，再通过 HTTP 推送给 ESP32。

## 2. 系统组成

### ESP32 / Arduino 端

ESP32 负责：

- 运行 WebServer 网页
- 采集 MAX30100 PPG 原始 IR/RED
- 采集 MPU6050 IMU Pitch、Roll、ACC、GYRO
- 接收 Python 推送的 RT333 GSR
- 接收 Python 推送的 Nanostat 电化学数据
- 在网页中绘图、显示状态、导出 CSV

主要接口：

```text
/
/data
/push_gsr?v=xxx
/push_echem?value=xxx&current=yyy&voltage=zzz
/start
/pause
/clear
/export
/debug
```

### Python 端

Python 负责：

- 读取或桥接外部设备数据
- 将 RT333 GSR 推送到 ESP32 `/push_gsr`
- 将 Nanostat 数据推送到 ESP32 `/push_echem`
- 不阻塞 ESP32，也不要求 ESP32 直接访问 USB 或 Nanostat

本次新增文件：

```text
nanostat_bridge.py
start_nanostat_bridge.ps1
```

### Nanostat 端

Nanostat 是 WiFi 网页设备。当前已确认：

- 网页入口：`http://<nanostat_ip>/`
- WebSocket：`ws://<nanostat_ip>:81/`
- 最近一次扫描数据文件：`http://<nanostat_ip>/downloadfile`

`/downloadfile` 数据格式示例：

```text
BurkeLab Nanostat Rev 3.5 Sweep
Index   Current_Amps   Voltage_V   Time_ms
0       -1.9743326902   0.0000000000  0
1       -1.8862974644   0.0050000000  42
```

Python 解析其中：

- `Current_Amps` -> `current` 和 `value`
- `Voltage_V` -> `voltage`
- `Time_ms` -> `time`

## 3. 网络协议

推荐让三台设备进入同一个 2.4GHz 网络或手机热点：

```text
电脑 <-> 手机热点/路由器 <-> ESP32
                         <-> Nanostat
```

调试时使用过的地址示例：

```text
ESP32:    http://172.20.10.2
Nanostat: http://172.20.10.3
Computer: 172.20.10.5
```

这些 IP 由热点动态分配，换环境后可能变化。

ESP32 同时支持：

- AP 模式：默认提供 `ESP32_BioSignal` 热点和 `192.168.4.1`
- STA 模式：连接手机热点/路由器，获得同网段 IP

Arduino 中使用：

```cpp
WiFi.mode(WIFI_AP_STA);
```

## 4. ESP32 新增电化学接口

### `/push_echem`

支持以下形式：

```text
/push_echem?value=xxx
/push_echem?current=xxx
/push_echem?voltage=xxx&current=yyy
/push_echem?value=xxx&voltage=yyy&current=zzz
```

成功返回：

```text
ok
```

### `/data` 新增字段

```json
{
  "echemValue": 1.234,
  "echemCurrent": 7.89,
  "echemVoltage": 0.56,
  "echemAge": 123,
  "echemCount": 10
}
```

### `/debug` 新增信息

- 最新 echem value
- 最新 echem current
- 最新 echem voltage
- echem sample count
- echem age
- WiFi AP IP
- WiFi STA IP

## 5. ESP32 网页新增功能

ESP32 网页新增 `Nanostat Control` 区域：

- 内嵌 Nanostat 网页 iframe
- 快捷切换：Scan / Panel / Download
- 快捷按钮：CV / NPV / DPV / SWV / CA / DC / IV
- `Pull Latest`：读取 Nanostat `/downloadfile` 最后一行并推入 ESP32

ESP32 网页新增 `Electrochemical / Nanostat` 区域：

- value
- current
- voltage
- age
- sample count
- 实时曲线

## 6. Python 桥接协议

启动脚本：

```powershell
powershell -ExecutionPolicy Bypass -File "C:\Users\Lenovo\Documents\BUAA\start_nanostat_bridge.ps1"
```

等价长命令：

```powershell
& "C:\Users\Lenovo\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" "C:\Users\Lenovo\Documents\BUAA\nanostat_bridge.py" --cli --push --nanostat-host http://172.20.10.3 --esp32-push-base http://172.20.10.2 --hz 15
```

桥接逻辑：

1. 优先连接 Nanostat WebSocket：

```text
ws://<nanostat_ip>:81/
```

2. 如果 WebSocket 暂时没有实时点，则回退读取：

```text
http://<nanostat_ip>/downloadfile
```

3. 将最新电化学值推送到：

```text
http://<esp32_ip>/push_echem?value=...&current=...&voltage=...
```

4. 默认推送频率限制约 15 Hz。

## 7. CSV 导出

ESP32 板端导出 CSV 表头：

```text
Time(ms),GSR,EchemValue,EchemCurrent,EchemVoltage,IR,RED,Pitch,Roll,ACC_X,ACC_Y,ACC_Z,GYRO_X,GYRO_Y,GYRO_Z
```

如果没有 Nanostat 数据，电化学字段为空。桥接运行后，每个 ESP32 日志采样点会记录当时最新的 Nanostat 值。

## 8. 日常操作流程

1. 打开手机热点或 2.4GHz 路由器。
2. 给 ESP32 和 Nanostat 上电。
3. 确认电脑进入同一网络。
4. 打开 ESP32 网页：

```text
http://<esp32_ip>
```

5. 运行桥接脚本。
6. 在 ESP32 网页点击 `Start`。
7. 在 ESP32 网页的 `Nanostat Control` 区域启动 Nanostat 扫描。
8. 观察 GSR、PPG、IMU、Nanostat 数据。
9. 结束后点击 ESP32 网页 `Export CSV from board`。

## 9. 调试方法

### 测试 ESP32 电化学接收

```text
http://<esp32_ip>/push_echem?value=1.234&voltage=0.56&current=7.89
```

预期返回：

```text
ok
```

### 查看 ESP32 状态

```text
http://<esp32_ip>/data
http://<esp32_ip>/debug
```

重点字段：

```text
sensorOk
imuOk
echemValue
echemCurrent
echemVoltage
echemCount
```

### 查看 Nanostat

```text
http://<nanostat_ip>/
http://<nanostat_ip>/downloadfile
```

### PPG 变直线时

检查：

```text
/data -> sensorOk 是否为 true
/data -> ir/red 是否变化
```

如果 `sensorOk=false`，通常是 MAX30100 初始化失败或 I2C 问题。

### Nanostat 值重复时

如果 PowerShell 显示：

```text
websocket waiting; using /downloadfile fallback
```

说明 Nanostat 当前没有发送实时 WebSocket 点，桥接正在使用最近一次 `/downloadfile` 数据。开始新的扫描后，数据会更新。

## 10. 安全与发布注意事项

公开 GitHub 前建议：

- 不提交真实 WiFi 密码
- 将 Arduino 中的热点配置改成占位符
- 不提交 `__pycache__`
- 不提交临时导出的大文件，除非它们是论文或文档所需结果

示例占位符：

```cpp
const char* staSsid = "YOUR_WIFI_SSID";
const char* staPassword = "YOUR_WIFI_PASSWORD";
```
