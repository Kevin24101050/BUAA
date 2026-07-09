#!/usr/bin/env python3
"""Nanostat to ESP32 bridge.

This file is intentionally standalone so it can be merged into the existing
RT333/PyQt program later without changing that program's serial reader.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import json
import re
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlencode, urlparse
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import URLError, HTTPError

NO_PROXY_OPENER = build_opener(ProxyHandler({}))

COMMON_PATHS = (
    "/",
    "/data",
    "/api/data",
    "/api/status",
    "/status",
    "/measure",
    "/stream",
    "/ws",
    "/socket",
    "/export",
    "/downloadfile",
)


def normalize_base_url(host: str) -> str:
    host = (host or "").strip()
    if not host:
        return ""
    if not host.startswith(("http://", "https://")):
        host = "http://" + host
    return host.rstrip("/")


def to_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.search(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", value)
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return None
    return None


def flatten_json(obj: Any, prefix: str = "") -> Iterable[Tuple[str, Any]]:
    if isinstance(obj, dict):
        for key, value in obj.items():
            full = f"{prefix}.{key}" if prefix else str(key)
            yield from flatten_json(value, full)
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            full = f"{prefix}.{index}" if prefix else str(index)
            yield from flatten_json(value, full)
    else:
        yield prefix, obj


def parse_nanostat_download_text(text: str, source_url: str = "") -> Optional[NanostatReading]:
    latest: Optional[NanostatReading] = None
    for line in text.splitlines():
        parts = line.strip().split()
        if len(parts) < 4 or not parts[0].isdigit():
            continue
        current = to_float(parts[1])
        voltage = to_float(parts[2])
        timestamp = to_float(parts[3])
        if current is None and voltage is None:
            continue
        latest = NanostatReading(
            value=current,
            current=current,
            voltage=voltage,
            timestamp=timestamp,
            source_url=source_url,
            raw=line.strip(),
        )
    return latest


def make_ws_url(base_url: str) -> str:
    parsed = urlparse(base_url)
    host = parsed.hostname or base_url.replace("http://", "").replace("https://", "").strip("/")
    return f"ws://{host}:81/"


class SimpleWebSocket:
    def __init__(self, ws_url: str, timeout: float = 2.0):
        self.ws_url = ws_url
        self.timeout = timeout
        self.sock: Optional[socket.socket] = None

    def connect(self) -> None:
        parsed = urlparse(self.ws_url)
        host = parsed.hostname or ""
        port = parsed.port or 81
        path = parsed.path or "/"
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        sock = socket.create_connection((host, port), timeout=self.timeout)
        sock.settimeout(self.timeout)
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = sock.recv(1024)
            if not chunk:
                break
            resp += chunk
        if b" 101 " not in resp.split(b"\r\n", 1)[0]:
            sock.close()
            raise ConnectionError(resp.decode("utf-8", errors="replace")[:200])
        self.sock = sock

    def close(self) -> None:
        if self.sock:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def recv_message(self) -> Tuple[int, bytes]:
        if not self.sock:
            raise ConnectionError("websocket is not connected")
        header = self._recv_exact(2)
        b1, b2 = header[0], header[1]
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if masked else b""
        payload = self._recv_exact(length) if length else b""
        if masked:
            payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        if opcode == 8:
            raise ConnectionError("websocket closed")
        return opcode, payload

    def _recv_exact(self, size: int) -> bytes:
        data = b""
        while len(data) < size:
            chunk = self.sock.recv(size - len(data))  # type: ignore[union-attr]
            if not chunk:
                raise ConnectionError("socket closed")
            data += chunk
        return data


@dataclass
class NanostatReading:
    value: Optional[float] = None
    current: Optional[float] = None
    voltage: Optional[float] = None
    timestamp: Optional[float] = None
    source_url: str = ""
    raw: Any = None


@dataclass
class ProbeResult:
    path: str
    url: str
    ok: bool
    status_code: Optional[int] = None
    content_type: str = ""
    is_json: bool = False
    reading: NanostatReading = field(default_factory=NanostatReading)
    message: str = ""


class NanostatClient:
    def __init__(self, nanostat_host: str, timeout: float = 1.5, poll_interval: float = 0.075):
        self.nanostat_host = normalize_base_url(nanostat_host)
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.status = "idle"
        self.latest_value: Optional[float] = None
        self.latest_voltage: Optional[float] = None
        self.latest_current: Optional[float] = None
        self.latest_time: Optional[float] = None
        self.detected_url: str = ""
        self.probe_results: List[ProbeResult] = []
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._ws: Optional[SimpleWebSocket] = None
        self._binary_stage = 0
        self._binary_current: List[float] = []
        self._binary_voltage: List[float] = []

    def connect(self) -> bool:
        self.status = "probing"
        self.probe_results = self.probe_interfaces()

        ws_url = make_ws_url(self.nanostat_host)
        try:
            ws = SimpleWebSocket(ws_url, timeout=self.timeout)
            ws.connect()
            self._ws = ws
            self.detected_url = ws_url
            self.status = "connected: websocket :81"
            return True
        except Exception as exc:
            self.status = f"websocket probe failed: {exc}"

        for result in self.probe_results:
            if result.ok and result.reading.source_url:
                self.detected_url = result.url
                self._apply_reading(result.reading)
                self.status = f"connected: {result.path}"
                return True

        self.status = "Nanostat interface not detected. Please provide Network tab request URL."
        return False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self.run_loop, name="NanostatClient", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def run_loop(self) -> None:
        if not self.detected_url and not self.connect():
            return
        self.status = "polling"
        while not self._stop_event.is_set():
            reading = self.poll()
            if reading:
                self._apply_reading(reading)
            time.sleep(self.poll_interval)

    def poll(self) -> Optional[NanostatReading]:
        if not self.detected_url:
            return None
        if self.detected_url.startswith("ws://"):
            return self._poll_websocket()
        try:
            payload, _, content_type = self._http_get(self.detected_url)
            text = payload.decode("utf-8", errors="replace")
            if self.detected_url.endswith("/downloadfile") or "Current_Amps" in text:
                return parse_nanostat_download_text(text, self.detected_url)
            data = json.loads(text)
            reading = self._parse_json(data)
            if reading:
                reading.source_url = self.detected_url
            return reading
        except Exception as exc:
            self.status = f"poll error: {exc}"
            return None

    def _poll_websocket(self) -> Optional[NanostatReading]:
        if not self._ws:
            self._ws = SimpleWebSocket(self.detected_url, timeout=self.timeout)
            self._ws.connect()
        try:
            opcode, payload = self._ws.recv_message()
            if opcode == 1:
                data = json.loads(payload.decode("utf-8", errors="replace"))
                reading = self._parse_json(data)
                if reading:
                    reading.source_url = self.detected_url
                return reading
            if opcode == 2:
                return self._parse_binary_payload(payload)
        except socket.timeout:
            self.status = "websocket waiting; using /downloadfile fallback"
            return self._poll_downloadfile_fallback()
        except Exception as exc:
            self.status = f"websocket error: {exc}; reconnecting"
            if self._ws:
                self._ws.close()
            self._ws = None
        return None

    def _poll_downloadfile_fallback(self) -> Optional[NanostatReading]:
        try:
            url = self.nanostat_host + "/downloadfile"
            payload, _, _ = self._http_get(url)
            return parse_nanostat_download_text(payload.decode("utf-8", errors="replace"), url)
        except Exception:
            return None

    def _parse_binary_payload(self, payload: bytes) -> Optional[NanostatReading]:
        if self._binary_stage == 0:
            count = len(payload) // 4
            self._binary_current = list(struct.unpack("<" + "f" * count, payload[:count * 4])) if count else []
            self._binary_stage = 1
            return None
        if self._binary_stage == 1:
            count = len(payload) // 2
            self._binary_voltage = [float(v) for v in struct.unpack("<" + "h" * count, payload[:count * 2])] if count else []
            self._binary_stage = 2
            return None
        count = len(payload) // 4
        times = list(struct.unpack("<" + "i" * count, payload[:count * 4])) if count else []
        self._binary_stage = 0
        if not self._binary_current:
            return None
        idx = len(self._binary_current) - 1
        current = self._binary_current[idx]
        voltage = self._binary_voltage[idx] if idx < len(self._binary_voltage) else None
        timestamp = times[idx] if idx < len(times) else None
        return NanostatReading(value=current, current=current, voltage=voltage, timestamp=timestamp, source_url=self.detected_url)

    def snapshot(self) -> NanostatReading:
        with self._lock:
            return NanostatReading(
                value=self.latest_value,
                current=self.latest_current,
                voltage=self.latest_voltage,
                timestamp=self.latest_time,
                source_url=self.detected_url,
            )

    def probe_interfaces(self) -> List[ProbeResult]:
        results: List[ProbeResult] = []
        if not self.nanostat_host:
            return [ProbeResult(path="", url="", ok=False, message="empty nanostat_host")]
        for path in COMMON_PATHS:
            url = self.nanostat_host + path
            try:
                payload, status_code, content_type = self._http_get(url)
                result = ProbeResult(path=path, url=url, ok=True, status_code=status_code, content_type=content_type)
                text = payload.decode("utf-8", errors="replace")
                try:
                    data = json.loads(text)
                    result.is_json = True
                    reading = self._parse_json(data)
                    if reading:
                        reading.source_url = url
                        result.reading = reading
                        result.message = "JSON data parsed"
                    else:
                        result.message = "JSON found, but no current/voltage/value fields parsed"
                except json.JSONDecodeError:
                    reading = parse_nanostat_download_text(text, url)
                    if reading:
                        result.reading = reading
                        result.message = "downloadfile text parsed"
                    else:
                        result.message = f"non-JSON response, {len(payload)} bytes"
                results.append(result)
            except HTTPError as exc:
                results.append(ProbeResult(path=path, url=url, ok=False, status_code=exc.code, message=f"HTTP {exc.code}"))
            except URLError as exc:
                results.append(ProbeResult(path=path, url=url, ok=False, message=str(exc.reason)))
            except Exception as exc:
                results.append(ProbeResult(path=path, url=url, ok=False, message=str(exc)))
        return results

    def print_probe_results(self) -> None:
        for r in self.probe_results:
            print(f"[nanostat] {r.path or '(none)'} {r.status_code or '-'} ok={r.ok} json={r.is_json} {r.message}")
            if r.reading.source_url:
                print(
                    "           parsed "
                    f"value={r.reading.value} current={r.reading.current} "
                    f"voltage={r.reading.voltage} time={r.reading.timestamp}"
                )
        if not self.detected_url:
            print("Nanostat interface not detected. Please provide Network tab request URL.")

    def _http_get(self, url: str) -> Tuple[bytes, int, str]:
        req = Request(url, headers={"User-Agent": "nanostat-esp32-bridge/1.0"})
        with NO_PROXY_OPENER.open(req, timeout=self.timeout) as resp:
            return resp.read(1024 * 1024), int(resp.status), resp.headers.get("Content-Type", "")

    def _parse_json(self, data: Any) -> Optional[NanostatReading]:
        flat: Dict[str, Any] = {k.lower(): v for k, v in flatten_json(data)}
        reading = NanostatReading(raw=data)

        def pick(*names: str) -> Optional[float]:
            for name in names:
                lname = name.lower()
                for key, value in flat.items():
                    tail = key.split(".")[-1]
                    if tail == lname or key == lname:
                        parsed = to_float(value)
                        if parsed is not None:
                            return parsed
            return None

        reading.current = pick("current", "i")
        reading.voltage = pick("voltage", "potential", "e")
        reading.timestamp = pick("time", "timestamp", "t")
        reading.value = pick("value")

        if reading.value is None:
            data_value = pick("data")
            if data_value is not None:
                reading.value = data_value
        if reading.value is None:
            reading.value = reading.current

        if reading.value is None and reading.current is None and reading.voltage is None:
            return None
        return reading

    def _apply_reading(self, reading: NanostatReading) -> None:
        with self._lock:
            if reading.value is not None:
                self.latest_value = reading.value
            if reading.current is not None:
                self.latest_current = reading.current
            if reading.voltage is not None:
                self.latest_voltage = reading.voltage
            self.latest_time = reading.timestamp if reading.timestamp is not None else time.time()


class Esp32EchemPusher:
    def __init__(self, esp32_push_base: str, timeout: float = 0.8, max_hz: float = 15.0):
        self.esp32_push_base = normalize_base_url(esp32_push_base)
        self.timeout = timeout
        self.period = 1.0 / max(1.0, max_hz)
        self.enabled = False
        self.status = "idle"
        self._last_push = 0.0

    def push(self, reading: NanostatReading) -> bool:
        if not self.enabled:
            self.status = "disabled"
            return False
        if not self.esp32_push_base:
            self.status = "missing ESP32 base URL"
            return False
        now = time.monotonic()
        if now - self._last_push < self.period:
            return False
        params: Dict[str, str] = {}
        if reading.value is not None:
            params["value"] = f"{reading.value:.9g}"
        if reading.current is not None:
            params["current"] = f"{reading.current:.9g}"
        if reading.voltage is not None:
            params["voltage"] = f"{reading.voltage:.9g}"
        if not params:
            self.status = "no echem value to push"
            return False
        url = f"{self.esp32_push_base}/push_echem?{urlencode(params)}"
        try:
            with NO_PROXY_OPENER.open(url, timeout=self.timeout) as resp:
                body = resp.read(64).decode("utf-8", errors="replace")
                self.status = f"push {resp.status}: {body.strip()}"
                self._last_push = now
                return 200 <= resp.status < 300
        except Exception as exc:
            self.status = f"push error: {exc}"
            return False


def run_cli(args: argparse.Namespace) -> int:
    client = NanostatClient(args.nanostat_host, poll_interval=1.0 / args.hz)
    connected = client.connect()
    client.print_probe_results()
    if args.probe_only or not connected:
        return 0 if connected else 2

    pusher = Esp32EchemPusher(args.esp32_push_base, max_hz=args.hz)
    pusher.enabled = args.push
    try:
        while True:
            reading = client.poll()
            if reading:
                client._apply_reading(reading)
                pusher.push(client.snapshot())
                print(
                    f"value={client.latest_value} current={client.latest_current} "
                    f"voltage={client.latest_voltage} status={client.status} push={pusher.status}"
                )
            time.sleep(1.0 / args.hz)
    except KeyboardInterrupt:
        return 0


def run_gui() -> int:
    try:
        from PyQt5 import QtCore, QtWidgets
    except ImportError:
        try:
            from PySide6 import QtCore, QtWidgets
        except ImportError:
            print("PyQt5/PySide6 not installed. Use --cli --probe-only, or install PyQt for the GUI.")
            return 1

    class ProbeWorker(QtCore.QThread):
        done = QtCore.pyqtSignal(object) if hasattr(QtCore, "pyqtSignal") else QtCore.Signal(object)

        def __init__(self, host: str):
            super().__init__()
            self.host = host

        def run(self) -> None:
            client = NanostatClient(self.host)
            client.connect()
            self.done.emit(client)

    class MainWindow(QtWidgets.QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle("Nanostat ESP32 Bridge")
            self.client: Optional[NanostatClient] = None
            self.worker: Optional[ProbeWorker] = None
            self.pusher = Esp32EchemPusher("http://192.168.4.1")

            self.nanostat_host = QtWidgets.QLineEdit("http://nanostat.local")
            self.esp32_base = QtWidgets.QLineEdit("http://192.168.4.1")
            self.test_btn = QtWidgets.QPushButton("Connect/Test Nanostat")
            self.push_btn = QtWidgets.QPushButton("Enable Nanostat Push")
            self.status = QtWidgets.QLabel("idle")
            self.current = QtWidgets.QLabel("--")
            self.voltage = QtWidgets.QLabel("--")
            self.value = QtWidgets.QLabel("--")
            self.log = QtWidgets.QPlainTextEdit()
            self.log.setReadOnly(True)

            form = QtWidgets.QFormLayout()
            form.addRow("Nanostat host", self.nanostat_host)
            form.addRow("ESP32 push base", self.esp32_base)
            form.addRow("Latest current", self.current)
            form.addRow("Latest voltage", self.voltage)
            form.addRow("Latest value", self.value)
            form.addRow("Status", self.status)

            buttons = QtWidgets.QHBoxLayout()
            buttons.addWidget(self.test_btn)
            buttons.addWidget(self.push_btn)

            layout = QtWidgets.QVBoxLayout(self)
            layout.addLayout(form)
            layout.addLayout(buttons)
            layout.addWidget(self.log)

            self.timer = QtCore.QTimer(self)
            self.timer.setInterval(50)
            self.timer.timeout.connect(self.tick)
            self.timer.start()

            self.test_btn.clicked.connect(self.test_nanostat)
            self.push_btn.clicked.connect(self.toggle_push)

        def append_log(self, message: str) -> None:
            self.log.appendPlainText(message)

        def test_nanostat(self) -> None:
            if self.client:
                self.client.stop()
            self.status.setText("probing")
            self.worker = ProbeWorker(self.nanostat_host.text())
            self.worker.done.connect(self.probe_done)
            self.worker.start()

        def probe_done(self, client: NanostatClient) -> None:
            self.client = client
            for r in client.probe_results:
                self.append_log(f"{r.path} {r.status_code or '-'} ok={r.ok} json={r.is_json} {r.message}")
                if r.reading.source_url:
                    self.append_log(f"  parsed value={r.reading.value} current={r.reading.current} voltage={r.reading.voltage} time={r.reading.timestamp}")
            self.append_log(client.status)
            if client.detected_url:
                client.start()
            self.status.setText(client.status)

        def toggle_push(self) -> None:
            self.pusher.esp32_push_base = normalize_base_url(self.esp32_base.text())
            self.pusher.enabled = not self.pusher.enabled
            self.push_btn.setText("Disable Nanostat Push" if self.pusher.enabled else "Enable Nanostat Push")

        def tick(self) -> None:
            if not self.client:
                return
            reading = self.client.snapshot()
            self.value.setText("--" if reading.value is None else f"{reading.value:.6g}")
            self.current.setText("--" if reading.current is None else f"{reading.current:.6g}")
            self.voltage.setText("--" if reading.voltage is None else f"{reading.voltage:.6g}")
            if self.pusher.enabled:
                self.pusher.push(reading)
                self.status.setText(f"{self.client.status}; {self.pusher.status}")
            else:
                self.status.setText(self.client.status)

        def closeEvent(self, event):
            if self.client:
                self.client.stop()
            event.accept()

    app = QtWidgets.QApplication([])
    win = MainWindow()
    win.resize(760, 520)
    win.show()
    return app.exec() if hasattr(app, "exec") else app.exec_()


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe nanostat and optionally push data to ESP32 /push_echem")
    parser.add_argument("--cli", action="store_true", help="run without GUI")
    parser.add_argument("--probe-only", action="store_true", help="only probe common nanostat URLs")
    parser.add_argument("--push", action="store_true", help="enable ESP32 push in CLI mode")
    parser.add_argument("--nanostat-host", default="http://nanostat.local")
    parser.add_argument("--esp32-push-base", default="http://192.168.4.1")
    parser.add_argument("--hz", type=float, default=15.0, help="poll/push limit, default 15 Hz")
    args = parser.parse_args()
    if args.cli or args.probe_only or args.push:
        return run_cli(args)
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
