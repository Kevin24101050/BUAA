#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <WebServer.h>
#include <math.h>

#include "XLOT_MAX301xx.h"

// ================= I2C pins =================
#define SDA_PIN 17
#define SCL_PIN 18

// ================= I2C addresses =================
#define MPU_ADDR 0x68

// ================= WiFi access point =================
const char* ssid = "ESP32_BioSignal";
const char* password = "CHANGE_ME_12345678";

// Optional: also connect ESP32 to the same phone hotspot/router.
// Fill these two fields, upload again, then read the STA IP from Serial or /debug.
const char* staSsid = "";
const char* staPassword = "";
#define WIFI_STA_CONNECT_TIMEOUT_MS 20000
#define USE_STATIC_STA_IP false

IPAddress staLocalIP(0, 0, 0, 0);
IPAddress staGateway(0, 0, 0, 0);
IPAddress staSubnet(255, 255, 255, 0);
IPAddress staDns(0, 0, 0, 0);

// PC-side bridge service. Change this to your computer's LAN IP.
const char* PC_BRIDGE_URL = "http://YOUR_PC_LAN_IP:8765";

// ================= MAX30100 parameters =================
#define SAMPLING_RATE    MAX30100_SAMPRATE_50HZ
#define IR_LED_CURRENT   MAX30100_LED_CURR_11MA
#define RED_LED_CURRENT  MAX30100_LED_CURR_11MA
#define PULSE_WIDTH      MAX30100_SPC_PW_400US_14BITS
#define HIGHRES_MODE     true

// ================= Sampling periods =================
#define PPG_READ_PERIOD_MS      10
#define IMU_READ_PERIOD_MS      10
#define LOG_PERIOD_MS           50
#define SERIAL_PRINT_PERIOD_MS  100

// ================= Board log buffer =================
// 600 samples at 50 ms/sample is about 30 seconds.
#define MAX_LOG_SAMPLES 600
#define MAX_ECHEM_POINTS 200

MAX30100 sensor;
WebServer server(80);

bool collecting = false;

bool sensorOk = false;
bool imuOk = false;
bool imuReadOk = false;
uint8_t imuWhoAmI = 0;

// GSR / EDA data
float latestGSR = NAN;
uint32_t latestGSRMs = 0;
uint32_t gsrSampleCount = 0;

// Electrochemical / Nanostat data
float latestEchemValue = NAN;
float latestEchemTimeS = NAN;
float latestEchemCurrent = NAN;
float latestEchemVoltage = NAN;
float latestEchemAdcMv = NAN;
uint32_t latestEchemMs = 0;
uint32_t echemSampleCount = 0;

// PPG data
uint16_t latestIR = 0;
uint16_t latestRed = 0;
uint32_t ppgSampleCount = 0;
uint32_t lastPPGSampleMs = 0;

// IMU data
float pitch = 0.0f;
float roll = 0.0f;

int16_t ax = 0;
int16_t ay = 0;
int16_t az = 0;

int16_t gx = 0;
int16_t gy = 0;
int16_t gz = 0;

uint32_t lastIMUSampleMs = 0;

uint16_t imuFailCount = 0;
uint32_t lastImuRecoverMs = 0;

unsigned long tsLastPPG = 0;
unsigned long tsLastIMU = 0;
unsigned long tsLastLog = 0;
unsigned long tsLastPrint = 0;

struct EchemPoint {
  float timeS;
  float currentUA;
  float voltageMV;
  float adcMV;
};

struct Sample {
  uint32_t t;
  float gsr;
  float echemTimeS;
  float echemValue;
  float echemCurrent;
  float echemVoltage;
  float echemAdcMv;
  uint16_t ir;
  uint16_t red;
  float pitch;
  float roll;
  int16_t ax;
  int16_t ay;
  int16_t az;
  int16_t gx;
  int16_t gy;
  int16_t gz;
};

Sample logBuf[MAX_LOG_SAMPLES];
uint16_t logHead = 0;
uint16_t logCount = 0;

EchemPoint echemBuf[MAX_ECHEM_POINTS];
uint16_t echemHead = 0;
uint16_t echemPointCount = 0;

// ================= Web page HTML =================
#include "index_html.h"

// ================= MPU6050 low level functions =================

bool writeMPU(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

uint8_t readMPUByte(uint8_t reg) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);

  if (Wire.endTransmission(false) != 0) {
    return 0xFF;
  }

  Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)1);

  if (Wire.available()) {
    return Wire.read();
  }

  return 0xFF;
}

bool readRawXYZ(uint8_t startReg, int16_t* x, int16_t* y, int16_t* z) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(startReg);

  if (Wire.endTransmission(false) != 0) {
    return false;
  }

  uint8_t n = Wire.requestFrom((uint8_t)MPU_ADDR, (uint8_t)6);

  if (n < 6 || Wire.available() < 6) {
    return false;
  }

  *x = (int16_t)((Wire.read() << 8) | Wire.read());
  *y = (int16_t)((Wire.read() << 8) | Wire.read());
  *z = (int16_t)((Wire.read() << 8) | Wire.read());

  return true;
}

bool initMPUDirect() {
  bool ok = true;

  ok &= writeMPU(0x6B, 0x80);
  delay(100);

  ok &= writeMPU(0x6B, 0x00);
  delay(100);

  imuWhoAmI = readMPUByte(0x75);

  if (imuWhoAmI == 0xFF || imuWhoAmI == 0x00) {
    return false;
  }

  ok &= writeMPU(0x19, 0x07);
  ok &= writeMPU(0x1A, 0x03);
  ok &= writeMPU(0x1B, 0x00);
  ok &= writeMPU(0x1C, 0x00);

  delay(50);

  return ok;
}

void recoverIMU() {
  uint32_t now = millis();

  if (now - lastImuRecoverMs < 1000) {
    return;
  }

  lastImuRecoverMs = now;

  Serial.println("Recovering IMU...");

  bool ok = true;

  ok &= writeMPU(0x6B, 0x00);
  delay(50);

  ok &= writeMPU(0x19, 0x07);
  ok &= writeMPU(0x1A, 0x03);
  ok &= writeMPU(0x1B, 0x00);
  ok &= writeMPU(0x1C, 0x00);

  imuWhoAmI = readMPUByte(0x75);

  if (ok && imuWhoAmI != 0xFF && imuWhoAmI != 0x00) {
    imuOk = true;
    Serial.print("IMU recovered. WHO_AM_I = 0x");
    Serial.println(imuWhoAmI, HEX);
  } else {
    imuOk = false;
    Serial.println("IMU recover failed.");
  }

  imuFailCount = 0;
}

bool readIMUData() {
  int16_t newAx = 0;
  int16_t newAy = 0;
  int16_t newAz = 0;

  int16_t newGx = 0;
  int16_t newGy = 0;
  int16_t newGz = 0;

  bool ok1 = readRawXYZ(0x3B, &newAx, &newAy, &newAz);
  bool ok2 = readRawXYZ(0x43, &newGx, &newGy, &newGz);

  bool allZero =
    newAx == 0 && newAy == 0 && newAz == 0 &&
    newGx == 0 && newGy == 0 && newGz == 0;

  if (!ok1 || !ok2 || allZero) {
    imuFailCount++;

    Serial.print("IMU read failed or all zero. fail count = ");
    Serial.println(imuFailCount);

    if (imuFailCount >= 5) {
      recoverIMU();
    }

    return false;
  }

  ax = newAx;
  ay = newAy;
  az = newAz;

  gx = newGx;
  gy = newGy;
  gz = newGz;

  float ax_f = (float)ax;
  float ay_f = (float)ay;
  float az_f = (float)az;

  roll = atan2(ay_f, az_f) * 57.29578f;
  pitch = atan2(-ax_f, sqrt(ay_f * ay_f + az_f * az_f)) * 57.29578f;

  lastIMUSampleMs = millis();
  imuFailCount = 0;

  return true;
}

// ================= data buffer =================

void addEchemPoint(float timeS, float currentUA, float voltageMV, float adcMV) {
  EchemPoint &p = echemBuf[echemHead];

  p.timeS = timeS;
  p.currentUA = currentUA;
  p.voltageMV = voltageMV;
  p.adcMV = adcMV;

  echemHead++;

  if (echemHead >= MAX_ECHEM_POINTS) {
    echemHead = 0;
  }

  if (echemPointCount < MAX_ECHEM_POINTS) {
    echemPointCount++;
  }
}

void addLogSample() {
  Sample &s = logBuf[logHead];

  s.t = millis();
  s.gsr = latestGSR;
  s.echemTimeS = latestEchemTimeS;
  s.echemValue = latestEchemValue;
  s.echemCurrent = latestEchemCurrent;
  s.echemVoltage = latestEchemVoltage;
  s.echemAdcMv = latestEchemAdcMv;
  s.ir = latestIR;
  s.red = latestRed;
  s.pitch = pitch;
  s.roll = roll;
  s.ax = ax;
  s.ay = ay;
  s.az = az;
  s.gx = gx;
  s.gy = gy;
  s.gz = gz;

  logHead++;

  if (logHead >= MAX_LOG_SAMPLES) {
    logHead = 0;
  }

  if (logCount < MAX_LOG_SAMPLES) {
    logCount++;
  }
}

void clearLog() {
  logHead = 0;
  logCount = 0;

  ppgSampleCount = 0;
  gsrSampleCount = 0;
  echemSampleCount = 0;
  echemHead = 0;
  echemPointCount = 0;

  latestGSR = NAN;
  latestGSRMs = 0;

  latestEchemValue = NAN;
  latestEchemTimeS = NAN;
  latestEchemCurrent = NAN;
  latestEchemVoltage = NAN;
  latestEchemAdcMv = NAN;
  latestEchemMs = 0;

  latestIR = 0;
  latestRed = 0;
  lastPPGSampleMs = 0;
}

// ================= web handlers =================

void handleRoot() {
  String html = FPSTR(index_html);
  html.replace("%PC_BRIDGE_URL%", PC_BRIDGE_URL);
  server.send(200, "text/html", html);
}

void handlePushGSR() {
  if (!server.hasArg("v")) {
    server.send(400, "text/plain", "missing argument v");
    return;
  }

  latestGSR = server.arg("v").toFloat();
  latestGSRMs = millis();
  gsrSampleCount++;

  server.send(200, "text/plain", "ok");
}

void handlePushEchem() {
  bool hasAny = false;

  if (server.hasArg("t")) {
    latestEchemTimeS = server.arg("t").toFloat();
    hasAny = true;
  }

  if (server.hasArg("time_s")) {
    latestEchemTimeS = server.arg("time_s").toFloat();
    hasAny = true;
  }

  if (server.hasArg("value")) {
    latestEchemValue = server.arg("value").toFloat();
    hasAny = true;
  }

  if (server.hasArg("i")) {
    latestEchemCurrent = server.arg("i").toFloat();
    latestEchemValue = latestEchemCurrent;
    hasAny = true;
  }

  if (server.hasArg("current")) {
    latestEchemCurrent = server.arg("current").toFloat();
    latestEchemValue = latestEchemCurrent;
    hasAny = true;
  }

  if (server.hasArg("v")) {
    latestEchemVoltage = server.arg("v").toFloat();
    hasAny = true;
  }

  if (server.hasArg("voltage")) {
    latestEchemVoltage = server.arg("voltage").toFloat();
    hasAny = true;
  }

  if (server.hasArg("adc")) {
    latestEchemAdcMv = server.arg("adc").toFloat();
    hasAny = true;
  }

  if (!hasAny) {
    server.send(400, "text/plain", "missing t/i/v/adc or value/current/voltage");
    return;
  }

  latestEchemMs = millis();
  echemSampleCount++;
  addEchemPoint(latestEchemTimeS, latestEchemCurrent, latestEchemVoltage, latestEchemAdcMv);

  server.send(200, "text/plain", "ok");
}

void handleData() {
  uint32_t nowMs = millis();
  uint32_t ppgAgeMs = lastPPGSampleMs == 0 ? 0 : nowMs - lastPPGSampleMs;
  uint32_t gsrAgeMs = latestGSRMs == 0 ? 0 : nowMs - latestGSRMs;
  uint32_t echemAgeMs = latestEchemMs == 0 ? 0 : nowMs - latestEchemMs;

  String json = "{";

  json += "\"time\":";
  json += String(nowMs);
  json += ",";

  json += "\"pcBridgeUrl\":\"";
  json += PC_BRIDGE_URL;
  json += "\",";

  json += "\"collecting\":";
  json += collecting ? "true" : "false";
  json += ",";

  json += "\"sensorOk\":";
  json += sensorOk ? "true" : "false";
  json += ",";

  json += "\"imuOk\":";
  json += imuOk ? "true" : "false";
  json += ",";

  json += "\"imuReadOk\":";
  json += imuReadOk ? "true" : "false";
  json += ",";

  json += "\"imuWho\":";
  json += String(imuWhoAmI);
  json += ",";

  json += "\"gsr\":";
  if (isnan(latestGSR)) json += "null";
  else json += String(latestGSR, 3);
  json += ",";

  json += "\"gsrAge\":";
  json += String(gsrAgeMs);
  json += ",";

  json += "\"gsrCount\":";
  json += String(gsrSampleCount);
  json += ",";

  json += "\"echemValue\":";
  if (isnan(latestEchemValue)) json += "null";
  else json += String(latestEchemValue, 6);
  json += ",";

  json += "\"echemTimeS\":";
  if (isnan(latestEchemTimeS)) json += "null";
  else json += String(latestEchemTimeS, 3);
  json += ",";

  json += "\"echemCurrent\":";
  if (isnan(latestEchemCurrent)) json += "null";
  else json += String(latestEchemCurrent, 6);
  json += ",";

  json += "\"echemVoltage\":";
  if (isnan(latestEchemVoltage)) json += "null";
  else json += String(latestEchemVoltage, 6);
  json += ",";

  json += "\"echemAdc\":";
  if (isnan(latestEchemAdcMv)) json += "null";
  else json += String(latestEchemAdcMv, 6);
  json += ",";

  json += "\"echemAge\":";
  json += String(echemAgeMs);
  json += ",";

  json += "\"echemCount\":";
  json += String(echemSampleCount);
  json += ",";

  json += "\"echemPointCount\":";
  json += String(echemPointCount);
  json += ",";

  json += "\"echemMaxPoints\":";
  json += String(MAX_ECHEM_POINTS);
  json += ",";

  json += "\"ir\":";
  json += String(latestIR);
  json += ",";

  json += "\"red\":";
  json += String(latestRed);
  json += ",";

  json += "\"samples\":";
  json += String(ppgSampleCount);
  json += ",";

  json += "\"age\":";
  json += String(ppgAgeMs);
  json += ",";

  json += "\"pitch\":";
  json += String(pitch, 2);
  json += ",";

  json += "\"roll\":";
  json += String(roll, 2);
  json += ",";

  json += "\"ax\":";
  json += String(ax);
  json += ",";

  json += "\"ay\":";
  json += String(ay);
  json += ",";

  json += "\"az\":";
  json += String(az);
  json += ",";

  json += "\"gx\":";
  json += String(gx);
  json += ",";

  json += "\"gy\":";
  json += String(gy);
  json += ",";

  json += "\"gz\":";
  json += String(gz);
  json += ",";

  json += "\"logCount\":";
  json += String(logCount);
  json += ",";

  json += "\"logMax\":";
  json += String(MAX_LOG_SAMPLES);

  json += "}";

  server.send(200, "application/json", json);
}

void handleStart() {
  clearLog();

  collecting = true;

  if (sensorOk) {
    sensor.resetFifo();
  }

  recoverIMU();

  tsLastPPG = millis();
  tsLastIMU = millis();
  tsLastLog = millis();
  tsLastPrint = millis();

  server.send(200, "text/plain", "started");
}

void handlePause() {
  collecting = false;
  server.send(200, "text/plain", "paused");
}

void handleClear() {
  clearLog();
  server.send(200, "text/plain", "cleared");
}

void handleRestartIMU() {
  recoverIMU();
  imuReadOk = readIMUData();
  server.send(200, "text/plain", "imu restarted");
}

void handleExport() {
  server.sendHeader("Content-Disposition", "attachment; filename=\"gsr_ppg_imu_data.csv\"");
  server.sendHeader("Connection", "close");
  server.setContentLength(CONTENT_LENGTH_UNKNOWN);
  server.send(200, "text/csv", "");

  server.sendContent("Time(ms),GSR,EchemTimeS,EchemValue,EchemCurrent,EchemVoltage,EchemADCmV,IR,RED,Pitch,Roll,ACC_X,ACC_Y,ACC_Z,GYRO_X,GYRO_Y,GYRO_Z\r\n");

  uint16_t startIndex = logCount == MAX_LOG_SAMPLES ? logHead : 0;

  for (uint16_t i = 0; i < logCount; i++) {
    uint16_t idx = (startIndex + i) % MAX_LOG_SAMPLES;
    Sample &s = logBuf[idx];

    String line = "";

    line += String(s.t);
    line += ",";

    if (!isnan(s.gsr)) line += String(s.gsr, 3);
    line += ",";

    if (!isnan(s.echemTimeS)) line += String(s.echemTimeS, 3);
    line += ",";

    if (!isnan(s.echemValue)) line += String(s.echemValue, 6);
    line += ",";

    if (!isnan(s.echemCurrent)) line += String(s.echemCurrent, 6);
    line += ",";

    if (!isnan(s.echemVoltage)) line += String(s.echemVoltage, 6);
    line += ",";

    if (!isnan(s.echemAdcMv)) line += String(s.echemAdcMv, 6);
    line += ",";

    line += String(s.ir);
    line += ",";
    line += String(s.red);
    line += ",";
    line += String(s.pitch, 2);
    line += ",";
    line += String(s.roll, 2);
    line += ",";
    line += String(s.ax);
    line += ",";
    line += String(s.ay);
    line += ",";
    line += String(s.az);
    line += ",";
    line += String(s.gx);
    line += ",";
    line += String(s.gy);
    line += ",";
    line += String(s.gz);
    line += "\r\n";

    server.sendContent(line);
  }

  server.sendContent("");
}

String scanI2C() {
  String result = "";

  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);
    uint8_t error = Wire.endTransmission();

    if (error == 0) {
      result += "0x";
      if (address < 16) result += "0";
      result += String(address, HEX);
      result += " ";
    }
  }

  if (result.length() == 0) {
    result = "No I2C device found";
  }

  return result;
}

void handleDebug() {
  String html = "<html><head><meta charset='UTF-8'><title>Debug</title></head><body>";
  html += "<h1>Debug</h1>";

  html += "<h2>I2C</h2>";
  html += "<p>I2C devices: ";
  html += scanI2C();
  html += "</p>";

  html += "<p>MAX30100 expected address: 0x57</p>";
  html += "<p>MPU6050 expected address: 0x68</p>";

  html += "<h2>WiFi</h2>";
  html += "<p>AP SSID: ";
  html += ssid;
  html += "</p>";
  html += "<p>AP IP: ";
  html += WiFi.softAPIP().toString();
  html += "</p>";
  html += "<p>STA status: ";
  html += WiFi.status() == WL_CONNECTED ? "CONNECTED" : "DISCONNECTED";
  html += "</p>";
  html += "<p>STA IP: ";
  html += WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : "--";
  html += "</p>";
  html += "<p>PC bridge URL: ";
  html += PC_BRIDGE_URL;
  html += "</p>";

  html += "<p>MAX30100 status: ";
  html += sensorOk ? "OK" : "NOT FOUND";
  html += "</p>";

  html += "<p>IMU status: ";
  html += imuOk ? "OK" : "NOT FOUND";
  html += "</p>";

  html += "<p>IMU read status: ";
  html += imuReadOk ? "OK" : "FAILED";
  html += "</p>";

  html += "<p>IMU WHO_AM_I: 0x";
  html += String(imuWhoAmI, HEX);
  html += "</p>";

  html += "<h2>GSR Push</h2>";
  html += "<p>Push endpoint: /push_gsr?v=1.234</p>";

  html += "<p>Latest GSR: ";
  if (isnan(latestGSR)) html += "null";
  else html += String(latestGSR, 3);
  html += "</p>";

  html += "<p>GSR samples from Python: ";
  html += String(gsrSampleCount);
  html += "</p>";

  html += "<p>GSR age: ";
  html += String(latestGSRMs == 0 ? 0 : millis() - latestGSRMs);
  html += " ms</p>";

  html += "<h2>Electrochemical / Nanostat Push</h2>";
  html += "<p>Push endpoint: /push_echem?t=1.23&i=-0.05&v=100&adc=1232.49</p>";

  html += "<p>Latest echem value: ";
  if (isnan(latestEchemValue)) html += "null";
  else html += String(latestEchemValue, 6);
  html += "</p>";

  html += "<p>Latest echem time_s: ";
  if (isnan(latestEchemTimeS)) html += "null";
  else html += String(latestEchemTimeS, 3);
  html += "</p>";

  html += "<p>Latest echem current: ";
  if (isnan(latestEchemCurrent)) html += "null";
  else html += String(latestEchemCurrent, 6);
  html += "</p>";

  html += "<p>Latest echem voltage: ";
  if (isnan(latestEchemVoltage)) html += "null";
  else html += String(latestEchemVoltage, 6);
  html += "</p>";

  html += "<p>Latest echem ADC mV: ";
  if (isnan(latestEchemAdcMv)) html += "null";
  else html += String(latestEchemAdcMv, 6);
  html += "</p>";

  html += "<p>Echem samples from Python: ";
  html += String(echemSampleCount);
  html += "</p>";

  html += "<p>Echem buffered points: ";
  html += String(echemPointCount);
  html += " / ";
  html += String(MAX_ECHEM_POINTS);
  html += "</p>";

  html += "<p>Echem age: ";
  html += String(latestEchemMs == 0 ? 0 : millis() - latestEchemMs);
  html += " ms</p>";

  html += "<p><a href='/restartimu'>Restart IMU</a></p>";
  html += "<p><a href='/'>Back</a></p>";
  html += "</body></html>";

  server.send(200, "text/html", html);
}

// ================= setup =================

void setup() {
  Serial.begin(115200);
  delay(1000);

  Serial.println();
  Serial.println("Starting GSR + MAX30100 + MPU6050 web monitor");

  Wire.begin(SDA_PIN, SCL_PIN);

  // 100 kHz is more stable for the shared I2C bus.
  Wire.setClock(100000UL);

  imuOk = initMPUDirect();

  Serial.print("IMU init: ");
  Serial.println(imuOk ? "OK" : "FAILED");

  Serial.print("IMU WHO_AM_I: 0x");
  Serial.println(imuWhoAmI, HEX);

  if (imuOk) {
    imuReadOk = readIMUData();
    Serial.print("IMU first read: ");
    Serial.println(imuReadOk ? "OK" : "FAILED");
  }

  sensorOk = sensor.begin();

  Serial.print("MAX30100 sensor: ");
  Serial.println(sensorOk ? "OK" : "NOT FOUND");

  if (sensorOk) {
    sensor.setMode(MAX30100_MODE_SPO2_HR);
    sensor.setLedsCurrent(IR_LED_CURRENT, RED_LED_CURRENT);
    sensor.setLedsPulseWidth(PULSE_WIDTH);
    sensor.setSamplingRate(SAMPLING_RATE);
    sensor.setHighresModeEnabled(HIGHRES_MODE);
    sensor.resetFifo();

    Serial.println("MAX30100 configured to SPO2_HR mode");
  }

  WiFi.setTxPower(WIFI_POWER_19_5dBm);
  WiFi.mode(WIFI_AP_STA);
  WiFi.softAP(ssid, password);

  Serial.println("Access Point Started");
  Serial.print("SSID: ");
  Serial.println(ssid);
  Serial.println("Password: <hidden>");
  Serial.print("AP IP Address: ");
  Serial.println(WiFi.softAPIP());

  if (strlen(staSsid) > 0) {
    Serial.println("Scanning WiFi before STA connect...");
    int networkCount = WiFi.scanNetworks();
    bool targetFound = false;

    if (networkCount <= 0) {
      Serial.println("No WiFi networks found during scan.");
    } else {
      for (int i = 0; i < networkCount; i++) {
        String foundSsid = WiFi.SSID(i);
        Serial.print("WiFi scan: ");
        Serial.print(foundSsid);
        Serial.print(" RSSI=");
        Serial.print(WiFi.RSSI(i));
        Serial.print(" enc=");
        Serial.println((int)WiFi.encryptionType(i));

        if (foundSsid == staSsid) {
          targetFound = true;
        }
      }
    }

    Serial.print("Target STA SSID found: ");
    Serial.println(targetFound ? "YES" : "NO");
    Serial.print("Connecting to STA WiFi: ");
    Serial.println(staSsid);

    if (USE_STATIC_STA_IP) {
      bool staticIpOk = WiFi.config(staLocalIP, staGateway, staSubnet, staDns);
      Serial.print("STA static IP config: ");
      Serial.println(staticIpOk ? "OK" : "FAILED");
      Serial.print("Requested STA IP: ");
      Serial.println(staLocalIP);
    }

    WiFi.begin(staSsid, staPassword);

    uint32_t staStartMs = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - staStartMs < WIFI_STA_CONNECT_TIMEOUT_MS) {
      delay(250);
      Serial.print(".");
    }
    Serial.println();

    if (WiFi.status() == WL_CONNECTED) {
      Serial.print("STA connected, IP Address: ");
      Serial.println(WiFi.localIP());
    } else {
      Serial.println("STA connect failed or timed out; AP mode still active.");
    }
  } else {
    Serial.println("STA WiFi not configured; AP mode only.");
  }

  server.on("/", handleRoot);
  server.on("/data", handleData);
  server.on("/push_gsr", handlePushGSR);
  server.on("/push_echem", handlePushEchem);
  server.on("/start", handleStart);
  server.on("/pause", handlePause);
  server.on("/clear", handleClear);
  server.on("/restartimu", handleRestartIMU);
  server.on("/export", handleExport);
  server.on("/debug", handleDebug);

  server.begin();

  Serial.println("Web server started");
  Serial.println();

  Serial.println("Time(ms)\tGSR\tIR\tRED\tPitch\tRoll\tACC_X\tACC_Y\tACC_Z\tGYRO_X\tGYRO_Y\tGYRO_Z");
}

// ================= loop =================

void loop() {
  unsigned long currentMillis = millis();

  server.handleClient();

  if (collecting) {
    if (sensorOk) {
      sensor.update();

      if (currentMillis - tsLastPPG >= PPG_READ_PERIOD_MS) {
        uint16_t ir = 0;
        uint16_t red = 0;

        while (sensor.getRawValues(&ir, &red)) {
          latestIR = ir;
          latestRed = red;
          ppgSampleCount++;
          lastPPGSampleMs = currentMillis;
        }

        tsLastPPG = currentMillis;
      }
    }

    if (imuOk && currentMillis - tsLastIMU >= IMU_READ_PERIOD_MS) {
      imuReadOk = readIMUData();
      tsLastIMU = currentMillis;
    }

    if (currentMillis - tsLastLog >= LOG_PERIOD_MS) {
      addLogSample();
      tsLastLog = currentMillis;
    }

    if (currentMillis - tsLastPrint >= SERIAL_PRINT_PERIOD_MS) {
      Serial.print(currentMillis);
      Serial.print("\t");

      if (isnan(latestGSR)) {
        Serial.print("nan");
      } else {
        Serial.print(latestGSR, 3);
      }
      Serial.print("\t");

      Serial.print(latestIR);
      Serial.print("\t");

      Serial.print(latestRed);
      Serial.print("\t");

      Serial.print(pitch, 2);
      Serial.print("\t");

      Serial.print(roll, 2);
      Serial.print("\t");

      Serial.print(ax);
      Serial.print("\t");

      Serial.print(ay);
      Serial.print("\t");

      Serial.print(az);
      Serial.print("\t");

      Serial.print(gx);
      Serial.print("\t");

      Serial.print(gy);
      Serial.print("\t");

      Serial.println(gz);

      tsLastPrint = currentMillis;
    }
  }

  delay(1);
}
