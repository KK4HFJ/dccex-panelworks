# DCC-EX over MQTT: one bridge, many ESP32 nodes

Work in progress for the "connected layout" idea: cheap ESP32s around the layout, each running an
animation, all following the command station. They don't talk to the station. One bridge does that,
and the nodes subscribe to MQTT.

```
EX-CommandStation  <-- USB or Wi-Fi -->  dccex_mqtt_bridge.py  <-->  MQTT broker  <-->  ESP32 nodes
   (<...> protocol)                          (one connection)                         (signals, crossings, lights...)
```

## The bridge: `dccex_mqtt_bridge.py`

```bash
export DCCEX_PORT=socket://192.168.1.60:2560   # or COM5 / /dev/ttyACM0; default = the simulator
export PW_MQTT_HOST=192.168.1.10 PW_MQTT_USER=layout-bridge PW_MQTT_PASS=...
export PW_MQTT_CA=/path/ca.crt                  # turns on TLS (port 8883)
python dccex_mqtt_bridge.py
```

| Topic (retained unless noted) | Payload |
|---|---|
| `layout/bridge/status` | `online` / `offline` (Last Will). `online` means the command station is answering too |
| `layout/cs/info` | `DCC-EX V-5.6.6 / MEGA / EX8874 G-...` |
| `layout/power/main`, `.../prog`, `.../join` | `ON` / `OFF` |
| `layout/turnout/<id>` | `C` / `T` |
| `layout/turnout/<id>/name` | EXRAIL description |
| `layout/loco/<cab>` | `{"speed": 55, "dir": "F", "estop": false, "functions": 17}` |
| `layout/loco/<cab>/f<n>` | `0` / `1` (F0..F28) |
| `layout/current/main`, `.../prog` | mA or `SHORT` (not retained) |
| `layout/cs/diag` | `<* ... *>` lines (not retained) |

Commands: `layout/power/set` ON/OFF/JOIN, `layout/turnout/<id>/set` T/C, `layout/loco/<cab>/set`
`{"speed":40,"dir":"F"}` / STOP / ESTOP, `layout/loco/<cab>/f<n>/set` 1/0, `layout/estop/set`.

Try it with no layout: run `python ../dccex_sim.py`, a broker (`mosquitto`), the bridge, then
`mosquitto_sub -v -t 'layout/#'` and `mosquitto_pub -t layout/turnout/2/set -m T`.

Tests, with no broker or station needed: `python test_bridge.py`.

## The demo layout: `layout_sim/`

A simulated layout for building and testing nodes with no layout: trains follow the command station
through the bridge, take the route the turnouts are set for, and the simulator publishes block
occupancy, speed-trap IR edges and RFID tag reads. See [layout_sim/README.md](layout_sim/README.md).

## Node: `signal_node/`

An ESP32 signal protecting one turnout, on the onboard RGB LED: red (power off or e-stop), yellow
(turnout thrown), green (clear), a dark blink when the turnout changes, and flashing red when it can't
hear the layout. It reports `layout/node/<name>/status`, `/aspect` and `/diag` (boots, reset reason,
uptime, free heap, Wi-Fi signal). Copy `secrets.example.h` to `secrets.h`; needs the PubSubClient
library.

Status: tested 28 Nov on an ESP32-S3 DevKitC-1 (core 3.3.12) against the bridge and the simulator, over TLS on a Pi broker with separate bridge and node logins: every aspect, the blink, e-stop, and flashing red when the bridge stops.
