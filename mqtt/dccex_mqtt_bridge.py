"""DCC-EX to MQTT bridge: one connection to the command station, any number of MQTT nodes.

The EX-CommandStation tells every client about every change (<p> power, <H> turnouts,
<l> locos). This bridge holds ONE connection to it, turns those broadcasts into retained
MQTT topics, and turns MQTT "/set" messages back into DCC-EX commands. Cheap ESP32s around
the layout subscribe to the topics they care about and never talk to the station at all.

Topics (prefix "layout", change with LAYOUT_PREFIX). State is retained, so a node that
boots late gets the current state at once:

  layout/bridge/status          online / offline (Last Will). Online means the bridge is
                                running AND the command station is answering it
  layout/cs/info                DCC-EX V-5.6.6 / MEGA / EX8874 G-...
  layout/power/main             ON / OFF          (also .../prog, .../join)
  layout/turnout/<id>           C / T             (closed / thrown)
  layout/turnout/<id>/name      the EXRAIL description, e.g. Siding
  layout/loco/<cab>             {"speed":55,"dir":"F","estop":false,"functions":17}
  layout/loco/<cab>/f<n>        0 / 1             (F0..F28, one topic each)
  layout/current/main           mA, or SHORT      (also .../prog; not retained)
  layout/cs/diag                <* ... *> diagnostic lines (not retained)

Commands (not retained; send them from a node, a panel, n8n or mosquitto_pub):

  layout/power/set              ON / OFF / JOIN
  layout/turnout/<id>/set       T / C  (or THROW / CLOSE / 1 / 0)
  layout/loco/<cab>/set         {"speed":40,"dir":"F"}  or  STOP  or  ESTOP
  layout/loco/<cab>/f<n>/set    1 / 0
  layout/estop/set              anything: emergency stop all

Configuration (environment, same names as PanelWorks):
  DCCEX_PORT      socket://192.168.1.60:2560 (Wi-Fi), COM5 or /dev/ttyACM0 (USB)
                  default socket://127.0.0.1:2560 (the dccex_sim.py simulator)
  PW_MQTT_HOST, PW_MQTT_PORT (1883, or 8883 for TLS), PW_MQTT_USER, PW_MQTT_PASS,
  PW_MQTT_CA      path to the broker's CA certificate; setting it turns TLS on
  LAYOUT_PREFIX   default "layout"

  pip install paho-mqtt pyserial      (both come with panelworks[all])
  python dccex_mqtt_bridge.py
"""
import json
import os
import re
import sys
import threading
import time

import paho.mqtt.client as mqtt
import serial

PORT = os.environ.get("DCCEX_PORT", "socket://127.0.0.1:2560")
PREFIX = os.environ.get("LAYOUT_PREFIX", "layout").strip("/")
MQ_HOST = os.environ.get("PW_MQTT_HOST", "127.0.0.1")
MQ_CA = os.environ.get("PW_MQTT_CA", "")
MQ_PORT = int(os.environ.get("PW_MQTT_PORT", "8883" if MQ_CA else "1883"))
MQ_USER = os.environ.get("PW_MQTT_USER", "")
MQ_PASS = os.environ.get("PW_MQTT_PASS", "")
CURRENT_EVERY = 2.0          # seconds between <JI> polls
SILENT_AFTER = 10.0          # no answer from the station for this long: treat the link as lost
MAX_FN = 28

lock = threading.Lock()
link = None                  # the open serial/socket link to the station
station_up = False           # the station has answered on the present link
power = {"A": None, "B": None, "join": None}
locos = {}                   # cab -> (speed_byte, functions)
last = {}                    # topic -> last payload published (publish only on change)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def t(*parts):
    return "/".join([PREFIX] + [str(p) for p in parts])


# ---- MQTT ------------------------------------------------------------------------------

mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"dccex-bridge-{os.getpid()}")
if MQ_USER:
    mq.username_pw_set(MQ_USER, MQ_PASS)
if MQ_CA:
    mq.tls_set(ca_certs=MQ_CA)
mq.will_set(t("bridge", "status"), "offline", qos=1, retain=True)


def pub(topic, payload, retain=True, force=False):
    payload = str(payload)
    if retain and not force and last.get(topic) == payload:
        return
    last[topic] = payload
    mq.publish(topic, payload, qos=0, retain=retain)


def station(up):
    """The command station started or stopped answering: say so on bridge/status.

    The retained power, turnout and loco topics are only as good as the station behind them,
    so a node that trusts them must hear "offline" when the station goes, not just the bridge.
    """
    global station_up
    if up != station_up:
        station_up = up
        mq.publish(t("bridge", "status"), "online" if up else "offline", qos=1, retain=True)


def on_connect(client, userdata, flags, reason, props):
    if reason.is_failure:
        log("MQTT refused:", reason)
        return
    log(f"MQTT connected to {MQ_HOST}:{MQ_PORT}")
    client.publish(t("bridge", "status"), "online" if station_up else "offline", qos=1, retain=True)
    for sub in ("power/set", "turnout/+/set", "loco/+/set", "loco/+/+/set", "estop/set"):
        client.subscribe(t(sub))
    last.clear()                       # republish everything on a (re)connect
    send("<s>")


def on_message(client, userdata, msg):
    parts = msg.topic.split("/")[len(PREFIX.split("/")):]
    body = msg.payload.decode(errors="replace").strip()
    up = body.upper()
    try:
        if parts == ["power", "set"]:
            cmd = {"ON": "<1>", "OFF": "<0>", "JOIN": "<1 JOIN>"}.get(up)
            if cmd:
                send(cmd)
        elif parts[0] == "turnout" and len(parts) == 3:
            st = {"T": 1, "THROW": 1, "THROWN": 1, "1": 1, "C": 0, "CLOSE": 0, "CLOSED": 0, "0": 0}.get(up)
            if st is not None:
                send(f"<T {int(parts[1])} {st}>")
        elif parts[0] == "loco" and len(parts) == 3:
            cab = int(parts[1])
            if up == "ESTOP":
                send(f"<t {cab} -1 {direction(cab)}>")
            elif up == "STOP":
                send(f"<t {cab} 0 {direction(cab)}>")
            else:
                j = json.loads(body)
                if not isinstance(j, dict):
                    raise ValueError('expected {"speed":40,"dir":"F"}, STOP or ESTOP')
                speed = max(-1, min(126, int(j.get("speed", 0))))
                d = j.get("dir")
                fwd = direction(cab) if d is None else (1 if str(d).upper().startswith("F") else 0)
                send(f"<t {cab} {speed} {fwd}>")
        elif parts[0] == "loco" and len(parts) == 4 and parts[2].startswith("f"):
            n = int(parts[2][1:])
            if 0 <= n <= 68:
                send(f"<F {int(parts[1])} {n} {1 if up in ('1', 'ON', 'TRUE') else 0}>")
        elif parts == ["estop", "set"]:
            send("<!>")
    except (ValueError, TypeError, OverflowError) as e:
        # Anything raised past here would end paho's network thread, and the bridge would go deaf.
        log(f"ignored {msg.topic} {body!r}: {e}")


def direction(cab):
    sb = locos.get(cab, (128, 0))[0]
    return 1 if sb & 0x80 else 0


mq.on_connect = on_connect
mq.on_message = on_message


# ---- the command station link ------------------------------------------------------------

def send(cmd):
    with lock:
        if link is None:
            return
        try:
            link.write((cmd + "\n").encode())
        except (OSError, serial.SerialException) as e:
            log("write failed:", e)


def reply(body):
    """One <...> message from the station."""
    if not body:
        return
    if body.startswith("*"):
        pub(t("cs", "diag"), body.strip("* "), retain=False)
        return
    if body.startswith("iDCC-EX"):
        pub(t("cs", "info"), body[1:])
        return
    op, args = body[0], body[1:].split()
    if op == "p" and body[1:2] in ("0", "1"):
        on, rest = body[1] == "1", body[2:].split()
        if len(rest) == 1 and rest[0] in ("A", "B"):
            power[rest[0]] = on
        elif not rest:
            power["A"] = power["B"] = on
            if not on:
                power["join"] = False
        elif rest == ["MAIN"]:
            power["A"], power["join"] = on, False
        elif rest == ["PROG"]:
            power["B"], power["join"] = on, False
        elif rest == ["JOIN"]:
            power["A"] = power["B"] = power["join"] = True
        for key, name in (("A", "main"), ("B", "prog"), ("join", "join")):
            if power[key] is not None:
                pub(t("power", name), "ON" if power[key] else "OFF")
    elif op == "l" and len(args) >= 4:
        cab, sb, fmap = int(args[0]), int(args[2]), int(args[3])
        old = locos.get(cab)
        locos[cab] = (sb, fmap)
        dcc = sb & 0x7F
        pub(t("loco", cab), json.dumps({"speed": 0 if dcc <= 1 else dcc - 1,
                                        "dir": "F" if sb & 0x80 else "R",
                                        "estop": dcc == 1, "functions": fmap}))
        for n in range(MAX_FN + 1):
            bit = (fmap >> n) & 1
            if old is None or ((old[1] >> n) & 1) != bit:
                pub(t("loco", cab, f"f{n}"), bit)
    elif op == "H" and len(args) == 2:
        pub(t("turnout", args[0]), "T" if args[1] == "1" else "C")
    elif body.startswith("jT"):
        m = re.match(r'jT\s+(\d+)\s+([CT])\s+"([^"]*)"', body)
        if m:
            pub(t("turnout", m.group(1)), m.group(2))
            if m.group(3):
                pub(t("turnout", m.group(1), "name"), m.group(3))
        else:
            ids = body[2:].split()
            if not (len(ids) == 2 and ids[1] == "X"):
                for tid in ids:
                    send(f"<JT {tid}>")
    elif body.startswith("jI"):
        ma = body[2:].split()
        for i, name in enumerate(("main", "prog")):
            if i < len(ma):
                pub(t("current", name), "SHORT" if ma[i] == "-1" else ma[i], retain=False)


def station_loop():
    global link
    buf = ""
    while True:
        try:
            s = serial.serial_for_url(PORT, baudrate=115200, timeout=0.2)
        except (OSError, serial.SerialException, ValueError) as e:
            log(f"no command station at {PORT} ({str(e)[:60]}) - retrying")
            time.sleep(3)
            continue
        with lock:
            link = s
        log(f"command station link open on {PORT}")
        time.sleep(0.3)
        for cmd in ["<s>", "<JT>"] + [f"<t {c}>" for c in locos]:
            send(cmd)
        next_poll = 0
        heard = time.monotonic()
        try:
            while True:
                if time.time() >= next_poll:
                    next_poll = time.time() + CURRENT_EVERY
                    send("<JI>")
                data = s.read(512)          # returns b"" on timeout; raises when the link drops
                if not data:
                    # A station that loses power doesn't close a Wi-Fi link, so silence counts too:
                    # it answers every <JI>.
                    if time.monotonic() - heard > SILENT_AFTER:
                        raise OSError(f"no answer for {SILENT_AFTER:g} s")
                    continue
                heard = time.monotonic()
                buf += data.decode(errors="replace")
                while True:
                    m = re.search(r"<([^<>]*)>", buf)
                    if not m:
                        buf = buf[-300:]
                        break
                    buf = buf[m.end():]
                    reply(m.group(1).strip())
                    station(True)
        except (OSError, serial.SerialException) as e:
            log("command station link lost:", str(e)[:80])
        with lock:
            link = None
        station(False)
        buf = ""
        try:
            s.close()
        except Exception:
            pass
        pub(t("cs", "info"), "", force=True)          # clears the retained info: station gone
        time.sleep(2)


def main():
    log(f"bridge: station {PORT}  ->  MQTT {MQ_HOST}:{MQ_PORT}  prefix {PREFIX}/")
    mq.connect_async(MQ_HOST, MQ_PORT, keepalive=30)
    mq.loop_start()
    try:
        station_loop()
    except KeyboardInterrupt:
        pass
    finally:
        mq.publish(t("bridge", "status"), "offline", qos=1, retain=True)
        mq.loop_stop()


if __name__ == "__main__":
    sys.exit(main())
