#!/usr/bin/env python3
"""Unified RT333 + electrochemical workstation bridge for ESP32."""

from __future__ import annotations

import argparse
import asyncio
import csv
import importlib.util
import json
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, build_opener, ProxyHandler


DEFAULT_ESP32_BASE_URL = "http://192.168.137.2"
DEFAULT_ECHEM_WS_URL = "ws://192.168.137.3:81/"
DEFAULT_RT333_ADDRESS = "03:33:10:65:00:0C"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8765
DISCOVERY_PREFIXES = ("192.168.137.", "172.20.10.")

WRITE_UUID = "0000fff3-0000-1000-8000-00805f9b34fb"
READ_UUID = "0000fff4-0000-1000-8000-00805f9b34fb"

RT333_START_CMD = bytes.fromhex("AA 04 80 11 01 94 BB")
RT333_STOP_CMD = bytes.fromhex("AA 04 80 11 00 95 BB")

LOCAL_NO_PROXY_HOSTS = "192.168.137.1,192.168.137.2,192.168.137.3,172.20.10.2,172.20.10.3,localhost,127.0.0.1"


def disable_proxy_for_local_devices() -> None:
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        os.environ.pop(key, None)
    os.environ["NO_PROXY"] = LOCAL_NO_PROXY_HOSTS
    os.environ["no_proxy"] = LOCAL_NO_PROXY_HOSTS


disable_proxy_for_local_devices()

ECHEM_PARAM_COMMANDS = (
    {"change_cell_voltage_to": 100},
    {"change_num_readings_to_average_per_point_to": 1},
    {"change_lmpGain_to": 7},
    {"change_delay_between_points_ms_to": 100},
)
ECHEM_START_CMD = {"change_control_panel_is_active_to": True}
ECHEM_STOP_CMD = {"change_control_panel_is_active_to": False}
ECHEM_MODE_INFO = {
    "mode": "fixed_potential_realtime",
    "label": "Fixed potential realtime current",
    "cell_voltage_mV": 100,
    "readings_to_average_per_point": 1,
    "lmpGain": 7,
    "delay_between_points_ms": 100,
    "start_command": ECHEM_START_CMD,
    "stop_command": ECHEM_STOP_CMD,
}

NO_PROXY_OPENER = build_opener(ProxyHandler({}))
INSTALL_HINT = "python -m pip install bleak websocket-client"


def _missing(import_name: str) -> bool:
    return importlib.util.find_spec(import_name) is None


MISSING_PACKAGES: List[str] = []
if _missing("bleak"):
    MISSING_PACKAGES.append("bleak")
if _missing("websocket"):
    MISSING_PACKAGES.append("websocket-client")

if "bleak" not in MISSING_PACKAGES:
    from bleak import BleakClient  # type: ignore
else:
    BleakClient = None  # type: ignore

if "websocket-client" not in MISSING_PACKAGES:
    import websocket  # type: ignore
else:
    websocket = None  # type: ignore


def now_s() -> float:
    return time.time()


def normalize_base_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = "http://" + value
    return value.rstrip("/")


def fmt(value: Optional[float], digits: int = 9) -> str:
    if value is None:
        return ""
    return f"{float(value):.{digits}g}"


def http_get_no_proxy(url: str, timeout: float = 2.0) -> Tuple[int, str]:
    req = Request(
        url,
        headers={
            "User-Agent": "unified-biosignal-bridge/1.0",
            "Connection": "close",
        },
    )
    with NO_PROXY_OPENER.open(req, timeout=timeout) as response:
        body = response.read(2048).decode("utf-8", errors="replace")
        return int(response.getcode()), body


def esp32_get(base_url: str, path: str, params: Optional[Dict[str, Any]] = None, timeout: float = 1.2) -> str:
    base_url = normalize_base_url(base_url)
    if not base_url:
        raise RuntimeError("ESP32 base URL is empty")
    url = base_url + path
    if params:
        cleaned = {k: v for k, v in params.items() if v is not None and str(v) != ""}
        if cleaned:
            url += "?" + urlencode(cleaned)
    status, body = http_get_no_proxy(url, timeout=timeout)
    if status < 200 or status >= 300:
        raise RuntimeError(f"HTTP {status}: {body}")
    return body


def host_from_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if "://" not in value:
        value = "http://" + value
    return urlparse(value).hostname or ""


def discovery_prefixes(*urls: str) -> List[str]:
    prefixes: List[str] = []
    for url in urls:
        host = host_from_url(url)
        parts = host.split(".")
        if len(parts) == 4 and all(part.isdigit() for part in parts):
            prefix = ".".join(parts[:3]) + "."
            if prefix not in prefixes:
                prefixes.append(prefix)
    for prefix in DISCOVERY_PREFIXES:
        if prefix not in prefixes:
            prefixes.append(prefix)
    return prefixes


def tcp_port_open(host: str, port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def is_esp32_host(host: str, timeout: float = 0.45) -> bool:
    try:
        status, body = http_get_no_proxy(f"http://{host}/data", timeout=timeout)
    except Exception:
        return False
    return status == 200 and '"pcBridgeUrl"' in body and '"sensorOk"' in body


def is_echem_host(host: str, timeout: float = 0.45) -> bool:
    try:
        status, body = http_get_no_proxy(f"http://{host}/panel.html", timeout=timeout)
        marker = body.lower()
        if status == 200 and ("websckt" in marker or "lmp" in marker or "control" in marker):
            return True
    except Exception:
        pass
    return tcp_port_open(host, 81, timeout=timeout)


def scan_hosts(prefixes: List[str], tester: Any, skip_host: str = "") -> str:
    candidates: List[str] = []
    for prefix in prefixes:
        for i in range(2, 255):
            host = f"{prefix}{i}"
            if host != skip_host and host not in candidates:
                candidates.append(host)
    with ThreadPoolExecutor(max_workers=48) as executor:
        future_map = {executor.submit(tester, host): host for host in candidates}
        for future in as_completed(future_map):
            host = future_map[future]
            try:
                if future.result():
                    return host
            except Exception:
                continue
    return ""


def discover_esp32_base_url(preferred_url: str) -> str:
    preferred_url = normalize_base_url(preferred_url)
    preferred_host = host_from_url(preferred_url)
    if preferred_host and is_esp32_host(preferred_host):
        return preferred_url

    host = scan_hosts(discovery_prefixes(preferred_url), is_esp32_host)
    if host:
        return f"http://{host}"
    return preferred_url


def discover_echem_ws_url(preferred_ws_url: str, esp32_base_url: str) -> str:
    preferred_ws_url = (preferred_ws_url or "").strip()
    preferred_host = host_from_url(preferred_ws_url)
    if preferred_host and is_echem_host(preferred_host):
        return preferred_ws_url

    esp32_host = host_from_url(esp32_base_url)
    host = scan_hosts(discovery_prefixes(preferred_ws_url, esp32_base_url), is_echem_host, skip_host=esp32_host)
    if host:
        return f"ws://{host}:81/"
    return preferred_ws_url


@dataclass
class DeviceStatus:
    connected: bool = False
    collecting: bool = False
    latest_value: Any = None
    sample_count: int = 0
    last_error: str = ""
    last_update_pc_time_s: Optional[float] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "connected": self.connected,
            "collecting": self.collecting,
            "latest_value": self.latest_value,
            "sample_count": self.sample_count,
            "last_error": self.last_error,
            "last_update_pc_time_s": self.last_update_pc_time_s,
        }


@dataclass
class Rt333Sample:
    pc_time_s: float
    gsr_mv: float


@dataclass
class EchemSample:
    pc_time_s: float
    echem_time_s: Optional[float]
    current_uA: Optional[float]
    voltage_mV: Optional[float]
    adc_mV: Optional[float]


class CsvSessionWriter:
    def __init__(self, directory: str):
        self.directory = directory
        self._lock = threading.Lock()
        self._file = None
        self._writer: Optional[csv.writer] = None
        self.path = ""
        self.reset()

    def reset(self) -> None:
        with self._lock:
            if self._file:
                self._file.close()
            os.makedirs(self.directory, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.path = os.path.join(self.directory, f"biosignal_raw_events_{stamp}.csv")
            self._file = open(self.path, "w", newline="", encoding="utf-8")
            self._writer = csv.writer(self._file)
            self._writer.writerow(
                [
                    "pc_time_s",
                    "source",
                    "rt333_gsr_mv",
                    "echem_time_s",
                    "echem_current_uA",
                    "echem_voltage_mV",
                    "echem_adc_mV",
                ]
            )
            self._file.flush()

    def append_rt333(self, sample: Rt333Sample) -> None:
        with self._lock:
            if self._writer and self._file:
                self._writer.writerow([f"{sample.pc_time_s:.6f}", "rt333", f"{sample.gsr_mv:.6f}", "", "", "", ""])
                self._file.flush()

    def append_echem(self, sample: EchemSample) -> None:
        with self._lock:
            if self._writer and self._file:
                self._writer.writerow(
                    [
                        f"{sample.pc_time_s:.6f}",
                        "echem",
                        "",
                        fmt(sample.echem_time_s),
                        fmt(sample.current_uA),
                        fmt(sample.voltage_mV),
                        fmt(sample.adc_mV),
                    ]
                )
                self._file.flush()

    def close(self) -> None:
        with self._lock:
            if self._file:
                self._file.close()
            self._file = None
            self._writer = None


class DataStore:
    def __init__(self, output_dir: str):
        self._lock = threading.Lock()
        self.rt333: List[Rt333Sample] = []
        self.echem: List[EchemSample] = []
        self.writer = CsvSessionWriter(output_dir)

    def clear(self) -> None:
        with self._lock:
            self.rt333 = []
            self.echem = []
        self.writer.reset()

    def add_rt333(self, value_mv: float) -> Rt333Sample:
        sample = Rt333Sample(pc_time_s=now_s(), gsr_mv=float(value_mv))
        with self._lock:
            self.rt333.append(sample)
        self.writer.append_rt333(sample)
        return sample

    def add_echem(
        self,
        echem_time_s: Optional[float],
        current_uA: Optional[float],
        voltage_mV: Optional[float],
        adc_mV: Optional[float],
    ) -> EchemSample:
        sample = EchemSample(
            pc_time_s=now_s(),
            echem_time_s=echem_time_s,
            current_uA=current_uA,
            voltage_mV=voltage_mV,
            adc_mV=adc_mV,
        )
        with self._lock:
            self.echem.append(sample)
        self.writer.append_echem(sample)
        return sample

    def counts(self) -> Dict[str, int]:
        with self._lock:
            return {"rt333": len(self.rt333), "echem": len(self.echem)}

    def export_merged_csv(self) -> str:
        with self._lock:
            rt333 = list(self.rt333)
            echem = list(self.echem)

        events: List[Tuple[float, str, Any]] = []
        events.extend((s.pc_time_s, "rt333", s) for s in rt333)
        events.extend((s.pc_time_s, "echem", s) for s in echem)
        events.sort(key=lambda item: item[0])

        rows = [
            [
                "pc_time_s",
                "rt333_gsr_mv",
                "echem_time_s",
                "echem_current_uA",
                "echem_voltage_mV",
                "echem_adc_mV",
            ]
        ]
        latest_rt333: Optional[float] = None
        latest_echem_time: Optional[float] = None
        latest_current: Optional[float] = None
        latest_voltage: Optional[float] = None
        latest_adc: Optional[float] = None

        for event_time, source, sample in events:
            if source == "rt333":
                latest_rt333 = sample.gsr_mv
            else:
                latest_echem_time = sample.echem_time_s
                latest_current = sample.current_uA
                latest_voltage = sample.voltage_mV
                latest_adc = sample.adc_mV
            rows.append(
                [
                    f"{event_time:.6f}",
                    fmt(latest_rt333),
                    fmt(latest_echem_time),
                    fmt(latest_current),
                    fmt(latest_voltage),
                    fmt(latest_adc),
                ]
            )

        return "\r\n".join(",".join(row) for row in rows) + "\r\n"


class Rt333Parser:
    def __init__(self):
        self.rx_buff: List[int] = []

    def feed(self, chunk: bytes) -> List[float]:
        self.rx_buff.extend(chunk)
        data = self.rx_buff
        values: List[float] = []

        while len(data) > 6:
            check_byte = data[1] ^ data[2]
            if data[0] == 0xA5 and data[3] == check_byte:
                frame_len = data[1] + 3
                if frame_len > len(data):
                    break
                if data[frame_len - 1] == 0x5A:
                    values.extend(self._unpack_frame(bytes(data[:frame_len])))
                    del data[:frame_len]
                else:
                    data.pop(0)
            else:
                data.pop(0)

        self.rx_buff = data
        return values

    def _unpack_frame(self, frame: bytes) -> List[float]:
        if len(frame) < 7 or frame[2] != 0x11:
            return []
        data_num = int((frame[1] - 2) / 2)
        payload = frame[4 : 4 + data_num * 2]
        values: List[float] = []
        for i in range(0, len(payload) - 1, 2):
            raw = int.from_bytes(payload[i : i + 2], byteorder="little", signed=False)
            values.append(raw / 10.0)
        return values


class Rt333Controller:
    def __init__(self, address: str, esp32_base_url: str, store: DataStore):
        self.address = address
        self.esp32_base_url = esp32_base_url
        self.store = store
        self.status = DeviceStatus()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_push_time = 0.0
        self._latest_mv: Optional[float] = None

    def start(self) -> str:
        if BleakClient is None:
            self.status.last_error = f"Missing package bleak. Install with: {INSTALL_HINT}"
            return "rt333 missing dependency"
        with self._lock:
            if self._thread and self._thread.is_alive():
                self.status.collecting = True
                return "rt333 already running"
            self._stop_event.clear()
            self._thread = threading.Thread(target=self._thread_main, name="RT333Controller", daemon=True)
            self._thread.start()
            return "rt333 starting"

    def stop(self) -> str:
        self._stop_event.set()
        self.status.collecting = False
        return "rt333 stopping"

    def clear_status(self) -> None:
        self.status.latest_value = None
        self.status.sample_count = 0
        self.status.last_update_pc_time_s = None
        self._latest_mv = None

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:
            self.status.last_error = str(exc)
            self.status.connected = False
            self.status.collecting = False

    async def _run(self) -> None:
        parser = Rt333Parser()

        def notification_handler(sender: Any, data: bytearray) -> None:
            values_mv = parser.feed(bytes(data))
            if not values_mv:
                return
            for value_mv in values_mv:
                self._latest_mv = value_mv
                sample = self.store.add_rt333(value_mv)
                self.status.latest_value = round(value_mv, 6)
                self.status.sample_count += 1
                self.status.last_update_pc_time_s = sample.pc_time_s

        self.status.last_error = ""
        self.status.connected = False
        self.status.collecting = False

        client = BleakClient(self.address, timeout=20.0)  # type: ignore[operator]
        try:
            await client.connect()
            self.status.connected = bool(client.is_connected)
            await client.start_notify(READ_UUID, notification_handler)
            await client.write_gatt_char(WRITE_UUID, RT333_START_CMD, response=False)
            self.status.collecting = True

            while not self._stop_event.is_set():
                await asyncio.sleep(0.05)
                self._push_latest_if_due()

        finally:
            try:
                if client.is_connected:
                    await client.write_gatt_char(WRITE_UUID, RT333_STOP_CMD, response=False)
                    await asyncio.sleep(0.1)
                    await client.stop_notify(READ_UUID)
            except Exception as exc:
                self.status.last_error = f"RT333 stop warning: {exc}"
            try:
                if client.is_connected:
                    await client.disconnect()
            finally:
                self.status.connected = False
                self.status.collecting = False

    def _push_latest_if_due(self) -> None:
        if self._latest_mv is None:
            return
        now = time.monotonic()
        if now - self._last_push_time < 0.10:
            return
        self._last_push_time = now
        try:
            esp32_get(self.esp32_base_url, "/push_gsr", {"v": f"{self._latest_mv:.6f}"}, timeout=0.8)
        except Exception as exc:
            self.status.last_error = f"push_gsr failed: {exc}"


class EchemController:
    def __init__(self, ws_url: str, esp32_base_url: str, store: DataStore):
        self.ws_url = ws_url
        self.esp32_base_url = esp32_base_url
        self.store = store
        self.status = DeviceStatus()
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._startup_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ws = None

    def start(self) -> str:
        if websocket is None:
            self.status.last_error = f"Missing package websocket-client. Install with: {INSTALL_HINT}"
            return "echem missing dependency"

        with self._lock:
            if self._thread and self._thread.is_alive():
                if self.status.collecting:
                    return "echem already running"
                if not self._startup_event.is_set():
                    # A previous start request is still in the connection phase.
                    pass
                elif self.status.last_error:
                    return f"echem failed: {self.status.last_error}"
                else:
                    return "echem connected, waiting for readings"
            else:
                self._stop_event.clear()
                self._startup_event.clear()
                self.status.last_error = ""
                self.status.connected = False
                self.status.collecting = False
                self._thread = threading.Thread(target=self._run, name="EchemController", daemon=True)
                self._thread.start()

        if self._startup_event.wait(timeout=6.5):
            if self.status.collecting:
                return "echem running"
            return f"echem failed: {self.status.last_error or 'not collecting'}"

        self.status.last_error = "electrochemical websocket startup timeout"
        return "echem failed: electrochemical websocket startup timeout"

    def stop(self) -> str:
        self.status.collecting = False
        sent = False
        errors: List[str] = []

        try:
            if self._ws:
                for _ in range(3):
                    self._send_json(ECHEM_STOP_CMD)
                    sent = True
                    time.sleep(0.10)
                time.sleep(0.75)
        except Exception as exc:
            errors.append(str(exc))

        try:
            self._send_stop_via_new_connection()
            sent = True
        except Exception as exc:
            if not sent:
                errors.append(str(exc))

        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=2.0)

        self.status.collecting = False
        if self._ws is None:
            self.status.connected = False

        if sent:
            self.status.last_error = ""
            return "echem stopped"
        self.status.last_error = "echem stop warning: " + "; ".join(errors)
        return self.status.last_error

    def clear_status(self) -> None:
        self.status.latest_value = None
        self.status.sample_count = 0
        self.status.last_update_pc_time_s = None

    def _run(self) -> None:
        self.status.last_error = ""
        self.status.connected = False
        self.status.collecting = False
        try:
            disable_proxy_for_local_devices()
            self._ws = websocket.create_connection(
                self.ws_url,
                timeout=5,
                http_proxy_host=None,
                http_proxy_port=None,
                proxy_type=None,
            )  # type: ignore[union-attr]
            self._ws.settimeout(1.0)
            self.status.connected = True

            for command in ECHEM_PARAM_COMMANDS:
                self._send_json(command)
                time.sleep(0.05)
            self._send_json(ECHEM_START_CMD)
            self.status.collecting = True
            self._startup_event.set()

            while not self._stop_event.is_set():
                try:
                    message = self._ws.recv()
                except Exception as exc:
                    if self._stop_event.is_set():
                        break
                    if exc.__class__.__name__.lower().endswith("timeout"):
                        continue
                    raise
                if message:
                    self._handle_message(message)

        except Exception as exc:
            self.status.last_error = str(exc)
        finally:
            self._startup_event.set()
            try:
                if self._ws:
                    self._send_json(ECHEM_STOP_CMD)
                    self._ws.close()
            except Exception as exc:
                if not self.status.last_error:
                    self.status.last_error = f"echem close warning: {exc}"
            self._ws = None
            self.status.connected = False
            self.status.collecting = False

    def _send_json(self, obj: Dict[str, Any]) -> None:
        if not self._ws:
            raise RuntimeError("electrochemical websocket is not connected")
        self._ws.send(json.dumps(obj, separators=(",", ":")))

    def _send_stop_via_new_connection(self) -> None:
        if websocket is None:
            raise RuntimeError("websocket-client is not available")
        disable_proxy_for_local_devices()
        ws = websocket.create_connection(
            self.ws_url,
            timeout=3,
            http_proxy_host=None,
            http_proxy_port=None,
            proxy_type=None,
        )
        try:
            ws.settimeout(0.5)
            for _ in range(3):
                ws.send(json.dumps(ECHEM_STOP_CMD, separators=(",", ":")))
                time.sleep(0.10)
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                try:
                    message = ws.recv()
                except Exception:
                    continue
                try:
                    data = json.loads(str(message))
                except json.JSONDecodeError:
                    continue
                if data.get("is_sweeping") is False:
                    return
        finally:
            ws.close()

    def _handle_message(self, message: Any) -> None:
        if isinstance(message, bytes):
            message = message.decode("utf-8", errors="replace")
        try:
            data = json.loads(str(message))
        except json.JSONDecodeError:
            self.status.last_error = f"non-json echem message: {str(message)[:80]}"
            return

        current_uA = self._to_float(data.get("amps"))
        voltage_mV = self._to_float(data.get("volts"))
        echem_time_ms = self._to_float(data.get("time"))
        adc_mV = self._to_float(data.get("analog_read_avg_mV"))
        echem_time_s = None if echem_time_ms is None else echem_time_ms / 1000.0

        if current_uA is None and voltage_mV is None and adc_mV is None:
            return

        sample = self.store.add_echem(echem_time_s, current_uA, voltage_mV, adc_mV)
        self.status.latest_value = {
            "current_uA": current_uA,
            "voltage_mV": voltage_mV,
            "echem_time_s": echem_time_s,
            "adc_mV": adc_mV,
            "analog_read_avg_bits": self._to_float(data.get("analog_read_avg_bits")),
        }
        self.status.sample_count += 1
        self.status.last_update_pc_time_s = sample.pc_time_s
        self._push_echem(sample)

    def _push_echem(self, sample: EchemSample) -> None:
        params = {
            "t": fmt(sample.echem_time_s),
            "i": fmt(sample.current_uA),
            "v": fmt(sample.voltage_mV),
            "adc": fmt(sample.adc_mV),
        }
        try:
            esp32_get(self.esp32_base_url, "/push_echem", params, timeout=0.8)
        except Exception as exc:
            self.status.last_error = f"push_echem failed: {exc}"

    @staticmethod
    def _to_float(value: Any) -> Optional[float]:
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

class BridgeManager:
    def __init__(self, args: argparse.Namespace):
        self.discovery_enabled = bool(args.discovery)
        self.esp32_base_url = normalize_base_url(args.esp32)
        self.echem_ws_url = args.echem_ws
        self.rt333_address = args.rt333_address
        self.store = DataStore(args.output_dir)

        if self.discovery_enabled:
            self._discover_urls()

        self.rt333 = Rt333Controller(self.rt333_address, self.esp32_base_url, self.store)
        self.echem = EchemController(self.echem_ws_url, self.esp32_base_url, self.store)
        self.started_at = now_s()

    def _discover_urls(self) -> None:
        old_esp32 = self.esp32_base_url
        old_echem = self.echem_ws_url
        self.esp32_base_url = discover_esp32_base_url(self.esp32_base_url)
        self.echem_ws_url = discover_echem_ws_url(self.echem_ws_url, self.esp32_base_url)
        if self.esp32_base_url != old_esp32:
            print(f"Discovered ESP32: {self.esp32_base_url}")
        if self.echem_ws_url != old_echem:
            print(f"Discovered Echem WS: {self.echem_ws_url}")

    def refresh_discovery(self) -> None:
        if not self.discovery_enabled:
            return
        self._discover_urls()
        self.rt333.esp32_base_url = self.esp32_base_url
        self.echem.esp32_base_url = self.esp32_base_url
        self.echem.ws_url = self.echem_ws_url

    def start_all(self) -> Dict[str, Any]:
        self.refresh_discovery()
        return {
            "board": self._board_command("/start"),
            "rt333": self.rt333.start(),
            "echem": self.echem.start(),
        }

    def stop_all(self) -> Dict[str, Any]:
        return {
            "rt333": self.rt333.stop(),
            "echem": self.echem.stop(),
            "board": self._board_command("/pause"),
        }

    def clear_all(self) -> Dict[str, Any]:
        self.store.clear()
        self.rt333.clear_status()
        self.echem.clear_status()
        return {"board": self._board_command("/clear"), "raw_csv_path": self.store.writer.path}

    def start_echem(self) -> str:
        self.refresh_discovery()
        return self.echem.start()

    def status_all(self) -> Dict[str, Any]:
        return {
            "bridge": {
                "started_at_pc_time_s": self.started_at,
                "pc_time_s": now_s(),
                "esp32_base_url": self.esp32_base_url,
                "echem_ws_url": self.echem_ws_url,
                "discovery_enabled": self.discovery_enabled,
                "echem_mode": ECHEM_MODE_INFO,
                "rt333_address": self.rt333_address,
                "raw_csv_path": self.store.writer.path,
                "missing_packages": MISSING_PACKAGES,
                "install_hint": INSTALL_HINT if MISSING_PACKAGES else "",
            },
            "rt333": self.rt333.status.as_dict(),
            "echem": self.echem.status.as_dict(),
            "counts": self.store.counts(),
        }

    def _board_command(self, path: str) -> Dict[str, Any]:
        try:
            body = esp32_get(self.esp32_base_url, path, timeout=1.0)
            return {"ok": True, "body": body.strip()}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


ROUTES = [
    "/status_all",
    "/start_all",
    "/stop_all",
    "/clear_all",
    "/export_all_csv",
    "/start_rt333",
    "/stop_rt333",
    "/start_echem",
    "/stop_echem",
]


class BridgeHttpHandler(BaseHTTPRequestHandler):
    manager: BridgeManager

    def log_message(self, fmt_text: str, *args: Any) -> None:
        print(f"[http] {self.address_string()} - {fmt_text % args}")

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        try:
            if path == "/":
                self._send_json({"ok": True, "routes": ROUTES})
            elif path == "/status_all":
                self._send_json(self.manager.status_all())
            elif path == "/start_all":
                self._send_json({"ok": True, "result": self.manager.start_all(), "status": self.manager.status_all()})
            elif path == "/stop_all":
                self._send_json({"ok": True, "result": self.manager.stop_all(), "status": self.manager.status_all()})
            elif path == "/clear_all":
                self._send_json({"ok": True, "result": self.manager.clear_all(), "status": self.manager.status_all()})
            elif path == "/export_all_csv":
                self._send_csv(self.manager.store.export_merged_csv())
            elif path == "/start_rt333":
                self._send_json({"ok": True, "result": self.manager.rt333.start(), "status": self.manager.status_all()})
            elif path == "/stop_rt333":
                self._send_json({"ok": True, "result": self.manager.rt333.stop(), "status": self.manager.status_all()})
            elif path == "/start_echem":
                self._send_json({"ok": True, "result": self.manager.start_echem(), "status": self.manager.status_all()})
            elif path == "/stop_echem":
                self._send_json({"ok": True, "result": self.manager.echem.stop(), "status": self.manager.status_all()})
            elif path == "/config":
                self._apply_config(parse_qs(parsed.query))
                self._send_json({"ok": True, "status": self.manager.status_all()})
            else:
                self._send_json({"ok": False, "error": f"unknown route {path}", "routes": ROUTES}, status=404)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=500)

    def _apply_config(self, qs: Dict[str, List[str]]) -> None:
        if "esp32" in qs:
            self.manager.esp32_base_url = normalize_base_url(qs["esp32"][0])
            self.manager.rt333.esp32_base_url = self.manager.esp32_base_url
            self.manager.echem.esp32_base_url = self.manager.esp32_base_url
        if "echem_ws" in qs:
            self.manager.echem_ws_url = qs["echem_ws"][0]
            self.manager.echem.ws_url = self.manager.echem_ws_url

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def _send_json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_csv(self, text: str) -> None:
        body = text.encode("utf-8")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f"attachment; filename=\"biosignal_merged_{stamp}.csv\"")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def make_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified RT333 + electrochemical ESP32 bridge")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--esp32", default=DEFAULT_ESP32_BASE_URL)
    parser.add_argument("--echem-ws", default=DEFAULT_ECHEM_WS_URL)
    parser.add_argument("--rt333-address", default=DEFAULT_RT333_ADDRESS)
    parser.add_argument(
        "--no-discovery",
        dest="discovery",
        action="store_false",
        help="Disable LAN scanning and use the configured ESP32/echem addresses exactly.",
    )
    parser.set_defaults(discovery=True)
    parser.add_argument(
        "--output-dir",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "biosignal_csv"),
    )
    return parser


def main() -> int:
    args = make_parser().parse_args()
    print("Unified biosignal bridge starting")
    print(f"HTTP API:  http://{args.host}:{args.port}")
    print(f"Requested ESP32:    {normalize_base_url(args.esp32)}")
    print(f"Requested Echem WS: {args.echem_ws}")
    print(f"RT333 BLE: {args.rt333_address}")
    if MISSING_PACKAGES:
        print("Missing Python packages:", ", ".join(MISSING_PACKAGES))
        print("Install command:", INSTALL_HINT)

    manager = BridgeManager(args)
    print(f"Using ESP32:     {manager.esp32_base_url}")
    print(f"Using Echem WS:  {manager.echem_ws_url}")
    BridgeHttpHandler.manager = manager
    server = ThreadingHTTPServer((args.host, args.port), BridgeHttpHandler)

    try:
        print("Routes:")
        for route in ROUTES:
            print(f"  http://127.0.0.1:{args.port}{route}")
        print("Keep this window open. Press Ctrl+C to stop.")
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopping bridge...")
    finally:
        manager.stop_all()
        server.server_close()
        manager.store.writer.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
