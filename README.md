# DCC-EX + PanelWorks: a desk panel for your command station

A desktop control panel for a **[DCC-EX](https://dcc-ex.com) EX-CommandStation**, built with
[PanelWorks](https://github.com/KK4HFJ/panelworks), the Visual Basic-style form builder for Python.

It speaks the command station's own **native `<...>` protocol** over USB serial or Wi-Fi, with no JMRI
and no extra Python libraries:

- **Track power** for MAIN and PROG, with lamps that follow the station's `<p>` broadcasts, and **Join**
- **MAIN current** on a gauge (trip level read from the station) and a 5-minute chart; a short shows at once
- **Two throttles**: 126-step speed, direction, stop, and **F0-F5** named from the station's **roster**
  (`*` functions such as horn and whistle are momentary)
- **Emergency stop all** (`<!>`)
- **Turnouts** on a track diagram you click; the diagram follows `<H>` broadcasts, so a turnout thrown
  from a phone moves here too
- A **simulator** (`dccex_sim.py`) that answers the same commands, so you can try it with no layout

![The panel running](images/panel-running.png)

Full step-by-step tutorial on Instructables: **[DCC-EX Command Station Desk Panel: Throttles, Turnouts and Track Current With PanelWorks](https://www.instructables.com/DCC-EX-Command-Station-Desk-Panel-Throttles-Turnou/)**

## What's here

| File | What it is |
|---|---|
| `DCCEX.json` | The form: controls and their properties (open it in the PanelWorks designer) |
| `DCCEX.py` | The event procedures: link, power, throttles, functions, current, turnouts |
| `dccex_sim.py` | A pretend EX-CommandStation on TCP port 2560 (same commands, same reply formats) |
| `firmware/dccex_s3_test/` | ESP32-S3 bench stand-in: answers the panel over USB and shows the result on its RGB LED as a signal |
| `images/` | Screenshots and diagrams |
| `docs/` | The Instructable text and the script that builds it |

## Quick start

You need Python 3.10+ with Tkinter (the python.org installer has it; on Linux `sudo apt install python3-tk`).

```bash
python -m venv pw
pw/bin/python -m pip install "panelworks[all]"      # Windows: pw\Scripts\python -m pip ...
git clone https://github.com/KK4HFJ/dccex-panelworks.git
cd dccex-panelworks
```

**Without a layout**, start the simulator in one window and the panel in another:

```bash
python dccex_sim.py                                  # type "short" + Enter to short MAIN for 6 s
../pw/bin/python -m panelworks DCCEX.json --mcp none
```

**With your command station**, tell the panel where it is, then run the panel:

```bash
export DCCEX_PORT=/dev/ttyACM0                        # USB (Windows: setx DCCEX_PORT COM5, new window after)
export DCCEX_PORT=socket://192.168.4.1:2560           # or Wi-Fi (its own access point, or its LAN address)
../pw/bin/python -m panelworks DCCEX.json --mcp none
```

To change the panel, open it in the designer: `python -m panelworks.designer DCCEX.json`.

## How it works

![How it connects](images/how-it-connects.png)

The **Serial** control (`ser1`, in the tray) opens `${DCCEX_PORT:-socket://127.0.0.1:2560}`: a COM port at
115200 baud, or a TCP socket to the station's Wi-Fi (port 2560). Everything else is text in angle brackets.

| Panel sends | Station answers (to every connected client) |
|---|---|
| `<s>` | `<iDCC-EX V-5.x.x / MEGA / EX8874 G-...>`, then the power state and `<H id state>` per turnout (how the panel resyncs after a reconnect) |
| `<1>` `<0>` `<1 JOIN>` | `<p1 A>` `<p1 B>` `<p1>` `<p1 MAIN>` `<p1 PROG>` / `<p0>` / `<p1 JOIN>` |
| `<t 3 55 1>` (cab, speed 0-126 or -1, 1 = forward) | `<l 3 0 184 1>` (cab, slot, speed byte, function map) |
| `<F 3 0 1>` (cab, function, on/off) | `<l 3 0 184 1>` |
| `<!>` | `<l cab 0 129 ...>` for every loco (speed byte 1 / 129 = emergency stop) |
| `<T 2 1>` (1 = throw, 0 = close) | `<H 2 1>` |
| `<JR>` / `<JR 3>` | `<jR 3 1225>` / `<jR 3 "SP 4449 GS-4" "Headlight/Bell/*Whistle/...">` |
| `<JT>` / `<JT 2>` | `<jT 1 2 3>` / `<jT 2 T "Siding">` |
| `<JI>` / `<JG>` | `<jI 524 4>` (mA per track, -1 = overload) / `<jG 5000 5000>` (trip mA) |

![Reading the <l> reply](images/speed-byte.png)

The panel never sets a lamp, slider or turnout because you clicked it. It sends the command and waits for the
station's broadcast, so what you see is what the station reports, and a phone running Engine Driver on the
same station moves this panel too.

## Mega or ESP32?

The panel works with either of DCC-EX's recommended command stations, over USB or Wi-Fi:

- **Arduino Mega 2560**: DCC-EX's stable, best-supported platform; shields plug straight on; Wi-Fi needs an add-on board.
- **ESP32-WROOM-32** (e.g. WeMos D1 R32): Wi-Fi built in and cheaper; the 3.3 V board needs a few motor-shield jumper changes (see DCC-EX's ESP32 page). DCC-EX doesn't support the S2/S3/C3 as command stations.

## Bench test: an ESP32-S3 signal

`firmware/dccex_s3_test/dccex_s3_test.ino` makes an ESP32-S3 answer the panel's commands over native USB, like a station, and shows the result on its onboard RGB LED as a signal protecting turnout 2: **red** = power off or emergency stop, **yellow** = turnout 2 thrown, **green** = clear; a short dark blink when a turnout command is accepted. It makes no DCC track signal. Arduino settings: *ESP32S3 Dev Module*, *USB CDC On Boot: Enabled*, `RGB_PIN` 48 (38 on DevKitC-1 v1.1). Then set `DCCEX_PORT` to the S3's port and run the panel.

## What was tested

Every button, slider, function key, turnout and readout was checked through the panel's MCP server, against
`dccex_sim.py` and over real USB against the ESP32-S3 bench sketch (Windows 11, ESP32 Arduino core 3.3.12,
PanelWorks 1.0.0 from PyPI). Both follow the CommandStation-EX 5.x source (`DCCEXParser.cpp`,
`CommandDistributor.cpp`, `TrackManager.cpp`). It has **not** yet been run against a full EX-CommandStation on
track; please open an issue if your station answers differently.

![The S3 bench board showing yellow](images/s3-signal-yellow.jpg)

## License

MIT. DCC-EX is a separate open-source project; this panel is not affiliated with it.
