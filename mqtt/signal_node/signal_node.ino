// signal_node: an ESP32 lineside signal that follows the layout over MQTT.
//
// It never talks to the command station. dccex_mqtt_bridge.py does that and publishes
// retained topics; this node subscribes to the ones it needs and shows a signal on the
// board's onboard RGB LED (or a WS2812 signal head on any pin):
//
//   RED            MAIN track power off, or any loco emergency-stopped
//   YELLOW         the protected turnout is thrown (route diverging)
//   GREEN          power on, turnout closed: clear
//   dark blink     the protected turnout just changed
//   flashing RED   no word from the layout: Wi-Fi, broker, bridge or command station is down
//
// Subscribes:  layout/power/main, layout/turnout/<SIGNAL_TURNOUT>, layout/loco/+,
//              layout/bridge/status
// Publishes:   layout/node/<NODE_NAME>/status  online / offline (Last Will, retained)
//              layout/node/<NODE_NAME>/diag    {"boots":..,"reason":"..","uptime_s":..,"heap":..,"rssi":..}
//                                              on connect and every 60 s (retained)
//              layout/node/<NODE_NAME>/aspect  RED / YELLOW / GREEN / UNKNOWN (retained)
//
// Board: any ESP32 (tested target: ESP32-S3 DevKitC-1, RGB on GPIO 48).
// Arduino settings for the S3: "ESP32S3 Dev Module", USB CDC On Boot: Enabled.
// Library: PubSubClient (Nick O'Leary), from the Library Manager.
// Copy secrets.example.h to secrets.h and fill in your Wi-Fi and broker.

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <Preferences.h>
#include "secrets.h"

#define NODE_NAME      "sig2"     // unique per node
#define SIGNAL_TURNOUT 2          // the turnout this signal protects
#define RGB_PIN        48         // onboard WS2812 (38 on DevKitC-1 v1.1)
#define PREFIX         "layout"
#define BRIGHT         40         // 0-255; WS2812s are blinding at full power

WiFiClient plain;
WiFiClientSecure tls;
PubSubClient mqtt;
Preferences prefs;

// What the node knows. -1 = not heard yet.
int powerMain = -1;               // 1 on, 0 off
int turnoutThrown = -1;           // 1 thrown, 0 closed
bool bridgeOnline = false;
const int MAX_LOCOS = 16;
int estopCab[MAX_LOCOS];          // cabs currently emergency-stopped (0 = free slot)
unsigned long blinkUntil = 0;
unsigned long lastDiag = 0;
uint32_t boots = 0;
String base;                      // layout/node/<name>

void rgb(int r, int g, int b) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  rgbLedWrite(RGB_PIN, r, g, b);
#else
  neopixelWrite(RGB_PIN, r, g, b);
#endif
}

bool anyEstop() {
  for (int i = 0; i < MAX_LOCOS; i++) if (estopCab[i]) return true;
  return false;
}

void setEstop(int cab, bool on) {
  int freeSlot = -1;
  for (int i = 0; i < MAX_LOCOS; i++) {
    if (estopCab[i] == cab) { if (!on) estopCab[i] = 0; return; }
    if (!estopCab[i] && freeSlot < 0) freeSlot = i;
  }
  if (on && freeSlot >= 0) estopCab[freeSlot] = cab;
}

// 0 red, 1 yellow, 2 green, 3 unknown
int aspect() {
  if (!mqtt.connected() || !bridgeOnline || powerMain < 0 || turnoutThrown < 0) return 3;
  if (powerMain == 0 || anyEstop()) return 0;
  return turnoutThrown ? 1 : 2;
}

const char *aspectName(int a) {
  static const char *n[] = {"RED", "YELLOW", "GREEN", "UNKNOWN"};
  return n[a];
}

void onMessage(char *topic, byte *payload, unsigned int len) {
  char msg[160];
  len = len < sizeof(msg) - 1 ? len : sizeof(msg) - 1;
  memcpy(msg, payload, len);
  msg[len] = 0;
  String t(topic);
  String tTurnout = String(PREFIX "/turnout/") + SIGNAL_TURNOUT;

  if (t == PREFIX "/power/main") {
    powerMain = strcmp(msg, "ON") == 0 ? 1 : 0;
  } else if (t == tTurnout) {
    int thrown = strcmp(msg, "T") == 0 ? 1 : 0;
    if (turnoutThrown >= 0 && thrown != turnoutThrown) blinkUntil = millis() + 200;
    turnoutThrown = thrown;
  } else if (t == PREFIX "/bridge/status") {
    bridgeOnline = strcmp(msg, "online") == 0;
  } else if (t.startsWith(PREFIX "/loco/")) {
    // layout/loco/<cab> carries JSON: {"speed": 0, "dir": "F", "estop": true, "functions": 1}
    String rest = t.substring(strlen(PREFIX "/loco/"));
    if (rest.indexOf('/') < 0) {
      bool e = strstr(msg, "\"estop\": true") || strstr(msg, "\"estop\":true");
      setEstop(rest.toInt(), e);
    }
  }
}

void publishDiag() {
  char j[160];
  snprintf(j, sizeof j, "{\"boots\":%lu,\"reason\":\"%s\",\"uptime_s\":%lu,\"heap\":%lu,\"rssi\":%d}",
           (unsigned long)boots, resetReason(), millis() / 1000, (unsigned long)ESP.getFreeHeap(), WiFi.RSSI());
  mqtt.publish((base + "/diag").c_str(), j, true);
}

const char *resetReason() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_SW: return "software";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "watchdog";
    case ESP_RST_BROWNOUT: return "brownout";
    default: return "other";
  }
}

bool connectMqtt() {
  String will = base + "/status";
  bool ok = mqtt.connect(NODE_NAME, MQTT_USER, MQTT_PASS, will.c_str(), 1, true, "offline");
  if (!ok) {
    Serial.printf("MQTT connect failed, state %d\n", mqtt.state());
    return false;
  }
  mqtt.publish(will.c_str(), "online", true);
  mqtt.subscribe(PREFIX "/power/main");
  mqtt.subscribe((String(PREFIX "/turnout/") + SIGNAL_TURNOUT).c_str());
  mqtt.subscribe(PREFIX "/loco/+");
  mqtt.subscribe(PREFIX "/bridge/status");
  publishDiag();
  lastDiag = millis();
  Serial.println("MQTT connected");
  return true;
}

void setup() {
  Serial.begin(115200);
  rgb(BRIGHT, 0, 0);
  prefs.begin("node", false);
  boots = prefs.getUInt("boots", 0) + 1;
  prefs.putUInt("boots", boots);
  base = String(PREFIX "/node/") + NODE_NAME;

  WiFi.mode(WIFI_STA);
  WiFi.setHostname(NODE_NAME);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  if (MQTT_PORT == 8883) {
    tls.setCACert(MQTT_CA);
    mqtt.setClient(tls);
  } else {
    mqtt.setClient(plain);
  }
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setCallback(onMessage);
  Serial.printf("%s: boot %lu (%s)\n", NODE_NAME, (unsigned long)boots, resetReason());
}

void loop() {
  static unsigned long lastTry = 0, lostAt = 0;
  static int shown = -1;
  static int published = -1;

  if (WiFi.status() == WL_CONNECTED) {
    if (!mqtt.connected() && millis() - lastTry > 5000) {
      lastTry = millis();
      tls.stop();                 // start each TLS attempt from a clean socket
      plain.stop();
      if (!connectMqtt()) bridgeOnline = false;
      published = -1;             // republish the aspect after a reconnect
    }
    mqtt.loop();
    if (mqtt.connected() && millis() - lastDiag >= 60000) {
      lastDiag = millis();
      publishDiag();
    }
    lostAt = 0;
  } else {
    // ESP32 core 3.x doesn't always rejoin by itself after a drop (e.g. reason 8, when the
    // access point changes channel), so after 15 s without Wi-Fi, ask it to.
    if (!lostAt) lostAt = millis();
    else if (millis() - lostAt > 15000) {
      Serial.println("Wi-Fi lost for 15 s: reconnecting");
      WiFi.reconnect();
      lostAt = millis();
    }
  }

  int a = aspect();
  if (a != published && mqtt.connected()) {
    if (mqtt.publish((base + "/aspect").c_str(), aspectName(a), true)) published = a;
  }
  // Write the LED only when what it shows changes. Writing a WS2812 on every pass of
  // loop() (tens of thousands a second) starves the Wi-Fi/TLS interrupts and trips the
  // interrupt watchdog (found in the hardware test, 28 Nov).
  if (millis() < blinkUntil) {
    if (shown != -2) rgb(0, 0, 0);
    shown = -2;                   // force a redraw after the blink
  } else if (a == 3) {
    bool on = (millis() / 500) % 2;   // flashing red: no word from the layout
    int want = on ? 30 : 31;          // 30 = lit, 31 = dark
    if (shown != want) rgb(on ? BRIGHT : 0, 0, 0);
    shown = want;
  } else if (a != shown) {
    if (a == 0) rgb(BRIGHT, 0, 0);
    else if (a == 1) rgb(BRIGHT, BRIGHT * 5 / 8, 0);
    else rgb(0, BRIGHT, 0);
    shown = a;
  }
}
