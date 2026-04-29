#include <Wire.h>

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <ArduinoJson.h>
#include <DallasTemperature.h>
#include <HTTPClient.h>
#include <OneWire.h>
#include <Preferences.h>
#include <WiFi.h>

// =========================
// Network settings
// =========================
const char* WIFI_SSID = "Paradoxa software";
const char* WIFI_PASSWORD = "Paradoxa739";
const char* SERVER_BASE_URL = "http://192.168.51.108:5000";
const char* DEVICE_CODE = "STATION_API_TEST";
const char* FIRMWARE_VERSION = "1.0.0";

const unsigned long WIFI_RETRY_INTERVAL_MS = 5000;
const unsigned long DEFAULT_TELEMETRY_INTERVAL_MS = 15000;
const unsigned long MAX_SYNC_RETRY_INTERVAL_MS = 60000;
const uint16_t HTTP_TIMEOUT_MS = 4000;
const char* CONFIG_PREFS_NAMESPACE = "plantcfg";
const char* PREF_KEY_HUMIDITY = "hum_thr";
const char* PREF_KEY_LIGHT = "light_thr";
const char* PREF_KEY_RELAY_ON = "irr_on";
const char* PREF_KEY_RELAY_WAIT = "irr_wait";
const char* PREF_KEY_CONFIG_VERSION = "cfg_ver";

// =========================
// OLED
// =========================
#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_RESET -1

Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, OLED_RESET);

const int OLED_SDA = 8;
const int OLED_SCL = 9;

// =========================
// Pins
// =========================
const int pinSensorHumedad = 4;
const int pinSensorTemp = 5;
const int pinSensorLuz = 6;
const int pinRelay = 7;
const int pinLED = 10;

// =========================
// DS18B20
// =========================
OneWire oneWire(pinSensorTemp);
DallasTemperature ds18b20(&oneWire);
Preferences preferences;

// =========================
// Display state
// =========================
int currentPage = 0;
unsigned long lastPageChange = 0;
const unsigned long PAGE_DURATION = 4200;

const int DISPLAY_PAGINA_GENERAL = 0;
const int DISPLAY_PAGINA_HUMEDAD = 1;
const int DISPLAY_PAGINA_LUZ = 2;

const int DISPLAY_COLUMNA_IZQUIERDA = 0;
const int DISPLAY_COLUMNA_DERECHA = 64;

const int DISPLAY_FILA_1 = 0;
const int DISPLAY_FILA_2 = 16;
const int DISPLAY_FILA_3 = 32;
const int DISPLAY_FILA_4 = 48;

// =========================
// Sensor calibration
// =========================
const int HUMEDAD_SECO = 4095;
const int HUMEDAD_MOJADO = 1275;

const int LUZ_OSCURO = 250;
const int LUZ_CLARO = 2555;

// =========================
// Runtime config
// =========================
int UMBRAL_HUMEDAD = 30;
int UMBRAL_LUZ = 20;

unsigned long RELAY_ON_DURATION = 3000;
unsigned long RELAY_WAIT_DURATION = 5000;

// =========================
// Relay state
// =========================
unsigned long relayStartTime = 0;
unsigned long relayWaitTime = 0;
bool relayOn = false;
bool waiting = false;

// =========================
// Sync state
// =========================
struct DeviceConfig {
  int humidityThreshold;
  int lightThreshold;
  unsigned long relayOnDurationMs;
  unsigned long relayWaitDurationMs;
  unsigned long configVersion;
};

struct PendingRemoteConfig {
  bool hasValue;
  DeviceConfig config;
};

struct PendingConfigStatus {
  bool hasValue;
  unsigned long configVersion;
  String result;
  String message;
};

PendingRemoteConfig pendingRemoteConfig = { false, { 0, 0, 0, 0, 0 } };
PendingConfigStatus pendingConfigStatus = { false, 0, "", "" };

unsigned long lastWifiAttemptAt = 0;
unsigned long lastTelemetrySentAt = 0;
unsigned long telemetryIntervalMs = DEFAULT_TELEMETRY_INTERVAL_MS;
unsigned long scheduledSyncIntervalMs = DEFAULT_TELEMETRY_INTERVAL_MS;
unsigned long currentConfigVersion = 1;
uint8_t consecutiveSyncFailures = 0;

// =========================
// Helpers
// =========================
int leerHumedadRaw() {
  return analogRead(pinSensorHumedad);
}

int humedadPorcentajeDesdeRaw(int lectura) {
  int porcentaje = map(lectura, HUMEDAD_SECO, HUMEDAD_MOJADO, 0, 100);
  return constrain(porcentaje, 0, 100);
}

int leerLuzRaw() {
  return analogRead(pinSensorLuz);
}

int luzPorcentajeDesdeRaw(int lectura) {
  int porcentaje = map(lectura, LUZ_OSCURO, LUZ_CLARO, 0, 100);
  return constrain(porcentaje, 0, 100);
}

float leerTemperaturaC() {
  ds18b20.requestTemperatures();
  float temperatura = ds18b20.getTempCByIndex(0);

  if (temperatura == DEVICE_DISCONNECTED_C) {
    return -127.0;
  }

  return temperatura;
}

bool validateConfigValues(int humidityThreshold, int lightThreshold, unsigned long relayOnDurationMs, unsigned long relayWaitDurationMs) {
  return humidityThreshold >= 0
    && humidityThreshold <= 100
    && lightThreshold >= 0
    && lightThreshold <= 100
    && relayOnDurationMs >= 100
    && relayOnDurationMs <= 30000
    && relayWaitDurationMs >= 100
    && relayWaitDurationMs <= 60000;
}

bool saveConfigToPrefs(
  int humidityThreshold,
  int lightThreshold,
  unsigned long relayOnDurationMs,
  unsigned long relayWaitDurationMs,
  unsigned long configVersion
) {
  if (!validateConfigValues(humidityThreshold, lightThreshold, relayOnDurationMs, relayWaitDurationMs)) {
    return false;
  }

  if (!preferences.begin(CONFIG_PREFS_NAMESPACE, false)) {
    Serial.println("CFG PREF OPEN ERR");
    return false;
  }

  bool ok = true;
  ok = preferences.putInt(PREF_KEY_HUMIDITY, humidityThreshold) > 0 && ok;
  ok = preferences.putInt(PREF_KEY_LIGHT, lightThreshold) > 0 && ok;
  ok = preferences.putULong(PREF_KEY_RELAY_ON, relayOnDurationMs) > 0 && ok;
  ok = preferences.putULong(PREF_KEY_RELAY_WAIT, relayWaitDurationMs) > 0 && ok;
  ok = preferences.putULong(PREF_KEY_CONFIG_VERSION, configVersion) > 0 && ok;
  preferences.end();

  Serial.println(ok ? "CFG PREF SAVED" : "CFG PREF SAVE ERR");
  return ok;
}

bool applyConfigNow(
  int humidityThreshold,
  int lightThreshold,
  unsigned long relayOnDurationMs,
  unsigned long relayWaitDurationMs,
  unsigned long configVersion = 0,
  bool persistConfig = true
) {
  if (!validateConfigValues(humidityThreshold, lightThreshold, relayOnDurationMs, relayWaitDurationMs)) {
    Serial.println("ERR CFG INVALID");
    return false;
  }

  currentConfigVersion = configVersion > 0 ? configVersion : currentConfigVersion;
  UMBRAL_HUMEDAD = humidityThreshold;
  UMBRAL_LUZ = lightThreshold;
  RELAY_ON_DURATION = relayOnDurationMs;
  RELAY_WAIT_DURATION = relayWaitDurationMs;

  Serial.print("CFG OK HUM=");
  Serial.print(UMBRAL_HUMEDAD);
  Serial.print(" LUZ=");
  Serial.print(UMBRAL_LUZ);
  Serial.print(" R_ON=");
  Serial.print(RELAY_ON_DURATION);
  Serial.print(" R_WAIT=");
  Serial.println(RELAY_WAIT_DURATION);
  Serial.print(" CFG_V=");
  Serial.println(currentConfigVersion);

  if (persistConfig) {
    saveConfigToPrefs(
      UMBRAL_HUMEDAD,
      UMBRAL_LUZ,
      RELAY_ON_DURATION,
      RELAY_WAIT_DURATION,
      currentConfigVersion
    );
  }

  return true;
}

bool loadConfigFromPrefs() {
  if (!preferences.begin(CONFIG_PREFS_NAMESPACE, true)) {
    Serial.println("CFG PREF OPEN ERR");
    return false;
  }

  bool hasStoredConfig = preferences.isKey(PREF_KEY_HUMIDITY)
    && preferences.isKey(PREF_KEY_LIGHT)
    && preferences.isKey(PREF_KEY_RELAY_ON)
    && preferences.isKey(PREF_KEY_RELAY_WAIT);

  if (!hasStoredConfig) {
    preferences.end();
    Serial.println("CFG PREF DEFAULT");
    return false;
  }

  DeviceConfig storedConfig = {
    preferences.getInt(PREF_KEY_HUMIDITY, UMBRAL_HUMEDAD),
    preferences.getInt(PREF_KEY_LIGHT, UMBRAL_LUZ),
    preferences.getULong(PREF_KEY_RELAY_ON, RELAY_ON_DURATION),
    preferences.getULong(PREF_KEY_RELAY_WAIT, RELAY_WAIT_DURATION),
    preferences.getULong(PREF_KEY_CONFIG_VERSION, currentConfigVersion)
  };
  preferences.end();

  if (!validateConfigValues(
    storedConfig.humidityThreshold,
    storedConfig.lightThreshold,
    storedConfig.relayOnDurationMs,
    storedConfig.relayWaitDurationMs
  )) {
    Serial.println("CFG PREF INVALID");
    return false;
  }

  bool loaded = applyConfigNow(
    storedConfig.humidityThreshold,
    storedConfig.lightThreshold,
    storedConfig.relayOnDurationMs,
    storedConfig.relayWaitDurationMs,
    storedConfig.configVersion,
    false
  );
  if (loaded) {
    Serial.println("CFG PREF LOADED");
  }
  return loaded;
}

bool canApplyRemoteConfigNow() {
  return !relayOn && !waiting;
}

bool sameConfigValues(const DeviceConfig& config) {
  return config.humidityThreshold == UMBRAL_HUMEDAD
    && config.lightThreshold == UMBRAL_LUZ
    && config.relayOnDurationMs == RELAY_ON_DURATION
    && config.relayWaitDurationMs == RELAY_WAIT_DURATION;
}

void queueConfigStatus(unsigned long configVersion, const String& result, const String& message) {
  if (configVersion == 0) {
    return;
  }

  pendingConfigStatus.hasValue = true;
  pendingConfigStatus.configVersion = configVersion;
  pendingConfigStatus.result = result;
  pendingConfigStatus.message = message;
}

void clearPendingConfigStatus() {
  pendingConfigStatus.hasValue = false;
  pendingConfigStatus.configVersion = 0;
  pendingConfigStatus.result = "";
  pendingConfigStatus.message = "";
}

String configEndpoint() {
  return String(SERVER_BASE_URL) + "/api/v1/devices/" + DEVICE_CODE + "/config";
}

String configAppliedEndpoint() {
  return String(SERVER_BASE_URL) + "/api/v1/devices/" + DEVICE_CODE + "/config/applied";
}

String telemetryEndpoint() {
  return String(SERVER_BASE_URL) + "/api/v1/telemetry";
}

void controlLED(int luz) {
  if (luz < UMBRAL_LUZ) {
    digitalWrite(pinLED, HIGH);
  } else {
    digitalWrite(pinLED, LOW);
  }
}

void controlRelay(int humedad) {
  if (!relayOn && !waiting && humedad < UMBRAL_HUMEDAD) {
    relayOn = true;
    relayStartTime = millis();
    digitalWrite(pinRelay, HIGH);
  }

  if (relayOn && millis() - relayStartTime >= RELAY_ON_DURATION) {
    relayOn = false;
    waiting = true;
    relayWaitTime = millis();
    digitalWrite(pinRelay, LOW);
  }

  if (waiting && millis() - relayWaitTime >= RELAY_WAIT_DURATION) {
    waiting = false;
  }
}

void actualizarDisplay(int humedad, int luz, float temperatura) {
  if (millis() - lastPageChange >= PAGE_DURATION) {
    lastPageChange = millis();
    currentPage = (currentPage + 1) % 3;
  }

  display.clearDisplay();
  display.setTextColor(WHITE);
  display.setTextWrap(false);

  if (currentPage == DISPLAY_PAGINA_GENERAL) {
    display.setTextSize(1);
    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_1);
    display.print("Valores Generales");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_2);
    display.print("Hum: ");
    display.print(humedad);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_DERECHA, DISPLAY_FILA_2);
    display.print("Luz: ");
    display.print(luz);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_3);
    display.print("Temp: ");
    if (temperatura <= -100.0) {
      display.print("ERR");
    } else {
      display.print(temperatura, 1);
      display.print(" C");
    }

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_4);
    display.print("Riego: ");
    display.print(relayOn ? "ON" : "OFF");
  }
  else if (currentPage == DISPLAY_PAGINA_HUMEDAD) {
    display.setTextSize(1);
    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_1);
    display.print("Humedad");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_2);
    display.print("Hum: ");
    display.print(humedad);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_DERECHA, DISPLAY_FILA_2);
    display.print("Umbr: ");
    display.print(UMBRAL_HUMEDAD);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_3);
    display.print("ON: ");
    display.print(RELAY_ON_DURATION / 1000);
    display.print("s");

    display.setCursor(DISPLAY_COLUMNA_DERECHA, DISPLAY_FILA_3);
    display.print("WAIT: ");
    display.print(RELAY_WAIT_DURATION / 1000);
    display.print("s");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_4);
    display.print("Riego: ");
    display.print(relayOn ? "ON" : (waiting ? "WAIT" : "OFF"));
  }
  else if (currentPage == DISPLAY_PAGINA_LUZ) {
    display.setTextSize(1);
    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_1);
    display.print("Luz");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_2);
    display.print("Luz: ");
    display.print(luz);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_DERECHA, DISPLAY_FILA_2);
    display.print("Umbr: ");
    display.print(UMBRAL_LUZ);
    display.print("%");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_3);
    display.print("LED: ");
    display.print(digitalRead(pinLED) ? "ON" : "OFF");

    display.setCursor(DISPLAY_COLUMNA_IZQUIERDA, DISPLAY_FILA_4);
    display.print("Estado: ");
    display.print(luz < UMBRAL_LUZ ? "Oscuro" : "Claro");
  }

  display.display();
}

void connectWifiIfNeeded() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  if (millis() - lastWifiAttemptAt < WIFI_RETRY_INTERVAL_MS) {
    return;
  }

  lastWifiAttemptAt = millis();
  WiFi.disconnect();
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  Serial.print("WIFI TRY ");
  Serial.println(WIFI_SSID);
}

bool readRoundedIntField(JsonVariantConst node, const char* key, int& output) {
  JsonVariantConst value = node[key];
  if (value.isNull()) {
    return false;
  }

  if (value.is<int>() || value.is<long>() || value.is<short>()) {
    output = value.as<int>();
    return true;
  }

  if (value.is<float>() || value.is<double>()) {
    float numeric = value.as<float>();
    output = (int)(numeric >= 0 ? numeric + 0.5f : numeric - 0.5f);
    return true;
  }

  if (value.is<const char*>()) {
    const char* text = value.as<const char*>();
    if (text == nullptr || text[0] == '\0') {
      return false;
    }
    output = (int)(String(text).toFloat() + 0.5f);
    return true;
  }

  return false;
}

bool readUnsignedLongField(JsonVariantConst node, const char* key, unsigned long& output) {
  JsonVariantConst value = node[key];
  if (value.isNull()) {
    return false;
  }

  if (value.is<unsigned long>() || value.is<unsigned int>() || value.is<long>() || value.is<int>()) {
    long numeric = value.as<long>();
    if (numeric < 0) {
      return false;
    }
    output = (unsigned long)numeric;
    return true;
  }

  if (value.is<float>() || value.is<double>()) {
    float numeric = value.as<float>();
    if (numeric < 0) {
      return false;
    }
    output = (unsigned long)(numeric + 0.5f);
    return true;
  }

  if (value.is<const char*>()) {
    const char* text = value.as<const char*>();
    if (text == nullptr || text[0] == '\0') {
      return false;
    }
    long numeric = String(text).toInt();
    if (numeric < 0) {
      return false;
    }
    output = (unsigned long)numeric;
    return true;
  }

  return false;
}

bool parseConfigFields(JsonVariantConst configNode, DeviceConfig& outConfig) {
  if (configNode.isNull()) {
    return false;
  }

  int humidityThreshold = -1;
  int lightThreshold = -1;
  unsigned long relayOnDurationMs = 0;
  unsigned long relayWaitDurationMs = 0;
  unsigned long configVersion = 0;

  bool ok = readRoundedIntField(configNode, "humidity_threshold", humidityThreshold)
    && readRoundedIntField(configNode, "light_threshold", lightThreshold)
    && readUnsignedLongField(configNode, "irrigation_on_ms", relayOnDurationMs)
    && readUnsignedLongField(configNode, "irrigation_wait_ms", relayWaitDurationMs)
    && readUnsignedLongField(configNode, "config_version", configVersion);

  if (!ok) {
    return false;
  }

  outConfig.humidityThreshold = humidityThreshold;
  outConfig.lightThreshold = lightThreshold;
  outConfig.relayOnDurationMs = relayOnDurationMs;
  outConfig.relayWaitDurationMs = relayWaitDurationMs;
  outConfig.configVersion = configVersion;

  return validateConfigValues(
    outConfig.humidityThreshold,
    outConfig.lightThreshold,
    outConfig.relayOnDurationMs,
    outConfig.relayWaitDurationMs
  ) && outConfig.configVersion > 0;
}

bool parseConfigVariant(JsonVariantConst configNode, DeviceConfig& outConfig) {
  if (parseConfigFields(configNode, outConfig)) {
    Serial.print("CFG RX v");
    Serial.print(outConfig.configVersion);
    Serial.print(" HUM=");
    Serial.print(outConfig.humidityThreshold);
    Serial.print(" LUZ=");
    Serial.print(outConfig.lightThreshold);
    Serial.print(" R_ON=");
    Serial.print(outConfig.relayOnDurationMs);
    Serial.print(" R_WAIT=");
    Serial.println(outConfig.relayWaitDurationMs);
    return true;
  }

  JsonVariantConst desiredStateNode = configNode["desired_state_json"];
  if (parseConfigFields(desiredStateNode, outConfig)) {
    Serial.println("CFG USING desired_state_json");
    Serial.print("CFG RX v");
    Serial.print(outConfig.configVersion);
    Serial.print(" HUM=");
    Serial.print(outConfig.humidityThreshold);
    Serial.print(" LUZ=");
    Serial.print(outConfig.lightThreshold);
    Serial.print(" R_ON=");
    Serial.print(outConfig.relayOnDurationMs);
    Serial.print(" R_WAIT=");
    Serial.println(outConfig.relayWaitDurationMs);
    return true;
  }

  Serial.println("CFG FIELD ERR");
  if (!configNode.isNull()) {
    serializeJson(configNode, Serial);
    Serial.println();
  }
  return false;
}

bool postConfigStatus(unsigned long configVersion, const String& result, const String& message) {
  if (WiFi.status() != WL_CONNECTED) {
    return false;
  }

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(configAppliedEndpoint());
  http.addHeader("Content-Type", "application/json");

  StaticJsonDocument<512> doc;
  doc["config_version"] = configVersion;
  doc["result"] = result;
  if (message.length() > 0) {
    doc["message"] = message;
  }
  JsonObject appliedValues = doc.createNestedObject("applied_values");
  appliedValues["humidity_threshold"] = UMBRAL_HUMEDAD;
  appliedValues["light_threshold"] = UMBRAL_LUZ;
  appliedValues["irrigation_on_ms"] = RELAY_ON_DURATION;
  appliedValues["irrigation_wait_ms"] = RELAY_WAIT_DURATION;

  String body;
  serializeJson(doc, body);

  int httpCode = http.POST(body);
  http.end();

  if (httpCode >= 200 && httpCode < 300) {
    Serial.print("CFG STATUS OK ");
    Serial.println(result);
    return true;
  }

  if (httpCode >= 400 && httpCode < 500) {
    Serial.print("CFG STATUS DROP ");
    Serial.println(httpCode);
    return true;
  }

  Serial.print("CFG STATUS ERR ");
  Serial.println(httpCode);
  return false;
}

bool flushPendingConfigStatus() {
  if (!pendingConfigStatus.hasValue) {
    return true;
  }

  bool completed = postConfigStatus(
    pendingConfigStatus.configVersion,
    pendingConfigStatus.result,
    pendingConfigStatus.message
  );
  if (completed) {
    clearPendingConfigStatus();
  }
  return completed;
}

void noteSyncAttemptResult(bool success) {
  if (success) {
    consecutiveSyncFailures = 0;
    scheduledSyncIntervalMs = telemetryIntervalMs;
    return;
  }

  if (consecutiveSyncFailures < 10) {
    consecutiveSyncFailures++;
  }

  unsigned long retryMs = telemetryIntervalMs + (unsigned long)consecutiveSyncFailures * 5000UL;
  scheduledSyncIntervalMs = retryMs > MAX_SYNC_RETRY_INTERVAL_MS ? MAX_SYNC_RETRY_INTERVAL_MS : retryMs;
}

void queueOrApplyRemoteConfig(const DeviceConfig& config) {
  if (!validateConfigValues(
      config.humidityThreshold,
      config.lightThreshold,
      config.relayOnDurationMs,
      config.relayWaitDurationMs
    )) {
    Serial.println("ERR REMOTE CFG INVALID");
    return;
  }

  if (config.configVersion < currentConfigVersion) {
    Serial.println("REMOTE CFG STALE");
    queueConfigStatus(config.configVersion, "error", "Revision obsoleta frente al estado local.");
    flushPendingConfigStatus();
    return;
  }

  if (config.configVersion == currentConfigVersion && sameConfigValues(config)) {
    Serial.println("REMOTE CFG ALREADY APPLIED");
    queueConfigStatus(config.configVersion, "ok", "Revision ya aplicada localmente.");
    flushPendingConfigStatus();
    return;
  }

  if (canApplyRemoteConfigNow()) {
    if (applyConfigNow(
      config.humidityThreshold,
      config.lightThreshold,
      config.relayOnDurationMs,
      config.relayWaitDurationMs,
      config.configVersion
    )) {
      queueConfigStatus(config.configVersion, "ok", "Revision aplicada y persistida.");
      flushPendingConfigStatus();
    } else {
      queueConfigStatus(config.configVersion, "error", "No fue posible aplicar la revision solicitada.");
      flushPendingConfigStatus();
    }
    return;
  }

  pendingRemoteConfig.hasValue = true;
  pendingRemoteConfig.config = config;
  queueConfigStatus(config.configVersion, "deferred", "Revision en cola hasta terminar el ciclo activo.");
  flushPendingConfigStatus();
  Serial.println("REMOTE CFG QUEUED");
}

void processPendingRemoteConfig() {
  if (!pendingRemoteConfig.hasValue || !canApplyRemoteConfigNow()) {
    return;
  }

  if (applyConfigNow(
    pendingRemoteConfig.config.humidityThreshold,
    pendingRemoteConfig.config.lightThreshold,
    pendingRemoteConfig.config.relayOnDurationMs,
    pendingRemoteConfig.config.relayWaitDurationMs,
    pendingRemoteConfig.config.configVersion
  )) {
    pendingRemoteConfig.hasValue = false;
    queueConfigStatus(pendingRemoteConfig.config.configVersion, "ok", "Revision aplicada tras finalizar el ciclo activo.");
    flushPendingConfigStatus();
  }
}

bool fetchPendingConfig() {
  if (WiFi.status() != WL_CONNECTED) {
    return false;
  }

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(configEndpoint());

  int httpCode = http.GET();
  if (httpCode < 200 || httpCode >= 300) {
    Serial.print("CFG GET ERR ");
    Serial.println(httpCode);
    http.end();
    return false;
  }

  String response = http.getString();
  http.end();

  StaticJsonDocument<1024> doc;
  DeserializationError error = deserializeJson(doc, response);
  if (error) {
    Serial.print("CFG JSON ERR ");
    Serial.println(error.c_str());
    return false;
  }

  if (!(doc["ok"] | false)) {
    return false;
  }

  JsonObjectConst data = doc["data"].as<JsonObjectConst>();
  if (!(data["pending_apply"] | false)) {
    return true;
  }

  DeviceConfig nextConfig;
  if (!parseConfigVariant(data["config"], nextConfig)) {
    Serial.println("CFG PAYLOAD INVALID");
    unsigned long invalidVersion = data["config"]["config_version"] | 0;
    queueConfigStatus(invalidVersion, "rejected", "Payload de configuracion invalido o fuera de rango.");
    flushPendingConfigStatus();
    return false;
  }

  queueOrApplyRemoteConfig(nextConfig);
  return true;
}

bool postTelemetry(int humedad, int luz, float temperatura, int humedadRaw, int luzRaw) {
  if (WiFi.status() != WL_CONNECTED) {
    return false;
  }

  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.begin(telemetryEndpoint());
  http.addHeader("Content-Type", "application/json");

  StaticJsonDocument<768> doc;
  doc["device_code"] = DEVICE_CODE;
  doc["firmware_version"] = FIRMWARE_VERSION;
  doc["soil_humidity_pct"] = humedad;
  doc["soil_humidity_raw"] = humedadRaw;
  doc["light_level_pct"] = luz;
  doc["light_level_raw"] = luzRaw;
  doc["temperature_c"] = temperatura;
  doc["relay_on"] = relayOn;
  doc["waiting"] = waiting;
  doc["irrigation_state"] = relayOn ? "on" : (waiting ? "wait" : "off");
  doc["led_on"] = digitalRead(pinLED) == HIGH;
  doc["water_level_pct"] = nullptr;
  doc["battery_pct"] = nullptr;
  doc["wifi_rssi"] = WiFi.RSSI();
  doc["uptime_ms"] = millis();
  doc["config_version_applied"] = currentConfigVersion;
  JsonObject effectiveConfig = doc.createNestedObject("effective_config");
  effectiveConfig["config_version"] = currentConfigVersion;
  effectiveConfig["humidity_threshold"] = UMBRAL_HUMEDAD;
  effectiveConfig["light_threshold"] = UMBRAL_LUZ;
  effectiveConfig["irrigation_on_ms"] = RELAY_ON_DURATION;
  effectiveConfig["irrigation_wait_ms"] = RELAY_WAIT_DURATION;

  String body;
  serializeJson(doc, body);

  int httpCode = http.POST(body);
  if (httpCode < 200 || httpCode >= 300) {
    Serial.print("TEL ERR ");
    Serial.println(httpCode);
    http.end();
    return false;
  }

  String response = http.getString();
  http.end();

  StaticJsonDocument<1536> responseDoc;
  DeserializationError error = deserializeJson(responseDoc, response);
  if (error) {
    Serial.print("TEL JSON ERR ");
    Serial.println(error.c_str());
    return false;
  }

  if (!(responseDoc["ok"] | false)) {
    Serial.println("TEL RESP NOK");
    return false;
  }

  JsonObjectConst data = responseDoc["data"].as<JsonObjectConst>();
  telemetryIntervalMs = data["poll_after_ms"] | DEFAULT_TELEMETRY_INTERVAL_MS;

  bool pendingApply = data["pending_apply"] | false;
  if (!pendingApply) {
    return true;
  }

  DeviceConfig nextConfig;
  if (parseConfigVariant(data["config_pending"], nextConfig)) {
    queueOrApplyRemoteConfig(nextConfig);
    return true;
  }

  return fetchPendingConfig();
}

void handleSyncTasks(int humedad, int luz, float temperatura, int humedadRaw, int luzRaw) {
  connectWifiIfNeeded();

  if (millis() - lastTelemetrySentAt < scheduledSyncIntervalMs) {
    return;
  }

  if (WiFi.status() != WL_CONNECTED) {
    lastTelemetrySentAt = millis();
    noteSyncAttemptResult(false);
    return;
  }

  lastTelemetrySentAt = millis();
  flushPendingConfigStatus();
  bool syncOk = postTelemetry(humedad, luz, temperatura, humedadRaw, luzRaw);
  noteSyncAttemptResult(syncOk);
}

void readSerialCommands() {
  if (Serial.available() <= 0) {
    return;
  }

  String input = Serial.readStringUntil('\n');
  input.trim();

  if (input.startsWith("HUM=")) {
    int newValue = input.substring(4).toInt();
    applyConfigNow(newValue, UMBRAL_LUZ, RELAY_ON_DURATION, RELAY_WAIT_DURATION);
  }
  else if (input.startsWith("LUZ=")) {
    int newValue = input.substring(4).toInt();
    applyConfigNow(UMBRAL_HUMEDAD, newValue, RELAY_ON_DURATION, RELAY_WAIT_DURATION);
  }
  else if (input.startsWith("R_ON=")) {
    unsigned long newValue = input.substring(5).toInt();
    applyConfigNow(UMBRAL_HUMEDAD, UMBRAL_LUZ, newValue, RELAY_WAIT_DURATION);
  }
  else if (input.startsWith("R_WAIT=")) {
    unsigned long newValue = input.substring(7).toInt();
    applyConfigNow(UMBRAL_HUMEDAD, UMBRAL_LUZ, RELAY_ON_DURATION, newValue);
  }
  else {
    Serial.println("ERR UNK COMM.");
  }
}

void setup() {
  Serial.begin(115200);

  Wire.begin(OLED_SDA, OLED_SCL);

  if (!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    Serial.println("ERR DIS");
    while (true) { }
  }

  ds18b20.begin();

  pinMode(pinRelay, OUTPUT);
  pinMode(pinLED, OUTPUT);

  digitalWrite(pinRelay, LOW);
  digitalWrite(pinLED, LOW);

  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(WHITE);
  display.setCursor(0, 0);
  display.println("Sistema de riego");
  display.setCursor(0, 16);
  display.println("Iniciando...");
  display.display();

  loadConfigFromPrefs();
  WiFi.mode(WIFI_STA);

  delay(1000);
}

void loop() {
  int humedadRaw = leerHumedadRaw();
  int luzRaw = leerLuzRaw();
  int porcentajeHumedad = humedadPorcentajeDesdeRaw(humedadRaw);
  int porcentajeLuz = luzPorcentajeDesdeRaw(luzRaw);
  float temperatura = leerTemperaturaC();

  controlLED(porcentajeLuz);
  controlRelay(porcentajeHumedad);
  processPendingRemoteConfig();
  handleSyncTasks(porcentajeHumedad, porcentajeLuz, temperatura, humedadRaw, luzRaw);
  actualizarDisplay(porcentajeHumedad, porcentajeLuz, temperatura);
  readSerialCommands();

  delay(100);
}
