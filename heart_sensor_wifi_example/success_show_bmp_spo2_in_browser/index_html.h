#pragma once

const char index_html[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta charset="UTF-8">
  <title>GSR + MAX30100 + IMU Monitor</title>
  <style>
    body {
      font-family: Arial, sans-serif;
      margin: 24px;
      background: #f3f3f3;
    }
    h1 { margin-bottom: 10px; }
    .card {
      background: white;
      padding: 18px;
      margin-bottom: 18px;
      border-radius: 12px;
      box-shadow: 0 2px 10px rgba(0,0,0,0.12);
    }
    button {
      font-size: 18px;
      padding: 10px 18px;
      margin: 5px;
      border: none;
      border-radius: 8px;
      cursor: pointer;
      background: #222;
      color: white;
    }
    button:hover { opacity: 0.85; }
    table {
      border-collapse: collapse;
      width: 100%;
      max-width: 900px;
    }
    td {
      padding: 8px;
      border-bottom: 1px solid #ddd;
      font-size: 17px;
    }
    td:first-child {
      font-weight: bold;
      width: 220px;
    }
    .ok {
      color: green;
      font-weight: bold;
    }
    .bad {
      color: red;
      font-weight: bold;
    }
    .paused {
      color: orange;
      font-weight: bold;
    }
    canvas {
      width: 100%;
      max-width: 950px;
      height: 260px;
      border: 1px solid #ccc;
      background: #fff;
      display: block;
      margin-top: 12px;
    }
    .small {
      color: #555;
      font-size: 14px;
    }
    .nanostatTools {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
      align-items: center;
      margin: 10px 0 14px;
    }
    .nanostatTools input {
      font-size: 16px;
      padding: 9px 10px;
      min-width: 260px;
      border: 1px solid #bbb;
      border-radius: 8px;
    }
    .nanostatTools button {
      font-size: 15px;
      padding: 9px 12px;
    }
    iframe {
      width: 100%;
      max-width: 1100px;
      height: 620px;
      border: 1px solid #ccc;
      border-radius: 8px;
      background: white;
    }
  </style>
</head>

<body>
  <h1>GSR + MAX30100 + IMU Real-time Monitor</h1>

  <div class="card">
    <h2>Control</h2>
    <h3>Board</h3>
    <button onclick="startCollect()">Start</button>
    <button onclick="pauseCollect()">Pause</button>
    <button onclick="clearAll()">Clear</button>
    <button onclick="restartIMU()">Restart IMU</button>
    <button onclick="window.location.href='/export'">Export CSV from board</button>
    <button onclick="exportBrowserCSV()">Export CSV from browser</button>

    <h3>PC Bridge</h3>
    <div class="nanostatTools">
      <input id="pcBridgeUrl" value="http://192.168.137.1:8765">
      <button onclick="savePcBridgeUrl()">Set</button>
    </div>
    <div class="nanostatTools">
      <button onclick="startAll()">Start All</button>
      <button onclick="stopAll()">Stop All</button>
      <button onclick="clearAllBridge()">Clear All</button>
      <button onclick="exportAllCSV()">Export CSV</button>
      <button onclick="startRt333()">Start RT333</button>
      <button onclick="stopRt333()">Stop RT333</button>
      <button onclick="startEchem()">Start Echem</button>
      <button onclick="stopEchem()">Stop Echem</button>
    </div>

    <p>Collecting: <span id="collectingState">--</span></p>
    <p>PC Bridge URL: <span id="pcBridgeDisplay">http://192.168.137.1:8765</span></p>
    <p>Bridge status: <span id="bridgeStatus">--</span></p>
    <p class="small">Python push endpoint: <b>/push_gsr?v=GSR</b></p>
    <p class="small">Board export endpoint: <b>/export</b></p>
    <p class="small">Debug endpoint: <b>/debug</b></p>
  </div>

  <div class="card">
    <h2>Nanostat Control</h2>
    <div class="nanostatTools">
      <input id="nanostatHost" value="http://192.168.137.3">
      <button onclick="loadNanostat('/')">Scan</button>
      <button onclick="loadNanostat('/panel.html')">Panel</button>
      <button onclick="loadNanostat('/download.html')">Download</button>
      <button onclick="openNanostatNewTab()">Open</button>
      <button onclick="pullNanostatLatest()">Pull Latest</button>
    </div>
    <div class="nanostatTools">
      <button onclick="sendNanostatButton(1)">CV</button>
      <button onclick="sendNanostatButton(2)">NPV</button>
      <button onclick="sendNanostatButton(11)">DPV</button>
      <button onclick="sendNanostatButton(3)">SWV</button>
      <button onclick="sendNanostatButton(4)">CA</button>
      <button onclick="sendNanostatButton(5)">DC</button>
      <button onclick="sendNanostatButton(6)">IV</button>
    </div>
    <p class="small">Nanostat status: <span id="nanostatStatus">--</span></p>
    <iframe id="nanostatFrame" src="http://192.168.137.3/"></iframe>
  </div>

  <div class="card">
    <h2>Status</h2>
    <table>
      <tr><td>MAX30100</td><td id="sensorStatus">--</td></tr>
      <tr><td>IMU</td><td id="imuStatus">--</td></tr>
      <tr><td>IMU Read</td><td id="imuReadStatus">--</td></tr>
      <tr><td>IMU WHO_AM_I</td><td id="who">--</td></tr>
      <tr><td>Board time</td><td id="time">--</td></tr>
      <tr><td>Board log count</td><td id="logCount">--</td></tr>
    </table>
  </div>

  <div class="card">
    <h2>GSR / EDA</h2>
    <table>
      <tr><td>GSR</td><td id="gsr">--</td></tr>
      <tr><td>GSR age</td><td id="gsrAge">--</td></tr>
      <tr><td>GSR samples from Python</td><td id="gsrCount">--</td></tr>
    </table>
    <canvas id="gsrChart" width="950" height="260"></canvas>
  </div>

  <div class="card">
    <h2>Electrochemical / Nanostat</h2>
    <table>
      <tr><td>Mode</td><td id="echemMode">Fixed potential realtime current, 100 mV, gain 7, 100 ms</td></tr>
      <tr><td>Current</td><td id="echemCurrent">--</td></tr>
      <tr><td>Voltage</td><td id="echemVoltage">--</td></tr>
      <tr><td>ADC</td><td id="echemAdc">--</td></tr>
      <tr><td>Age</td><td id="echemAge">--</td></tr>
      <tr><td>Sample count</td><td id="echemCount">--</td></tr>
    </table>
    <canvas id="echemChart" width="950" height="260"></canvas>
  </div>

  <div class="card">
    <h2>PPG Raw Data</h2>
    <table>
      <tr><td>IR raw</td><td id="ir">--</td></tr>
      <tr><td>RED raw</td><td id="red">--</td></tr>
      <tr><td>PPG samples</td><td id="samples">--</td></tr>
      <tr><td>Last PPG age</td><td id="age">--</td></tr>
    </table>
    <canvas id="ppgChart" width="950" height="260"></canvas>
  </div>

  <div class="card">
    <h2>IMU Angle</h2>
    <table>
      <tr><td>Pitch</td><td id="pitch">--</td></tr>
      <tr><td>Roll</td><td id="roll">--</td></tr>
    </table>
    <canvas id="angleChart" width="950" height="260"></canvas>
  </div>

  <div class="card">
    <h2>Six-axis IMU Raw Data</h2>
    <table>
      <tr><td>ACC_X</td><td id="ax">--</td></tr>
      <tr><td>ACC_Y</td><td id="ay">--</td></tr>
      <tr><td>ACC_Z</td><td id="az">--</td></tr>
      <tr><td>GYRO_X</td><td id="gx">--</td></tr>
      <tr><td>GYRO_Y</td><td id="gy">--</td></tr>
      <tr><td>GYRO_Z</td><td id="gz">--</td></tr>
    </table>

    <h3>Acceleration</h3>
    <canvas id="accChart" width="950" height="260"></canvas>

    <h3>Gyroscope</h3>
    <canvas id="gyroChart" width="950" height="260"></canvas>
  </div>

<script>
const MAX_POINTS = 250;
const DEFAULT_PC_BRIDGE_URL = "http://192.168.137.1:8765";
const ECHEM_MODE_TEXT = "Fixed potential realtime current, 100 mV, gain 7, 100 ms";
const DEFAULT_NANOSTAT_HOST = "http://192.168.137.3";
let browserRows = [];
let lastGsrCount = null;
let lastEchemCount = null;

let h = {
  gsr: [],
  echemCurrent: [], echemVoltage: [], echemAdc: [],
  ir: [], red: [],
  pitch: [], roll: [],
  ax: [], ay: [], az: [],
  gx: [], gy: [], gz: []
};

function isPlaceholderUrl(url) {
  if (!url) return true;
  const s = String(url).trim().toLowerCase();
  return s.indexOf("%pc_bridge_url%") >= 0 ||
    s.indexOf("xxx") >= 0 ||
    s.indexOf("127.0.0.1") >= 0 ||
    s.indexOf("localhost") >= 0;
}

function resetBrowserData() {
  browserRows = [];
  for (let k in h) h[k] = [];
  lastGsrCount = null;
  lastEchemCount = null;
}

function pushLimited(arr, value) {
  const n = Number(value);
  if (!Number.isFinite(n)) return;
  arr.push(n);
  if (arr.length > MAX_POINTS) arr.shift();
}

function setText(id, value) {
  document.getElementById(id).innerHTML = value;
}

function numberText(value, digits, unit) {
  if (value === null || value === undefined || value === "") return "--";
  const n = Number(value);
  if (!Number.isFinite(n)) return "--";
  return n.toFixed(digits) + (unit || "");
}

function setStatus(id, ok) {
  const el = document.getElementById(id);
  if (ok) {
    el.innerHTML = "OK";
    el.className = "ok";
  } else {
    el.innerHTML = "FAILED";
    el.className = "bad";
  }
}

function drawChart(canvasId, seriesList, labels) {
  const canvas = document.getElementById(canvasId);
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const hgt = canvas.height;

  ctx.clearRect(0, 0, w, hgt);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, w, hgt);

  ctx.strokeStyle = "#dddddd";
  ctx.lineWidth = 1;

  for (let i = 0; i <= 5; i++) {
    let y = 20 + i * (hgt - 40) / 5;
    ctx.beginPath();
    ctx.moveTo(45, y);
    ctx.lineTo(w - 15, y);
    ctx.stroke();
  }

  let all = [];
  for (let s of seriesList) all = all.concat(s);

  if (all.length < 2) {
    ctx.fillStyle = "#555555";
    ctx.font = "18px Arial";
    ctx.fillText("Waiting for data...", 50, 45);
    return;
  }

  let minV = Math.min(...all);
  let maxV = Math.max(...all);
  if (minV === maxV) {
    minV -= 1;
    maxV += 1;
  }

  let pad = (maxV - minV) * 0.1;
  minV -= pad;
  maxV += pad;

  const plotX0 = 50;
  const plotX1 = w - 15;
  const plotY0 = 20;
  const plotY1 = hgt - 35;
  const colors = ["#111111", "#cc0000", "#0066cc", "#009944", "#aa00cc", "#ff8800"];

  for (let si = 0; si < seriesList.length; si++) {
    const s = seriesList[si];
    if (s.length < 2) continue;
    ctx.strokeStyle = colors[si % colors.length];
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let i = 0; i < s.length; i++) {
      let x = plotX0 + i * (plotX1 - plotX0) / (MAX_POINTS - 1);
      let y = plotY1 - (s[i] - minV) * (plotY1 - plotY0) / (maxV - minV);
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();
  }

  ctx.fillStyle = "#333333";
  ctx.font = "14px Arial";
  ctx.fillText(maxV.toFixed(1), 5, plotY0 + 5);
  ctx.fillText(minV.toFixed(1), 5, plotY1);

  for (let i = 0; i < labels.length; i++) {
    ctx.fillStyle = colors[i % colors.length];
    ctx.fillText(labels[i], 60 + i * 120, hgt - 10);
  }
}

function getPcBridgeUrl() {
  const input = document.getElementById("pcBridgeUrl");
  let url = input.value.trim() || DEFAULT_PC_BRIDGE_URL;
  if (isPlaceholderUrl(url)) url = DEFAULT_PC_BRIDGE_URL;
  if (!url.startsWith("http://") && !url.startsWith("https://")) url = "http://" + url;
  url = url.replace(/\/$/, "");
  input.value = url;
  setText("pcBridgeDisplay", url);
  return url;
}

function savePcBridgeUrl() {
  const url = getPcBridgeUrl();
  localStorage.setItem("pcBridgeUrl", url);
  localStorage.setItem("pcBridgeDefault", DEFAULT_PC_BRIDGE_URL);
  updateBridgeStatus();
}

function initBridgePanel() {
  const saved = localStorage.getItem("pcBridgeUrl");
  const savedDefault = localStorage.getItem("pcBridgeDefault");
  const shouldUseDefault = isPlaceholderUrl(saved) || savedDefault !== DEFAULT_PC_BRIDGE_URL;
  document.getElementById("pcBridgeUrl").value = shouldUseDefault ? DEFAULT_PC_BRIDGE_URL : saved;
  localStorage.setItem("pcBridgeDefault", DEFAULT_PC_BRIDGE_URL);
  if (shouldUseDefault) localStorage.setItem("pcBridgeUrl", DEFAULT_PC_BRIDGE_URL);
  getPcBridgeUrl();
}

function setBridgeStatus(message, cls) {
  const el = document.getElementById("bridgeStatus");
  el.innerHTML = message;
  el.className = cls || "";
}

function renderBridgeStatus(payload) {
  const status = payload.status || payload;
  const rt = status.rt333 || {};
  const ec = status.echem || {};
  const mode = ((status.bridge || {}).echem_mode || {}).label || "Fixed potential realtime current";
  let text = "RT333 " + (rt.collecting ? "RUNNING" : (rt.connected ? "CONNECTED" : "IDLE")) +
    " / Echem " + (ec.collecting ? "RUNNING" : (ec.connected ? "CONNECTED" : "IDLE")) +
    " / mode: " + mode +
    " / samples " + (rt.sample_count || 0) + " + " + (ec.sample_count || 0);
  if (rt.last_error) text += " / RT333 error: " + rt.last_error;
  if (ec.last_error) text += " / Echem error: " + ec.last_error;
  if (payload.result && payload.result.echem) text += " / start_echem: " + payload.result.echem;
  setBridgeStatus(text, (rt.last_error || ec.last_error) ? "bad" : "ok");
}

function bridgeFetch(path) {
  const url = getPcBridgeUrl() + path + "?ts=" + Date.now();
  return fetch(url, {cache: "no-store", mode: "cors"}).then(r => {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  });
}

function localFetch(path) {
  return fetch(path + "?ts=" + Date.now(), {cache: "no-store"});
}

function bridgeCommand(path, resetLocal) {
  if (resetLocal) {
    resetBrowserData();
    updateCharts();
  }
  setBridgeStatus("sending " + path + " ...", "");
  return bridgeFetch(path)
    .then(payload => {
      renderBridgeStatus(payload);
      return updateData();
    })
    .catch(err => {
      setBridgeStatus("bridge failed: " + err, "bad");
      return updateData();
    });
}

function updateBridgeStatus() {
  bridgeFetch("/status_all")
    .then(renderBridgeStatus)
    .catch(err => setBridgeStatus("bridge offline: " + err, "bad"));
}

function startAll() {
  resetBrowserData();
  updateCharts();
  setBridgeStatus("starting ESP32 + RT333 + Echem ...", "");
  localFetch("/start")
    .catch(() => null)
    .then(() => bridgeFetch("/start_all"))
    .catch(err => {
      setBridgeStatus("start_all failed, trying RT333 + Echem separately: " + err, "bad");
      return Promise.allSettled([
        bridgeFetch("/start_rt333"),
        bridgeFetch("/start_echem")
      ]).then(() => bridgeFetch("/status_all"));
    })
    .then(payload => {
      renderBridgeStatus(payload);
      return updateData();
    })
    .catch(err => setBridgeStatus("Start All failed: " + err, "bad"));
}

function stopAll() {
  setBridgeStatus("stopping RT333 + Echem + ESP32 ...", "");
  bridgeFetch("/stop_all")
    .catch(err => {
      setBridgeStatus("stop_all failed, trying devices separately: " + err, "bad");
      return Promise.allSettled([
        bridgeFetch("/stop_rt333"),
        bridgeFetch("/stop_echem")
      ]).then(() => bridgeFetch("/status_all"));
    })
    .then(payload => {
      renderBridgeStatus(payload);
      return localFetch("/pause");
    })
    .catch(err => setBridgeStatus("Stop All failed: " + err, "bad"))
    .finally(() => updateData());
}

function clearAllBridge() {
  resetBrowserData();
  updateCharts();
  setBridgeStatus("clearing ESP32 + bridge data ...", "");
  localFetch("/clear")
    .catch(() => null)
    .then(() => bridgeFetch("/clear_all"))
    .then(payload => {
      renderBridgeStatus(payload);
      return updateData();
    })
    .catch(err => setBridgeStatus("Clear All failed: " + err, "bad"));
}

function startRt333() { bridgeCommand("/start_rt333", false); }
function stopRt333() { bridgeCommand("/stop_rt333", false); }
function startEchem() { bridgeCommand("/start_echem", false); }
function stopEchem() { bridgeCommand("/stop_echem", false); }

function exportAllCSV() {
  window.open(getPcBridgeUrl() + "/export_all_csv?ts=" + Date.now(), "_blank");
}

function getNanostatHost() {
  const input = document.getElementById("nanostatHost");
  let host = input.value.trim() || DEFAULT_NANOSTAT_HOST;
  if (!host.startsWith("http://") && !host.startsWith("https://")) host = "http://" + host;
  host = host.replace(/\/$/, "");
  input.value = host;
  localStorage.setItem("nanostatHost", host);
  return host;
}

function loadNanostat(path) {
  const host = getNanostatHost();
  document.getElementById("nanostatFrame").src = host + path;
  document.getElementById("nanostatStatus").innerHTML = "loaded " + path;
}

function openNanostatNewTab() {
  window.open(getNanostatHost(), "_blank");
}

function sendNanostatButton(n) {
  const host = getNanostatHost();
  fetch(host + "/button" + n + "pressed", {
    method: "PUT",
    body: JSON.stringify({on: true}),
    headers: {"Content-Type": "application/json"}
  }).then(() => {
    document.getElementById("nanostatStatus").innerHTML = "sent button " + n;
  }).catch(err => {
    document.getElementById("nanostatStatus").innerHTML = "button failed: " + err;
  });
}

function pullNanostatLatest() {
  const host = getNanostatHost();
  fetch(host + "/downloadfile?ts=" + Date.now())
    .then(r => r.text())
    .then(text => {
      const lines = text.trim().split(String.fromCharCode(10)).reverse();
      for (const line of lines) {
        const p = line.trim().split(/\s+/);
        if (p.length >= 4 && /^\d+$/.test(p[0])) {
          const current = Number(p[1]);
          const voltage = Number(p[2]);
          const t = Number(p[3]) / 1000.0;
          return fetch("/push_echem?t=" + encodeURIComponent(t) + "&i=" + encodeURIComponent(current) + "&v=" + encodeURIComponent(voltage));
        }
      }
      throw new Error("no data rows in downloadfile");
    })
    .then(() => updateData())
    .then(() => {
      document.getElementById("nanostatStatus").innerHTML = "latest pulled to ESP32";
    })
    .catch(err => {
      document.getElementById("nanostatStatus").innerHTML = "pull failed: " + err;
    });
}

function initNanostatPanel() {
  const saved = localStorage.getItem("nanostatHost");
  const savedDefault = localStorage.getItem("nanostatDefault");
  const shouldUseDefault = isPlaceholderUrl(saved) || savedDefault !== DEFAULT_NANOSTAT_HOST;
  document.getElementById("nanostatHost").value = shouldUseDefault ? DEFAULT_NANOSTAT_HOST : saved;
  localStorage.setItem("nanostatDefault", DEFAULT_NANOSTAT_HOST);
  if (shouldUseDefault) localStorage.setItem("nanostatHost", DEFAULT_NANOSTAT_HOST);
  loadNanostat("/");
}

function updateCharts() {
  drawChart("gsrChart", [h.gsr], ["GSR"]);
  drawChart("echemChart", [h.echemCurrent], ["Current uA"]);
  drawChart("ppgChart", [h.ir, h.red], ["IR", "RED"]);
  drawChart("angleChart", [h.pitch, h.roll], ["Pitch", "Roll"]);
  drawChart("accChart", [h.ax, h.ay, h.az], ["ACC_X", "ACC_Y", "ACC_Z"]);
  drawChart("gyroChart", [h.gx, h.gy, h.gz], ["GYRO_X", "GYRO_Y", "GYRO_Z"]);
}

function updateData() {
  return fetch('/data?ts=' + Date.now(), {cache: "no-store"})
    .then(response => response.json())
    .then(data => {
      setStatus("sensorStatus", data.sensorOk);
      setStatus("imuStatus", data.imuOk);
      setStatus("imuReadStatus", data.imuReadOk);

      const stateEl = document.getElementById("collectingState");
      if (data.collecting) {
        stateEl.innerHTML = "RUNNING";
        stateEl.className = "ok";
      } else {
        stateEl.innerHTML = "PAUSED";
        stateEl.className = "paused";
      }

      if (!localStorage.getItem("pcBridgeUrl") && data.pcBridgeUrl && !isPlaceholderUrl(data.pcBridgeUrl)) {
        document.getElementById("pcBridgeUrl").value = data.pcBridgeUrl;
        getPcBridgeUrl();
      }

      setText("who", "0x" + Number(data.imuWho).toString(16).toUpperCase());
      setText("time", data.time + " ms");
      setText("logCount", data.logCount + " / " + data.logMax);

      setText("gsr", numberText(data.gsr, 3, ""));
      setText("gsrAge", data.gsrAge + " ms");
      setText("gsrCount", data.gsrCount);

      setText("echemMode", ECHEM_MODE_TEXT);
      setText("echemCurrent", numberText(data.echemCurrent, 6, " uA"));
      setText("echemVoltage", numberText(data.echemVoltage, 3, " mV"));
      setText("echemAdc", numberText(data.echemAdc, 3, " mV"));
      setText("echemAge", data.echemAge + " ms");
      setText("echemCount", data.echemCount + " (" + data.echemPointCount + " / " + data.echemMaxPoints + ")");

      setText("ir", data.ir);
      setText("red", data.red);
      setText("samples", data.samples);
      setText("age", data.age + " ms");

      setText("pitch", data.pitch + " deg");
      setText("roll", data.roll + " deg");

      setText("ax", data.ax);
      setText("ay", data.ay);
      setText("az", data.az);
      setText("gx", data.gx);
      setText("gy", data.gy);
      setText("gz", data.gz);

      const gsrCountNow = Number(data.gsrCount || 0);
      const echemCountNow = Number(data.echemCount || 0);
      const hasNewGsr = data.gsr !== null && (lastGsrCount === null || gsrCountNow !== lastGsrCount);
      const hasNewEchem = data.echemCurrent !== null && (lastEchemCount === null || echemCountNow !== lastEchemCount);

      if (hasNewGsr) pushLimited(h.gsr, data.gsr);
      if (hasNewEchem) {
        pushLimited(h.echemCurrent, data.echemCurrent);
        pushLimited(h.echemVoltage, data.echemVoltage);
        pushLimited(h.echemAdc, data.echemAdc);
      }

      lastGsrCount = gsrCountNow;
      lastEchemCount = echemCountNow;

      if (data.collecting) {
        pushLimited(h.ir, data.ir);
        pushLimited(h.red, data.red);
        pushLimited(h.pitch, data.pitch);
        pushLimited(h.roll, data.roll);
        pushLimited(h.ax, data.ax);
        pushLimited(h.ay, data.ay);
        pushLimited(h.az, data.az);
        pushLimited(h.gx, data.gx);
        pushLimited(h.gy, data.gy);
        pushLimited(h.gz, data.gz);

        browserRows.push([
          data.time,
          data.gsr === null ? "" : Number(data.gsr),
          data.echemTimeS === null ? "" : Number(data.echemTimeS),
          data.echemCurrent === null ? "" : Number(data.echemCurrent),
          data.echemVoltage === null ? "" : Number(data.echemVoltage),
          data.echemAdc === null ? "" : Number(data.echemAdc),
          data.ir,
          data.red,
          data.pitch,
          data.roll,
          data.ax,
          data.ay,
          data.az,
          data.gx,
          data.gy,
          data.gz
        ]);
      }

      updateCharts();
    })
    .catch(err => console.log(err));
}

function startCollect() {
  resetBrowserData();
  fetch('/start').then(() => updateData());
  updateCharts();
}

function pauseCollect() {
  fetch('/pause').then(() => updateData());
}

function restartIMU() {
  fetch('/restartimu').then(() => updateData());
}

function clearAll() {
  resetBrowserData();
  fetch('/clear').then(() => updateData());
  updateCharts();
}

function exportBrowserCSV() {
  let csv = "Time(ms),GSR,EchemTimeS,EchemCurrent_uA,EchemVoltage_mV,EchemADC_mV,IR,RED,Pitch,Roll,ACC_X,ACC_Y,ACC_Z,GYRO_X,GYRO_Y,GYRO_Z\n";
  for (let r of browserRows) csv += r.join(",") + "\n";

  let blob = new Blob([csv], {type: "text/csv"});
  let url = URL.createObjectURL(blob);
  let a = document.createElement("a");
  a.href = url;
  a.download = "browser_gsr_ppg_imu_echem_data.csv";
  a.click();
  URL.revokeObjectURL(url);
}

setInterval(updateData, 100);
setInterval(updateBridgeStatus, 1000);
initBridgePanel();
initNanostatPanel();
updateData();
updateBridgeStatus();
</script>

</body>
</html>
)rawliteral";
