"""Tests for the layout model: python test_layout_model.py"""
import os
from layout_model import Layout, REAL_IN_PER_S

HERE = os.path.dirname(os.path.abspath(__file__))
fails = 0


def check(cond, msg):
    global fails
    print(("ok:   " if cond else "FAIL: ") + msg)
    if not cond:
        fails += 1


def run(lay, seconds, dt=0.002):
    ev = []
    for _ in range(int(seconds / dt)):
        for e in lay.step(dt):
            e["t"] = lay.time
            ev.append(e)
    return ev


def fresh():
    lay = Layout.load(os.path.join(HERE, "layout.json"))
    lay.step(0)                                   # settle: report what's occupied at the start
    return lay


# 1. Freight round the main line, clockwise in the drawing: B1 -> B2 -> B3 -> B4 -> B1
lay = fresh()
fr = lay.trains["freight"]
check(lay.blocks_of(fr) == ["B1"], "freight starts in B1")
fr.step = 63                                      # half throttle: 32.5 scale mph
ev = run(lay, 40)
entered = [e["block"] for e in ev if e["type"] == "block" and e["occupied"]]
check(entered[:4] == ["B2", "B3", "B4", "B1"], f"main line order B2 B3 B4 B1 (got {entered[:6]})")
check("B5" not in entered and "B6" not in entered, "turnouts closed: never enters the siding or the yard")

# 2. Speed trap: the IR timing gives back the speed the train is running at
ir = [e for e in ev if e["type"] == "ir" and e["covered"]]
tB = next(e["t"] for e in ir if e["sensor"] == "trapB")
tA = next(e["t"] for e in ir if e["sensor"] == "trapA" and e["t"] > tB)
mph = 24 / (tA - tB) * 3600 / 63360 * 87
check(abs(mph - 32.5) < 0.3, f"speed trap B->A reads {mph:.2f} scale mph (train at 32.5)")

# 3. RFID at the trap: loco first, then the cars in order
tags = [e["uid"] for e in ev if e["type"] == "rfid" and e["reader"] == "trap"][:5]
check(tags == ["04A1225B", "04C10001", "04C10002", "04C10003", "04C10004"], f"trap reader sees loco then cars in order ({tags})")

# 4. Next time round, through the siding: T4 thrown (facing), then T2 thrown (trailing)
#    once the train is clear of it
lay = fresh()
fr = lay.trains["freight"]
lay.set_turnout(4, True)
fr.step = 63
ev = run(lay, 15)
lay.set_turnout(2, True)
ev += run(lay, 40)
entered = [e["block"] for e in ev if e["type"] == "block" and e["occupied"]]
check("B5" in entered, f"siding thrown: the freight takes B5 ({entered})")
check(not any(e["type"] == "runthrough" for e in ev), "no runthrough with both turnouts set for the siding")

# 5. Running through a trailing turnout set against it stops the train
lay = fresh()
fr = lay.trains["freight"]
lay.set_turnout(2, True)                          # the freight on B1 trails through T2's closed leg
fr.step = 63
ev = run(lay, 5)
rt = [e for e in ev if e["type"] == "runthrough"]
check(len(rt) == 1 and fr.mph == 0, "trailing through T2 set for the siding: stops with a runthrough event")
fr.step = 0
run(lay, 0.1)
lay.set_turnout(2, False)
fr.step = 40
ev = run(lay, 5)
check(fr.mph > 0, "throttle to 0, fix the turnout, and it can go again")

# 6. Into the yard: T1 thrown, T3 closed, T5 thrown -> Y2, stops at the bumper
lay = fresh()
fr = lay.trains["freight"]
lay.set_turnout(1, True)
lay.set_turnout(5, True)
fr.step = 40
ev = run(lay, 60)
entered = [e["block"] for e in ev if e["type"] == "block" and e["occupied"]]
check("B6" in entered and "Y2" in entered, f"yard route B6 -> Y2 ({entered})")
check(any(e["type"] == "bumper" for e in ev) and fr.mph == 0, "stops at the end of Y2")
man = [e["uid"] for e in ev if e["type"] == "rfid" and e["reader"] == "manifest"]
check(man[:1] == ["04A1225B"] and len(man) == 5, "manifest reader logs the whole train into the yard")

# 7. Back out: reverse direction, the caboose leads, the manifest reads it caboose first
fr.step = 0
run(lay, 0.1)
fr.want_forward = False
fr.step = 40
ev = run(lay, 20)
check(fr.mph < 0 and not fr.loco_at_head, "reversing: the train backs out, caboose leading")
man = [e["uid"] for e in ev if e["type"] == "rfid" and e["reader"] == "manifest"]
check(man[:1] == ["04C10004"], f"backing out, the manifest sees the caboose first ({man[:2]})")

# 8. Momentum: half a second after opening the throttle it isn't at full speed yet
lay = fresh()
fr = lay.trains["freight"]
fr.step = 126
run(lay, 0.5)
check(0 < fr.mph < 65, f"momentum: {fr.mph:.1f} mph after 0.5 s")

# 9. The passenger train in Y1 fits and occupies Y1 only
lay = fresh()
check(lay.blocks_of(lay.trains["passenger"]) == ["Y1"], "passenger train starts in Y1")

print(f"\n{fails} FAILED" if fails else "\nall passed")
raise SystemExit(1 if fails else 0)
