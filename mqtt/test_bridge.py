"""Tests for dccex_mqtt_bridge.py with no broker and no command station: python test_bridge.py

MQTT is replaced by a recorder and the station by a small TCP server on this computer.
"""
import socket
import threading
import time
import types

import dccex_mqtt_bridge as b

published, sent = [], []
b.mq.publish = lambda topic, payload, qos=0, retain=False: published.append((topic, str(payload)))


def check(ok, what):
    print("ok  " if ok else "FAIL", what)
    if not ok:
        raise SystemExit(1)


def wait_for(cond, secs=5):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def status():
    return [p for topic, p in published if topic == "layout/bridge/status"]


# ---- a bad command must be ignored, not raised: raising ends paho's network thread ----------
real_send, b.send = b.send, sent.append
for bad in ("40", "null", "[1]", '"F"', "true", '{"speed":null}', '{"speed":[1]}', '{"speed":Infinity}', "junk", ""):
    b.on_message(None, None, types.SimpleNamespace(topic="layout/loco/3/set", payload=bad.encode()))
    check(sent == [], f"loco set {bad!r} is ignored")
b.on_message(None, None, types.SimpleNamespace(topic="layout/loco/3/set", payload=b'{"speed":40,"dir":"F"}'))
check(sent == ["<t 3 40 1>"], "a good loco command still goes out")
b.send = real_send

# ---- bridge/status follows the station ------------------------------------------------------
server = socket.create_server(("127.0.0.1", 0))
b.PORT = f"socket://127.0.0.1:{server.getsockname()[1]}"
b.SILENT_AFTER = 1.0
b.CURRENT_EVERY = 0.2
client = types.SimpleNamespace(publish=b.mq.publish, subscribe=lambda topic: None)
b.on_connect(client, None, None, types.SimpleNamespace(is_failure=False), None)
check(status() == ["offline"], "broker up, no station yet: offline")

threading.Thread(target=b.station_loop, daemon=True).start()
conn, _ = server.accept()
time.sleep(0.6)
check(status() == ["offline"], "link open but the station says nothing: still offline")
conn.sendall(b"<p1><iDCC-EX V-5.6.6 / MEGA / EX8874 G-1>")
check(wait_for(lambda: status()[-1] == "online"), "the station answers: online")
conn.close()
check(wait_for(lambda: status()[-1] == "offline"), "the station closes the link: offline")

conn, _ = server.accept()
conn.sendall(b"<p1>")
check(wait_for(lambda: status()[-1] == "online"), "it comes back: online")
check(wait_for(lambda: status()[-1] == "offline"), "it goes silent with the link still open: offline")
print("ALL PASS")
