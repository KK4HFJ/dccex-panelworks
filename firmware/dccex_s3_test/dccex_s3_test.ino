// dccex_s3_test: an ESP32-S3 that answers the panel like an EX-CommandStation, over USB,
// and shows the result on its onboard RGB LED as a railroad signal.
//
// This is a bench stand-in for testing DCCEX.json on real hardware and a real serial port.
// It is NOT a command station (DCC-EX runs on a Mega or an ESP32-WROOM-32, not an S3) and it
// makes no DCC track signal. It speaks the same native <...> commands, in the same reply
// formats as CommandStation-EX 5.x (the subset the panel uses), and the signal shows what
// the "station" did with them. It protects the switch at turnout 2 (Siding):
//
//   RED     = stop: MAIN track power off, or Emergency Stop All (<!>) until a throttle moves
//   YELLOW  = turnout 2 thrown: route diverging into the siding
//   GREEN   = clear: power on, turnout 2 closed
//   one dark blink = any turnout command was accepted
//
// Optional: a plain LED + 330 ohm resistor on LED_PIN follows cab 3's F0 (headlight).
//
// Board: ESP32-S3 dev board with a WS2812 RGB LED (GPIO 48 on most DevKitC-1 boards,
// GPIO 38 on DevKitC-1 v1.1; check yours). Arduino IDE / arduino-cli settings:
//   Board "ESP32S3 Dev Module", USB CDC On Boot: Enabled (so Serial is the native USB port).
//
// Panel: set DCCEX_PORT to the S3's port (COM5, /dev/ttyACM0) and run
//   python -m panelworks DCCEX.json --mcp none

#define RGB_PIN 48       // onboard WS2812; 38 on DevKitC-1 v1.1
#define LED_PIN -1       // optional headlight LED for cab 3 F0; -1 = none
#define SIGNAL_TURNOUT 2 // the turnout the signal protects
#define TRIP_MA 5000

struct Loco { int cab; int code; unsigned long fn; int actual; };
struct Turnout { int id; int addr; int sub; bool closed; const char *desc; };

Loco locos[8];
int nLocos = 0;
Turnout turnouts[] = {
  {1, 25, 0, true, "Yard lead"},
  {2, 25, 1, true, "Siding"},
  {3, 25, 2, true, "Engine house"},
};
const int nTurnouts = sizeof(turnouts) / sizeof(turnouts[0]);
bool powerA = false, powerB = false, joined = false;
char buf[96];
int blen = 0;
bool inCmd = false;
unsigned long blinkUntil = 0;

void reply(const char *fmt, ...) {
  char out[160];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(out, sizeof out, fmt, ap);
  va_end(ap);
  Serial.print(out);
}

void rgb(int r, int g, int b) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  rgbLedWrite(RGB_PIN, r, g, b);
#else
  neopixelWrite(RGB_PIN, r, g, b);
#endif
}

Loco *findLoco(int cab, bool create) {
  for (int i = 0; i < nLocos; i++) if (locos[i].cab == cab) return &locos[i];
  if (!create || nLocos >= 8) return nullptr;
  locos[nLocos] = {cab, 128, 0, 0};
  return &locos[nLocos++];
}

bool headlightWanted() {
  Loco *l = findLoco(3, false);
  return powerA && l && (l->fn & 1);
}

// 0 = red, 1 = yellow, 2 = green
int aspect() {
  if (!powerA) return 0;
  for (int i = 0; i < nLocos; i++) if ((locos[i].code & 0x7F) == 1) return 0;   // e-stopped
  for (int i = 0; i < nTurnouts; i++)
    if (turnouts[i].id == SIGNAL_TURNOUT && !turnouts[i].closed) return 1;
  return 2;
}

void sendLoco(Loco *l) { reply("<l %d 0 %d %lu>\n", l->cab, l->code, l->fn); }

void sendPower() {
  reply("<p%d A>\n<p%d B>\n", powerA ? 1 : 0, powerB ? 1 : 0);
  if (!powerA && !powerB) reply("<p0>\n");
  else if (powerA && powerB) reply("<p1>\n");
  if (joined) reply("<p1 JOIN>\n");
  else {
    if (powerA) reply("<p1 MAIN>\n");
    if (powerB) reply("<p1 PROG>\n");
  }
}

int trackMa(bool main) {
  if (main ? !powerA : !powerB) return 0;
  if (!main && !joined) return random(0, 5);
  long ma = 18 + 6L * nLocos;
  for (int i = 0; i < nLocos; i++)
    ma += locos[i].actual * 36 / 10 + ((locos[i].fn & 1) ? 35 : 0) + ((locos[i].fn & 16) ? 60 : 0);
  return (int)ma + random(-6, 7);
}

// Split "t 3 55 1" into tokens; returns count.
int tokens(char *s, char *tok[], int max) {
  int n = 0;
  while (*s && n < max) {
    while (*s == ' ') s++;
    if (!*s) break;
    tok[n++] = s;
    while (*s && *s != ' ') s++;
    if (*s) *s++ = 0;
  }
  return n;
}

bool isInt(const char *s) {
  if (*s == '-') s++;
  if (!*s) return false;
  for (; *s; s++) if (*s < '0' || *s > '9') return false;
  return true;
}

void command(char *body) {
  char op = body[0];
  char *tok[8];
  // "1 MAIN", "JT 2", "t 3 55 1": the opcode is the first character, the rest are parameters
  int n = tokens(body + 1, tok, 8);
  if (op == 's') {
    // Like CommandStation-EX: version, power state, then every turnout's state, so a
    // panel that reconnects after this board resets picks up the real state.
    reply("<iDCC-EX V-5.6.6 / ESP32-S3 / BENCH-TEST G-s3test>\n");
    sendPower();
    for (int i = 0; i < nTurnouts; i++) reply("<H %d %d>\n", turnouts[i].id, turnouts[i].closed ? 0 : 1);
  } else if (op == '1' || op == '0') {
    bool on = op == '1';
    if (n == 0) { powerA = powerB = on; joined = false; }
    else if (!strcmp(tok[0], "MAIN")) { powerA = on; joined = joined && on; }
    else if (!strcmp(tok[0], "PROG")) { powerB = on; joined = false; }
    else if (!strcmp(tok[0], "JOIN") && on) { powerA = powerB = joined = true; }
    else { reply("<X>\n"); return; }
    sendPower();
  } else if (op == 't') {
    for (int i = 0; i < n; i++) if (!isInt(tok[i])) { reply("<X>\n"); return; }
    if (n == 1) {
      Loco *l = findLoco(atoi(tok[0]), false);
      if (l) sendLoco(l); else reply("<l %d -1 128 0>\n", atoi(tok[0]));
      return;
    }
    int k = n == 4 ? 1 : 0;   // old <t reg cab speed dir>
    if (n - k != 3) { reply("<X>\n"); return; }
    int cab = atoi(tok[k]), speed = atoi(tok[k + 1]), dir = atoi(tok[k + 2]);
    if (cab <= 0 || cab > 10239 || speed < -1 || speed > 126 || (dir != 0 && dir != 1)) { reply("<X>\n"); return; }
    Loco *l = findLoco(cab, true);
    if (!l) { reply("<X>\n"); return; }
    int dcc = speed < 0 ? 1 : (speed > 0 ? speed + 1 : 0);
    l->code = dcc + 128 * dir;
    if (speed < 0) l->actual = 0;
    sendLoco(l);
  } else if (op == 'F') {
    if (n != 3 || !isInt(tok[0]) || !isInt(tok[1]) || !isInt(tok[2])) { reply("<X>\n"); return; }
    int fn = atoi(tok[1]);
    if (fn < 0 || fn > 31) { reply("<X>\n"); return; }
    Loco *l = findLoco(atoi(tok[0]), true);
    if (!l) { reply("<X>\n"); return; }
    if (atoi(tok[2])) l->fn |= (1UL << fn); else l->fn &= ~(1UL << fn);
    sendLoco(l);
  } else if (op == '!') {
    for (int i = 0; i < nLocos; i++) {
      locos[i].code = (locos[i].code & 0x80) | 1;
      locos[i].actual = 0;
      sendLoco(&locos[i]);
    }
  } else if (op == 'T') {
    if (n == 0) {
      for (int i = 0; i < nTurnouts; i++) reply("<H %d %d>\n", turnouts[i].id, turnouts[i].closed ? 0 : 1);
      return;
    }
    if (n != 2 || !isInt(tok[0])) { reply("<X>\n"); return; }
    Turnout *t = nullptr;
    for (int i = 0; i < nTurnouts; i++) if (turnouts[i].id == atoi(tok[0])) t = &turnouts[i];
    if (!t) { reply("<X>\n"); return; }
    if (!strcmp(tok[1], "X")) {
      int st = t->closed ? 0 : 1;
      reply("<H %d DCC %d %d %d>\n<H %d %d %d %d>\n", t->id, t->addr, t->sub, st, t->id, t->addr, t->sub, st);
      return;
    }
    bool close;
    if (!strcmp(tok[1], "0") || !strcmp(tok[1], "C")) close = true;
    else if (!strcmp(tok[1], "1") || !strcmp(tok[1], "T")) close = false;
    else { reply("<X>\n"); return; }
    t->closed = close;
    blinkUntil = millis() + 200;   // a short dark blink: "command accepted"
    reply("<H %d %d>\n", t->id, close ? 0 : 1);
  } else if (op == 'J' && n >= 1) {
    char what = tok[0][0];
    if (what == 'T') {
      if (n == 1) {
        reply("<jT");
        for (int i = 0; i < nTurnouts; i++) reply(" %d", turnouts[i].id);
        reply(">\n");
        return;
      }
      for (int i = 0; i < nTurnouts; i++)
        if (turnouts[i].id == atoi(tok[1])) {
          reply("<jT %d %c \"%s\">\n", turnouts[i].id, turnouts[i].closed ? 'C' : 'T', turnouts[i].desc);
          return;
        }
      reply("<jT %s X>\n", tok[1]);
    } else if (what == 'R') {
      if (n == 1) reply("<jR 3>\n");
      else if (atoi(tok[1]) == 3) reply("<jR 3 \"S3 signal test\" \"Headlight/Bell/*Whistle\">\n");
      else reply("<jR %s \"\" \"\">\n", tok[1]);
    } else if (what == 'I') {
      reply("<jI %d %d>\n", trackMa(true), trackMa(false));
    } else if (what == 'G') {
      reply("<jG %d %d>\n", TRIP_MA, TRIP_MA);
    } else reply("<X>\n");
  } else if (op == '#') {
    reply("<# 8>\n");
  } else {
    reply("<X>\n");
  }
}

void setup() {
  Serial.begin(115200);
  if (LED_PIN >= 0) pinMode(LED_PIN, OUTPUT);
  rgb(40, 0, 0);
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '<') { inCmd = true; blen = 0; }
    else if (c == '>' && inCmd) {
      buf[blen] = 0;
      inCmd = false;
      char *b = buf;
      while (*b == ' ') b++;
      if (*b) command(b);
    } else if (inCmd && blen < (int)sizeof(buf) - 1) buf[blen++] = c;
  }

  // decoder momentum: actual speed creeps toward the set speed
  static unsigned long lastStep = 0;
  if (millis() - lastStep >= 200) {
    lastStep = millis();
    for (int i = 0; i < nLocos; i++) {
      int target = (locos[i].code & 0x7F) > 1 ? (locos[i].code & 0x7F) - 1 : 0;
      if (!powerA) target = 0;
      int d = target - locos[i].actual;
      locos[i].actual += d > 3 ? 3 : (d < -3 ? -3 : d);
    }
  }

  // Signal: update only when the aspect changes (WS2812 writes take time)
  static int shown = -1;
  int want = millis() < blinkUntil ? 3 : aspect();
  if (want != shown) {
    shown = want;
    if (want == 0) rgb(40, 0, 0);
    else if (want == 1) rgb(40, 25, 0);
    else if (want == 2) rgb(0, 40, 0);
    else rgb(0, 0, 0);
  }
  if (LED_PIN >= 0) digitalWrite(LED_PIN, headlightWanted() ? HIGH : LOW);
}
