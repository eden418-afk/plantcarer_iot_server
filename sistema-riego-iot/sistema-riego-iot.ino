#include <Wire.h>

#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <OneWire.h>
#include <DallasTemperature.h>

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
// Pines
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

// =========================
// Variables de pantalla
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
// Calibración sensores
// =========================
// Humedad: 4095 seco, 1275 muy mojado
const int HUMEDAD_SECO = 4095;
const int HUMEDAD_MOJADO = 1275;

// Luz: ~250 oscuro, ~2555 luz fuerte
const int LUZ_OSCURO = 250;
const int LUZ_CLARO = 2555;

// =========================
// Umbrales iniciales
// =========================
int UMBRAL_HUMEDAD = 30;
int UMBRAL_LUZ = 20;

// =========================
// Tiempos de riego
// =========================
unsigned long RELAY_ON_DURATION = 3000;
unsigned long RELAY_WAIT_DURATION = 5000;

// =========================
// Estado del relevador
// =========================
unsigned long relayStartTime = 0;
unsigned long relayWaitTime = 0;
bool relayOn = false;
bool waiting = false;

// =========================
// Funciones auxiliares
// =========================
int leerHumedadPorcentaje() {
  int lectura = analogRead(pinSensorHumedad);
  int porcentaje = map(lectura, HUMEDAD_SECO, HUMEDAD_MOJADO, 0, 100);
  return constrain(porcentaje, 0, 100);
}

int leerLuzPorcentaje() {
  int lectura = analogRead(pinSensorLuz);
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

void controlLED(int luz) {
  if (luz < UMBRAL_LUZ) {
    digitalWrite(pinLED, HIGH);
  } else {
    digitalWrite(pinLED, LOW);
  }
}

void controlRelay(int humedad) {
  // Con tu transistor, HIGH = ON, LOW = OFF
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

void readSerialCommands() {
  if (Serial.available() <= 0) {
    return;
  }

  String input = Serial.readStringUntil('\n');
  input.trim();

  if (input.startsWith("HUM=")) {
    int newValue = input.substring(4).toInt();
    if (newValue >= 0 && newValue <= 100) {
      UMBRAL_HUMEDAD = newValue;
      Serial.print("UMBR HUM: ");
      Serial.println(UMBRAL_HUMEDAD);
    }
  }
  else if (input.startsWith("LUZ=")) {
    int newValue = input.substring(4).toInt();
    if (newValue >= 0 && newValue <= 100) {
      UMBRAL_LUZ = newValue;
      Serial.print("UMBR LUZ: ");
      Serial.println(UMBRAL_LUZ);
    }
  }
  else if (input.startsWith("R_ON=")) {
    unsigned long newValue = input.substring(5).toInt();
    if (newValue >= 100 && newValue <= 30000) {
      RELAY_ON_DURATION = newValue;
      Serial.print("REL ON: ");
      Serial.print(RELAY_ON_DURATION);
      Serial.println(" ms");
    }
  }
  else if (input.startsWith("R_WAIT=")) {
    unsigned long newValue = input.substring(7).toInt();
    if (newValue >= 100 && newValue <= 60000) {
      RELAY_WAIT_DURATION = newValue;
      Serial.print("REL WAIT: ");
      Serial.print(RELAY_WAIT_DURATION);
      Serial.println(" ms");
    }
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

  // Estado inicial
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

  delay(1000);
}

void loop() {
  int porcentajeHumedad = leerHumedadPorcentaje();
  int porcentajeLuz = leerLuzPorcentaje();
  float temperatura = leerTemperaturaC();

  controlLED(porcentajeLuz);
  controlRelay(porcentajeHumedad);
  actualizarDisplay(porcentajeHumedad, porcentajeLuz, temperatura);
  readSerialCommands();

  delay(100);
}