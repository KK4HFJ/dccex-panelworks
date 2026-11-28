"""A pretend DCC-EX EX-CommandStation, so you can try DCCEX.json with no layout.

It listens on TCP port 2560, the port a real EX-CommandStation's Wi-Fi uses, and answers
the same native <...> commands (the subset this panel uses), in the same formats as
CommandStation-EX 5.x (DCCEXParser.cpp, CommandDistributor.cpp, TrackManager.cpp):

    <s>              -> <iDCC-EX V-5.6.6 / MEGA / EX8874 G-sim>, the power state, <H id state> per turnout
    <1> <0> <1 MAIN> <0 PROG> <1 JOIN>
                     -> broadcast <p1 A> <p1 B> ... <p1> / <p0> / <p1 MAIN> <p1 PROG> <p1 JOIN>
    <t cab>          -> <l cab slot speedByte functionMap>   (or <l cab -1 128 0> if unknown)
    <t cab speed dir>   speed 0-126, -1 = emergency stop; dir 1 = forward
    <F cab fn 0|1>   -> broadcast <l ...>
    <!>              -> emergency stop all: every loco to speedByte (dir | 1)
    <T id 0|1|C|T>   -> broadcast <H id 0|1>  (1 = thrown)
    <T>              -> <H id state> for each turnout
    <JT> / <JT id>   -> <jT 1 2 3> / <jT id C|T "description">
    <JR> / <JR id>   -> <jR 3 1225> / <jR id "name" "F0/F1/*F2...">
    <JI> / <JG>      -> <jI mA mA> (-1 while a track is in overload) / <jG tripmA tripmA>
    <c>              -> <c CurrentMAIN mA C Milli 0 max 1 trip>   (old JMRI form)

Every change is broadcast to every connected client, as the real one does: connect a
second panel (or telnet 127.0.0.1 2560) and watch them follow each other.

Type  short  and Enter in this window to put a dead short on MAIN for 6 seconds.

    python dccex_sim.py            (port 2560; set DCCEX_SIM_PORT to change it)
"""
import os
import random
import re
import socket
import threading
import time

PORT = int(os.environ.get("DCCEX_SIM_PORT", "2560"))
TRIP_MA = 5000                         # EX8874 shield: 5 A per track

lock = threading.Lock()
clients = []                           # connected sockets
power = {"A": False, "B": False}       # A = MAIN, B = PROG
joined = False
short_until = 0.0
locos = {}                             # cab -> {"code": speedByte, "fn": functionMap, "actual": 0..126}

# EXRAIL ROSTER(...) entries: function names separated by /, * marks a momentary key
ROSTER = {
    3:    ("SP 4449 GS-4", "Headlight/Bell/*Whistle/*Short whistle/Steam/Cab light"),
    1225: ("BNSF 1225 GP38-2", "Headlight/Bell/*Horn/Dynamic brake/Ditch lights/Cab light"),
}
# Turnouts defined as <T id DCC addr subaddr>, with EXRAIL TURNOUT(...) descriptions
TURNOUTS = {
    1: {"addr": 25, "sub": 0, "closed": True, "desc": "Yard lead"},
    2: {"addr": 25, "sub": 1, "closed": True, "desc": "Siding"},
    3: {"addr": 25, "sub": 2, "closed": True, "desc": "Engine house"},
    4: {"addr": 25, "sub": 3, "closed": True, "desc": "Siding west"},
    5: {"addr": 26, "sub": 0, "closed": True, "desc": "Yard track 2"},
}


def send(conn, text):
    try:
        conn.sendall(text.encode())
    except OSError:
        pass


def broadcast(text):
    for c in list(clients):
        send(c, text)


def loco_line(cab):
    s = locos[cab]
    return f"<l {cab} 0 {s['code']} {s['fn']}>\n"


def broadcast_power():
    out = "".join(f"<p{1 if power[t] else 0} {t}>\n" for t in "AB")
    on = sum(power.values())
    if on == 0:
        out += "<p0>\n"
    elif on == 2:
        out += "<p1>\n"
    if joined:
        out += "<p1 JOIN>\n"
    else:
        out += "<p1 MAIN>\n" if power["A"] else ""
        out += "<p1 PROG>\n" if power["B"] else ""
    broadcast(out)


def track_ma(t):
    """What the current sense would read: idle draw of the decoders plus each loco's motor."""
    if not power[t]:
        return 0
    if t == "A" and time.time() < short_until:
        return -1                                     # OVERLOAD: <jI> reports -1
    if t == "B" and not joined:
        return random.randint(0, 4)
    ma = 18 + 6 * len(locos)
    for s in locos.values():
        ma += s["actual"] * 3.6 + (35 if s["fn"] & 1 else 0) + (60 if s["fn"] & 16 else 0)
    return int(ma + random.uniform(-6, 6))


def command(conn, body):
    """One <...> command, without the brackets."""
    global joined
    p = body.split()
    if not p:
        return
    op, args = p[0][0], ([p[0][1:]] if len(p[0]) > 1 else []) + p[1:]
    if op == "s":
        # Like CommandStation-EX: version, then the power state (to everyone),
        # then every turnout's state. <s> is DCC-EX's only "get power status" command.
        send(conn, "<iDCC-EX V-5.6.6 / MEGA / EX8874 G-sim>\n")
        broadcast_power()
        send(conn, "".join(f"<H {i} {0 if t['closed'] else 1}>\n" for i, t in TURNOUTS.items()))
    elif op in "10":
        on = op == "1"
        if not args:
            power["A"] = power["B"] = on
            joined = False
        elif args == ["MAIN"]:
            power["A"] = on
            joined = joined and on
        elif args == ["PROG"]:
            power["B"] = on
            joined = False
        elif args == ["JOIN"] and on:
            power["A"] = power["B"] = joined = True
        else:
            return send(conn, "<X>\n")
        broadcast_power()
    elif op == "t":
        try:
            n = [int(a) for a in args]
        except ValueError:
            return send(conn, "<X>\n")
        if len(n) == 1:
            return send(conn, loco_line(n[0]) if n[0] in locos else f"<l {n[0]} -1 128 0>\n")
        if len(n) == 4:                       # old <t reg cab speed dir>: ignore the register
            n = n[1:]
        if len(n) != 3 or not -1 <= n[1] <= 126 or n[2] not in (0, 1) or not 0 < n[0] <= 10239:
            return send(conn, "<X>\n")
        cab, speed, fwd = n
        dcc = 1 if speed < 0 else (speed + 1 if speed > 0 else 0)   # DCC: 0 stop, 1 e-stop, 2-127
        s = locos.setdefault(cab, {"code": 128, "fn": 0, "actual": 0})
        s["code"] = dcc + 128 * fwd
        if speed < 0:
            s["actual"] = 0
        broadcast(loco_line(cab))
    elif op == "F":
        try:
            cab, fn, st = (int(a) for a in args)
        except ValueError:
            return send(conn, "<X>\n")
        if not 0 <= fn <= 68:
            return send(conn, "<X>\n")
        s = locos.setdefault(cab, {"code": 128, "fn": 0, "actual": 0})
        s["fn"] = s["fn"] | (1 << fn) if st else s["fn"] & ~(1 << fn)
        broadcast(loco_line(cab))
    elif op == "!":
        for cab, s in locos.items():
            s["code"] = (s["code"] & 0x80) | 1
            s["actual"] = 0
            broadcast(loco_line(cab))
    elif op == "T":
        if not args:
            return send(conn, "".join(f"<H {i} {0 if t['closed'] else 1}>\n" for i, t in TURNOUTS.items()))
        try:
            tid = int(args[0])
        except ValueError:
            return send(conn, "<X>\n")
        t = TURNOUTS.get(tid)
        if t is None or len(args) != 2:
            return send(conn, "<X>\n")
        if args[1] == "X":
            st = 0 if t["closed"] else 1
            return send(conn, f"<H {tid} DCC {t['addr']} {t['sub']} {st}>\n<H {tid} {t['addr']} {t['sub']} {st}>\n")
        if args[1] not in ("0", "1", "C", "T"):
            return send(conn, "<X>\n")
        t["closed"] = args[1] in ("0", "C")
        broadcast(f"<H {tid} {0 if t['closed'] else 1}>\n")
    elif op == "J" and args:
        what, rest = args[0], args[1:]
        if what == "T":
            if not rest:
                return send(conn, "<jT " + " ".join(str(i) for i in TURNOUTS) + ">\n")
            t = TURNOUTS.get(int(rest[0]))
            if t is None:
                return send(conn, f"<jT {rest[0]} X>\n")
            return send(conn, f"<jT {rest[0]} {'C' if t['closed'] else 'T'} \"{t['desc']}\">\n")
        if what == "R":
            if not rest:
                return send(conn, "<jR " + " ".join(str(i) for i in ROSTER) + ">\n")
            name, fns = ROSTER.get(int(rest[0]), ("", ""))
            return send(conn, f"<jR {rest[0]} \"{name}\" \"{fns}\">\n")
        if what == "I":
            return send(conn, f"<jI {track_ma('A')} {track_ma('B')}>\n")
        if what == "G":
            return send(conn, f"<jG {TRIP_MA} {TRIP_MA}>\n")
        send(conn, "<X>\n")
    elif op == "c":
        send(conn, f"<c CurrentMAIN {max(0, track_ma('A'))} C Milli 0 {TRIP_MA} 1 {TRIP_MA}>\n")
    elif op == "#":
        send(conn, "<# 50>\n")
    else:
        send(conn, "<X>\n")


def serve(conn, addr):
    print(f"client {addr[0]}:{addr[1]} connected")
    buf = ""
    try:
        while True:
            data = conn.recv(1024)
            if not data:
                break
            buf += data.decode(errors="replace")
            while True:
                m = re.search(r"<([^<>]*)>", buf)
                if not m:
                    buf = buf[-200:]
                    break
                buf = buf[m.end():]
                with lock:
                    command(conn, m.group(1).strip())
    except OSError:
        pass
    finally:
        with lock:
            if conn in clients:
                clients.remove(conn)
        conn.close()
        print(f"client {addr[0]}:{addr[1]} left")


def physics():
    """Locos coast toward their set speed (decoder momentum)."""
    while True:
        time.sleep(0.2)
        with lock:
            for s in locos.values():
                target = max(0, (s["code"] & 0x7F) - 1)
                if not power["A"] or time.time() < short_until:
                    target = 0
                s["actual"] += max(-3, min(3, target - s["actual"]))


def keyboard():
    global short_until
    while True:
        try:
            line = input()
        except EOFError:
            return
        if line.strip().lower() == "short":
            with lock:
                short_until = time.time() + 6
                broadcast("<* sim: short circuit on MAIN *>\n")
            print("short on MAIN for 6 s")


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PORT))
    srv.listen(5)
    threading.Thread(target=physics, daemon=True).start()
    threading.Thread(target=keyboard, daemon=True).start()
    print(f"pretend EX-CommandStation on 127.0.0.1:{PORT}  (type 'short' + Enter for a short on MAIN)")
    while True:
        conn, addr = srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with lock:
            clients.append(conn)
        threading.Thread(target=serve, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()
