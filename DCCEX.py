# Event procedures for DCCEX: a desk panel for a DCC-EX EX-CommandStation, spoken to in
# its own native <...> commands. Two throttles with functions, track power, MAIN current,
# emergency stop, and the turnouts on a track diagram you click.
#
# The ser1 Serial control (in the tray) is the link. Its Port is
#     ${DCCEX_PORT:-socket://127.0.0.1:2560}
# so with nothing set it talks to the simulator (python dccex_sim.py). For a real station:
#     USB:    set DCCEX_PORT=COM5            (Linux: /dev/ttyACM0)   115200 baud
#     Wi-Fi:  set DCCEX_PORT=socket://192.168.4.1:2560     (its own access point)
# (Windows: setx DCCEX_PORT ... then open a new Command Prompt; Linux/macOS: export.)
#
# The rule all through: a control shows what the command station REPORTS. Buttons only
# send commands; the lamps, sliders and track diagram move when its broadcast comes back.
# Phones running Engine Driver on the same station move this panel too.

import os
import re
import threading
import time

THROTTLES = 2
NFUNC = 6                       # F0-F5 on each throttle
cab = [None] * THROTTLES        # DCC address on each throttle
fwd = [True] * THROTTLES        # direction the station last reported
fn_names = [{} for _ in range(THROTTLES)]  # roster names: {0: "Headlight", 2: "*Whistle"}
roster = {}                     # cab -> name, from <JR>
turnouts = {}                   # id -> {"thrown": bool, "desc": str}
quiet = False                   # True while code sets controls (they fire events too)
last_sent = [0.0] * THROTTLES   # rate-limit for slider drags
power = {"A": False, "B": False}
joined = False
station_seen = False             # the station has answered <s> since the port opened

# The track diagram, in picTrack's pixels. Each turnout: the points, and the end of each leg.
TRACK = {
    1: {"at": (110, 40), "closed": (230, 40), "thrown": (170, 85)},
    2: {"at": (380, 40), "closed": (480, 40), "thrown": (440, 85)},
    3: {"at": (230, 85), "closed": (330, 85), "thrown": (290, 122)},
}


# ---- helpers ---------------------------------------------------------------------------

def log(f, text):
    f.lstLog.AddItem(time.strftime("%H:%M:%S ") + text, 0)
    if f.lstLog.ListCount > 200:
        f.lstLog.RemoveItem(200)


def send(f, cmd):
    """Send one native command. DCC-EX doesn't care about line endings; <...> is the frame."""
    if f.ser1.PortOpen:
        f.ser1.SendLine(cmd)


def set_quietly(ctl, prop, value):
    global quiet
    quiet = True
    try:
        setattr(ctl, prop, value)
    finally:
        quiet = False


def cab_from_text(text):
    m = re.match(r"\s*(\d+)", text or "")
    return int(m.group(1)) if m and 0 < int(m.group(1)) <= 10239 else None


# ---- the link ----------------------------------------------------------------------------

def Form_Load(f):
    f.picTrack.FontSize = 9
    draw_track(f)
    for i in range(THROTTLES):
        f.lblThr(i).Caption = "type an address or pick from the roster, then Take loco"
    log(f, "panel started, station at " + os.environ.get("DCCEX_PORT", "socket://127.0.0.1:2560 (simulator)"))


def ser1_Connected(f):
    f.shpLink.FillColor = "gold"
    f.lblLink.Caption = f"Port open ({f.ser1.DeviceName}), asking the station..."
    global station_seen
    station_seen = False
    # A USB Mega resets when the port opens and takes a few seconds to boot,
    # so ask now, and again in 4 s if it hasn't answered yet.
    threading.Timer(0.3, f.post, args=(hello, f)).start()
    threading.Timer(4.0, f.post, args=(hello, f, True)).start()


def hello(f, only_if_silent=False):
    if only_if_silent and station_seen:
        return
    for cmd in ("<s>", "<JG>", "<JR>", "<JT>"):
        send(f, cmd)
    for c in cab:                    # after a reconnect, ask where our locos are
        if c is not None:
            send(f, f"<t {c}>")
    f.tmrCurrent.Enabled = True


def ser1_Disconnected(f):
    f.shpLink.FillColor = "red"
    f.lblLink.Caption = "Lost the command station - retrying..."
    f.tmrCurrent.Enabled = False
    log(f, "link down")


def ser1_Error(f, message):
    # The label gets a plain-English reason; the full system message goes to the log.
    f.shpLink.FillColor = "red"
    m = message.lower()
    if "refused" in m or "10061" in m:
        f.lblLink.Caption = "No command station at that address yet - retrying..."
    elif "cannot find" in m or "no such file" in m or "could not open" in m:
        f.lblLink.Caption = "Command station not plugged in - retrying..."
    else:
        f.lblLink.Caption = "Lost the command station - retrying..."
    log(f, message[:90])


def tmrCurrent_Timer(f):
    send(f, "<JI>")


def ser1_DataArrival(f, line):
    # One line can carry more than one reply; take every <...> in it.
    for body in re.findall(r"<([^<>]*)>", line):
        reply(f, body.strip())


def reply(f, body):
    """Everything the station says comes through here."""
    global joined
    if not body:
        return
    if body.startswith("*"):                                  # <* diagnostic *>
        log(f, body.strip("* "))
        return
    op, rest = body[0], body[1:].strip()
    parts = rest.split()

    if body.startswith("iDCC-EX"):                            # <iDCC-EX V-5.x.x / MEGA / EX8874 G-...>
        global station_seen
        station_seen = True
        f.shpLink.FillColor = "lime green"
        f.lblLink.Caption = body[1:]
        log(f, body[1:])

    elif op == "p" and body[1:2] in ("0", "1"):              # power broadcasts
        on, args = body[1] == "1", body[2:].split()
        if len(args) == 1 and args[0] in ("A", "B"):           # <p1 A>: one track (5.x)
            power[args[0]] = on
        elif not args:                                         # <p1> all on / <p0> all off
            power["A"] = power["B"] = on
            joined = joined and on
        elif args == ["MAIN"]:
            power["A"], joined = on, False
        elif args == ["PROG"]:
            power["B"], joined = on, False
        elif args == ["JOIN"]:
            power["A"] = power["B"] = joined = True
        show_power(f)

    elif op == "l" and len(parts) >= 3:                       # <l cab slot speedByte functMap>
        loco(f, int(parts[0]), int(parts[-2]), int(parts[-1]))

    elif op == "H" and len(parts) == 2:                       # <H id state>  1 = thrown
        tid = int(parts[0])
        turnouts.setdefault(tid, {"desc": f"Turnout {tid}"})["thrown"] = parts[1] == "1"
        draw_track(f)

    elif body.startswith("jT"):                               # <jT 1 2 3> or <jT id C "desc">
        p = body[2:].split(maxsplit=2)
        if len(p) >= 2 and p[1] in ("C", "T"):
            desc = p[2].strip('"') if len(p) > 2 else ""
            turnouts[int(p[0])] = {"thrown": p[1] == "T", "desc": desc or f"Turnout {p[0]}"}
            draw_track(f)
        elif len(p) != 2 or p[1] != "X":
            for tid in body[2:].split():
                send(f, f"<JT {tid}>")

    elif body.startswith("jR"):                               # <jR 3 1225> or <jR id "name" "fns">
        m = re.match(r'jR\s+(\d+)\s+"([^"]*)"\s+"([^"]*)"', body)
        if m:
            roster[int(m.group(1))] = (m.group(2), m.group(3).split("/"))
            for i in range(THROTTLES):
                f.cboLoco(i).List = [f"{c}  {n}" for c, (n, _) in sorted(roster.items())]
        else:
            for c in body[2:].split():
                send(f, f"<JR {c}>")

    elif body.startswith("jI"):                               # <jI mainmA progmA>
        ma = [int(x) for x in body[2:].split()]
        if ma and ma[0] < 0:
            f.lblTrip.Caption = "SHORT on MAIN! (retrying)"
            f.lblTrip.ForeColor = "red"
            f.gauMain.Value = 0
            f.chtCurrent.Value = 0
        elif ma:
            f.gauMain.Value = ma[0]
            f.chtCurrent.Value = ma[0]
            f.lblTrip.ForeColor = "black"
            f.lblTrip.Caption = f"PROG {max(0, ma[1]) if len(ma) > 1 else 0} mA   trip {f.gauMain.Max:.0f} mA"

    elif body.startswith("jG"):                               # <jG tripMAIN tripPROG>
        trip = [int(x) for x in body[2:].split()]
        if trip and trip[0] > 0:
            f.gauMain.Max = trip[0]
            f.gauMain.Zones = [f"{trip[0] * .7:.0f} {trip[0] * .9:.0f} gold", f"{trip[0] * .9:.0f} {trip[0]} red"]

    elif op == "X":
        log(f, "station said <X>: it didn't accept the last command")


def show_power(f):
    for t, shp, lbl, name in (("A", f.shpMain, f.lblMain, "MAIN"), ("B", f.shpProg, f.lblProg, "PROG")):
        shp.FillColor = "lime green" if power[t] else "gray"
        lbl.Caption = f"{name} {'on' if power[t] else 'off'}"
    if joined:
        f.lblProg.Caption = "PROG joined"
    set_quietly(f.chkJoin, "Value", 1 if joined else 0)


# ---- throttles -----------------------------------------------------------------------------

def cmdTake_Click(f, index):
    c = cab_from_text(f.cboLoco(index).Text)
    if c is None:
        f.MsgBox("Type a DCC address (1-10239) or pick a loco from the roster.", "Take loco")
        return
    cab[index] = c
    name, fns = roster.get(c, ("", []))
    fn_names[index] = {n: fns[n] for n in range(min(NFUNC, len(fns))) if fns[n]}
    for n in range(NFUNC):
        label = fn_names[index].get(n, "").lstrip("*")
        f.chkFn(index * 10 + n).Caption = f"F{n} {label}"[:20]
    f.lblThr(index).Caption = f"cab {c} {name}".strip()
    send(f, f"<t {c}>")              # ask where it is now; the <l> answer sets the controls
    log(f, f"throttle {'AB'[index]} took cab {c}")


def throttle_of(c):
    return [i for i in range(THROTTLES) if cab[i] == c]


def loco(f, c, speed_byte, fmap):
    """<l> broadcast: speed byte is DCC's (bit 7 = forward, 0 stop, 1 e-stop, 2-127 = 1-126)."""
    for i in throttle_of(c):
        fwd[i] = bool(speed_byte & 0x80)
        dcc = speed_byte & 0x7F
        speed = 0 if dcc <= 1 else dcc - 1
        if f.sldSpeed(i).Value != speed:
            set_quietly(f.sldSpeed(i), "Value", speed)
        f.segSpeed(i).Value = speed
        f.cmdDir(i).Caption = "FWD >" if fwd[i] else "< REV"
        for n in range(NFUNC):
            set_quietly(f.chkFn(i * 10 + n), "Value", (fmap >> n) & 1)
        note = "E-STOP" if dcc == 1 else ("forward" if fwd[i] else "reverse")
        f.lblThr(i).Caption = f"cab {c}  {note}   speed byte {speed_byte}   function map {fmap}"


def throttle(f, i, speed=None):
    if cab[i] is None:
        return
    speed = f.sldSpeed(i).Value if speed is None else speed
    send(f, f"<t {cab[i]} {speed} {1 if fwd[i] else 0}>")


def sldSpeed_Scroll(f, index):
    if not quiet and time.time() - last_sent[index] > 0.15:      # don't flood a 115200 link
        last_sent[index] = time.time()
        throttle(f, index)


def sldSpeed_Change(f, index):
    if not quiet:
        throttle(f, index)


def cmdDir_Click(f, index):
    if cab[index] is None:
        return
    if f.sldSpeed(index).Value > 0:
        f.MsgBox("Stop the loco before you reverse it.", "Direction")
        return
    fwd[index] = not fwd[index]
    throttle(f, index, 0)


def cmdStop_Click(f, index):
    throttle(f, index, 0)            # normal stop: the decoder's momentum brings it down


def chkFn_Click(f, index):
    if quiet:
        return
    i, n = divmod(index, 10)
    if cab[i] is None:
        set_quietly(f.chkFn(index), "Value", 0)
        return
    on = f.chkFn(index).Value
    send(f, f"<F {cab[i]} {n} {on}>")
    if on and fn_names[i].get(n, "").startswith("*"):            # momentary (horn, whistle)
        threading.Timer(0.8, f.post, args=(send, f, f"<F {cab[i]} {n} 0>")).start()


def cmdEStop_Click(f):
    send(f, "<!>")
    log(f, "EMERGENCY STOP sent to every loco")


# ---- track power ---------------------------------------------------------------------------

def cmdPowerOn_Click(f):
    send(f, "<1 JOIN>" if f.chkJoin.Value else "<1>")


def cmdPowerOff_Click(f):
    send(f, "<0>")


def chkJoin_Click(f):
    if quiet:
        return
    if f.chkJoin.Value:
        send(f, "<1 JOIN>")
    elif power["A"]:
        send(f, "<1 MAIN>")
        send(f, "<1 PROG>")          # un-joins: PROG becomes a programming track again


# ---- turnouts on the track diagram -----------------------------------------------------------

def draw_track(f):
    p = f.picTrack
    p.Cls()
    p.Line(20, 40, 540, 40, "gray40", width=3)                # main
    p.Line(170, 85, 230, 85, "gray40", width=3)               # yard lead
    p.Line(480, 40, 540, 40, "gray40", width=3)
    p.Line(440, 85, 540, 85, "gray40", width=3)               # siding
    p.Line(290, 122, 340, 122, "gray40", width=3)
    p.Line(340, 108, 400, 136, "gray50", box=True)            # engine house
    p.Print("Engine house", 405, 115, "gray70")
    p.Print("Siding", 500, 92, "gray70")
    p.Print("Main", 22, 18, "gray70")
    for tid, g in TRACK.items():
        t = turnouts.get(tid)
        (ax, ay), closed, thrown = g["at"], g["closed"], g["thrown"]
        known = t is not None and "thrown" in t
        lit, dark = (thrown, closed) if known and t["thrown"] else (closed, thrown)
        p.Line(ax, ay, dark[0], dark[1], "gray30", width=3)
        p.Line(ax, ay, lit[0], lit[1], "lime green" if known else "gray60", width=5)
        p.Circle(ax, ay, 9, "white", fill="#1f77b4" if known else "gray40")
        p.Print(str(tid), ax, ay, "white", anchor="center")
        if t:
            state = ("THROWN" if t["thrown"] else "closed") if known else "?"
            p.Print(f"{t['desc']}: {state}", ax - 10, ay + 14, "gray85")


def picTrack_Click(f, x, y):
    for tid, g in TRACK.items():
        ax, ay = g["at"]
        if (x - ax) ** 2 + (y - ay) ** 2 <= 22 ** 2:
            t = turnouts.get(tid, {})
            want = 0 if t.get("thrown") else 1            # 1 = throw, 0 = close
            send(f, f"<T {tid} {want}>")
            log(f, f"turnout {tid} {'throw' if want else 'close'} sent")
            return
