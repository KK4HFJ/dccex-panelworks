# Layout simulator: the demo layout with no layout

![Demo layout track plan](track_plan.png)

The demo layout for *The Connected Layout* book: a loop with a passing siding at the station, a
two-track yard, an engine terminal with a turntable, two grade crossings on Main Street, and a speed
trap. It isn't built in wood. `layout_sim.py` runs it: trains move at whatever speed and direction
their cab is set to on the command station, take the route the turnouts are set for, and the
simulator publishes what real sensors would see. Every node in the book can be built and tested
against it, and a real ESP32 can replace any simulated part, because it uses the same MQTT topics.

```
dccex_sim.py  <->  dccex_mqtt_bridge.py  <->  MQTT  <->  layout_sim.py
(or a real                                      ^
 command station)                               +-- nodes and panels: signals, crossings, speedometer, CTC...
```

## Run it

```bash
pip install paho-mqtt pyserial
mosquitto                                            # or your Pi broker (same PW_MQTT_* settings as the bridge)
python ../../dccex_sim.py                            # the command station
DCCEX_PORT=socket://127.0.0.1:2560 python ../dccex_mqtt_bridge.py
python layout_sim.py                                 # the layout
mosquitto_pub -t layout/loco/1225/set -m '{"speed":63,"dir":"F"}'
mosquitto_sub -v -t 'layout/block/#' -t 'layout/sim/#'
```

Or drive it from the PanelWorks desk panel (`DCCEX.json`): take cab 1225, open the throttle, and
throw turnouts 2 and 4 to send the freight through the siding.

## The layout (`layout.json`)

| | |
|---|---|
| Blocks | B1 main at the station, B2 east curve and speed trap, B3 north main, B4 west curve, B5 passing siding, B6 yard lead, Y1 and Y2 yard tracks, ET engine track to the turntable |
| Turnouts | 1 yard lead, 2 siding east, 3 engine house, 4 siding west, 5 yard track 2 (DCC-EX IDs, as in `dccex_sim.py`) |
| Trains | cab 1225 BNSF GP38-2 with four cars and a caboose, starting on B1; cab 3 SP 4449 with two coaches, starting in Y1 |
| Sensors | speed trap IR `trapB` and `trapA` 24 in apart on B2, RFID reader `trap` between them, RFID `manifest` on the yard lead |

Track is in inches along the rails (HO, roughly a 4 x 8 table). Every loco and car carries a tag;
the tag register for nodes is `layout/tags/<UID>`, as used by the
[speedometer](https://github.com/KK4HFJ/mqtt-scale-speedometer).

## Topics

| Topic | Payload |
|---|---|
| `layout/block/<block>` (retained) | `1` occupied / `0` clear |
| `layout/sim/ir/<sensor>` (retained) | `{"covered":true,"t_ms":15090.0}` |
| `layout/sim/rfid/<reader>` | `{"uid":"04A1225B","t_ms":13744.0}` as each tag passes |
| `layout/sim/train/<name>` (retained, 2/s) | `{"cab":1225,"name":"BNSF 1225 GP38-2","mph":32.5,"dir":"F","blocks":["B2"],"head":["B2",31.4],"stopped_by":null}` |
| `layout/sim/event` | `{"type":"bumper"}` at the end of a track, `{"type":"runthrough"}` trailing through a turnout set against the train (the train stops; throttle to 0 to clear it) |
| `layout/sim/status` (retained) | `online` / `offline` (Last Will) |
| `layout/sim/layout` (retained) | the `layout.json` being run, so a panel can draw it |
| `layout/sim/reset/set` | puts every train back where it started |

It reads `layout/loco/<cab>` (speed step, direction, e-stop) and `layout/turnout/<id>` from the bridge.
`t_ms` is the simulator's clock: use it, not arrival time, for anything timed.

Trains have momentum (6 scale mph per second), a top speed per loco (speed step 126), and back up
properly: reversing puts the last car in the lead, and the readers see it first.

## Tests

```bash
python test_layout_model.py
```

They check the main line order, the speed trap (the IR timing gives back the speed the train is
running at), tags read loco first and in order, the siding route, a runthrough stopping the train,
the yard route to the bumper, the manifest reader both ways, momentum, and the starting positions.
Tested 28 Nov 2026 end to end with `dccex_sim.py`, the bridge and Mosquitto: 24 in in 3.650 s at the
trap = 32.5 scale mph, exactly what cab 1225 was set to, and turnouts 4 and 2 thrown through the
command station sent it through the siding.
