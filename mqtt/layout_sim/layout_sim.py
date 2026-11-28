"""Layout simulator for the demo layout: the "physical world" for the connected layout.

It follows the command station through the bridge (dccex_mqtt_bridge.py): each train
moves at the speed and direction its cab is set to, and takes the route the turnouts
are set for. It publishes what real sensors on the layout would see, so signal,
crossing, speedometer and panel nodes can be built and tested with no layout at all.

    python layout_sim.py                 # uses layout.json next to this file
    python layout_sim.py my_layout.json

Same broker settings as the bridge: PW_MQTT_HOST, PW_MQTT_PORT, PW_MQTT_USER,
PW_MQTT_PASS, PW_MQTT_CA, LAYOUT_PREFIX.

Reads (from the bridge):
  layout/loco/<cab>          {"speed": 0-126, "dir": "F"|"R", "estop": bool}
  layout/turnout/<id>        C / T
Publishes:
  layout/block/<block>                1 / 0              occupancy (retained)
  layout/sim/ir/<sensor>              {"covered":true,"t_ms":123456.7}   (retained)
  layout/sim/rfid/<reader>            {"uid":"04A1225B","t_ms":...}      each tag as it passes
  layout/sim/train/<name>             {"cab":1225,"mph":32.5,"blocks":["B2"],...}  twice a second (retained)
  layout/sim/event                    {"type":"bumper"|"runthrough","train":..}
  layout/sim/status                   online / offline (Last Will)
  layout/sim/layout                   the layout.json it's running (retained), for panels
Commands:
  layout/sim/reset/set                put every train back at its start

t_ms is the simulator's own clock in milliseconds. Use it, not the time a message
arrives, for anything timed (a speedometer), since MQTT delivery adds jitter.
"""
import json
import os
import sys
import threading
import time

import paho.mqtt.client as mqtt

from layout_model import Layout

PREFIX = os.environ.get("LAYOUT_PREFIX", "layout").strip("/")
MQ_HOST = os.environ.get("PW_MQTT_HOST", "127.0.0.1")
MQ_CA = os.environ.get("PW_MQTT_CA", "")
MQ_PORT = int(os.environ.get("PW_MQTT_PORT", "8883" if MQ_CA else "1883"))
MQ_USER = os.environ.get("PW_MQTT_USER", "")
MQ_PASS = os.environ.get("PW_MQTT_PASS", "")
TICK = 0.002            # seconds per step: 2 ms keeps a 1 s speed trap reading within 0.2 %

path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "layout.json")
lay = Layout.load(path)
lock = threading.Lock()
by_cab = {t.cab: t for t in lay.trains.values()}


def t(*parts):
    return "/".join((PREFIX,) + parts)


def on_connect(c, userdata, flags, rc, props=None):
    if rc != 0:
        print("MQTT connect failed:", rc)
        return
    c.publish(t("sim", "status"), "online", qos=1, retain=True)
    with open(path) as f:
        c.publish(t("sim", "layout"), f.read(), retain=True)
    c.subscribe(t("loco", "+"))
    c.subscribe(t("turnout", "+"))
    c.subscribe(t("sim", "reset", "set"))
    with lock:                                   # publish the whole state once
        for blk, v in lay.block_state.items():
            c.publish(t("block", blk), "1" if v else "0", retain=True)
    print(f"MQTT connected to {MQ_HOST}:{MQ_PORT}")


def on_message(c, userdata, msg):
    parts = msg.topic.split("/")[len(PREFIX.split("/")):]
    payload = msg.payload.decode(errors="replace").strip()
    with lock:
        if parts[0] == "loco" and len(parts) == 2 and parts[1].isdigit():
            tr = by_cab.get(int(parts[1]))
            if not tr:
                return
            try:
                j = json.loads(payload)
            except ValueError:
                return
            tr.step = 0 if j.get("estop") else int(j.get("speed", 0))
            tr.want_forward = j.get("dir", "F") != "R"
            if j.get("estop"):
                tr.mph = 0.0                     # an e-stop stops dead
        elif parts[0] == "turnout" and len(parts) == 2 and parts[1].isdigit():
            if payload in ("C", "T"):
                lay.set_turnout(int(parts[1]), payload == "T")
        elif parts[:2] == ["sim", "reset"]:
            for tr in lay.trains.values():
                tr.reset()
            print("reset")


mq = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"layout-sim-{os.getpid()}")
if MQ_USER:
    mq.username_pw_set(MQ_USER, MQ_PASS)
if MQ_CA:
    mq.tls_set(ca_certs=MQ_CA)
mq.will_set(t("sim", "status"), "offline", qos=1, retain=True)
mq.on_connect = on_connect
mq.on_message = on_message
mq.connect_async(MQ_HOST, MQ_PORT)
mq.loop_start()

print(f"{lay.data.get('name', 'layout')}: {len(lay.segs)} segments, {len(lay.trains)} trains, "
      f"blocks {', '.join(lay.blocks)}")
last_report = 0.0
last_trains = {}
next_tick = time.monotonic()
try:
    while True:
        now = time.monotonic()
        steps = 0
        out = []
        with lock:
            while next_tick <= now and steps < 50:      # catch up if we fell behind, a little
                for e in lay.step(TICK):
                    e["t_ms"] = round(lay.time * 1000, 1)
                    out.append(e)
                next_tick += TICK
                steps += 1
            if steps == 50:
                next_tick = now                         # badly behind: don't try to catch up
            report = now - last_report >= 0.5
            if report:
                last_report = now
                trains = {n: {"cab": tr.cab, "name": tr.title, "mph": round(abs(tr.mph), 1),
                              "dir": "F" if tr.want_forward else "R",
                              "blocks": lay.blocks_of(tr),
                              "head": [tr.head_seg, round(tr.head_off, 2)],
                              "stopped_by": tr.stopped_by}
                          for n, tr in lay.trains.items()}
        for e in out:
            if e["type"] == "block":
                mq.publish(t("block", e["block"]), "1" if e["occupied"] else "0", retain=True)
                print(f"{e['t_ms']:>10.1f} block {e['block']} {'occupied' if e['occupied'] else 'clear'}")
            elif e["type"] == "ir":
                mq.publish(t("sim", "ir", e["sensor"]), json.dumps({"covered": e["covered"], "t_ms": e["t_ms"]}), retain=True)
            elif e["type"] == "rfid":
                mq.publish(t("sim", "rfid", e["reader"]), json.dumps({"uid": e["uid"], "t_ms": e["t_ms"]}))
                print(f"{e['t_ms']:>10.1f} rfid {e['reader']} {e['uid']}")
            else:
                mq.publish(t("sim", "event"), json.dumps(e))
                print(f"{e['t_ms']:>10.1f} {e['type']}: {e['train']} at {e['segment']}")
        if report:
            for n, j in trains.items():
                if j != last_trains.get(n):
                    mq.publish(t("sim", "train", n), json.dumps(j), retain=True)
                    last_trains[n] = j
        time.sleep(max(0.0, next_tick - time.monotonic()))
except KeyboardInterrupt:
    pass
finally:
    mq.publish(t("sim", "status"), "offline", qos=1, retain=True).wait_for_publish(2)
    mq.loop_stop()
