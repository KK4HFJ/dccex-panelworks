"""The demo layout as a model: track, turnouts, trains, sensors. No MQTT and no clock
in here, so it can be tested on its own (test_layout_model.py) and driven by
layout_sim.py.

Track is a set of segments, each with an "a" end and a "b" end. An end connects to a
turnout leg ("points", "closed" or "thrown"), to another segment ("joint"), or to
nothing ("end": a bumper). Offsets are inches from the a end.

A train is its head position plus the trail of segments it has come through, long
enough to cover its length. Everything else (which blocks it occupies, whether it's
over an IR sensor, where each tag is) is worked out by walking back from the head.
"""
import json

GAP = 0.5            # inches between coupled vehicles
TAG_RANGE = 0.6      # a reader sees a tag within this many inches of it
REAL_IN_PER_S = 63360 / 3600     # 1 mph in inches per second


class Train:
    def __init__(self, name, spec, scale):
        self.name = name
        self.cab = spec["cab"]
        self.title = spec.get("name", name)
        self.top_mph = spec.get("top_mph", 60)
        self.accel = spec.get("accel_mph_s", 6.0)       # momentum, scale mph per second
        self.scale = scale
        self.consist = spec["consist"]
        self.length = sum(v["length"] for v in self.consist) + GAP * (len(self.consist) - 1)
        self.spec = spec
        self.step = 0                # DCC speed step 0-126 asked for
        self.want_forward = True     # DCC direction asked for
        self.mph = 0.0               # actual scale speed; + = loco end leading
        self.stopped_by = None       # "bumper" / "runthrough": stays stopped until throttle goes to 0
        self.reset()

    def reset(self):
        st = self.spec["start"]
        self.head_seg = st["segment"]
        self.head_off = float(st["at"])
        self.head_dir = 1 if st["facing"] == "b" else -1
        self.trail = [(self.head_seg, self.head_dir)]
        self.loco_at_head = True
        self.mph = 0.0
        self.stopped_by = None

    def tag_points(self):
        """(distance behind the head, tag, vehicle) for every tagged vehicle."""
        out, d = [], 0.0
        for v in self.consist:
            centre = d + v["length"] / 2
            if v.get("tag"):
                out.append((centre if self.loco_at_head else self.length - centre, v["tag"], v))
            d += v["length"] + GAP
        return out


class Layout:
    def __init__(self, data):
        self.data = data
        self.scale = data.get("scale", 87)
        self.segs = data["segments"]
        self.turnout_ids = {k: v["id"] for k, v in data["turnouts"].items()}
        self.thrown = {k: False for k in data["turnouts"]}
        self.trains = {n: Train(n, s, self.scale) for n, s in data.get("trains", {}).items()}
        self.ir = data.get("ir_sensors", {})
        self.readers = data.get("rfid_readers", {})
        self.ir_state = {k: False for k in self.ir}
        self.blocks = sorted({s["block"] for s in self.segs.values()})
        self.block_state = {b: False for b in self.blocks}
        self.tag_in_range = set()      # (reader, tag) pairs currently in range
        self.time = 0.0
        self.check()

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(json.load(f))

    # ---- track ---------------------------------------------------------------------
    def check(self):
        """Every turnout leg used exactly once, joints point back at each other."""
        legs = {}
        for name, s in self.segs.items():
            for end in "ab":
                c = s[end]
                if c[0] == "joint":
                    other = self.segs[c[1]]
                    assert ["joint", name] in (other["a"], other["b"]), f"{name}.{end}: joint not matched"
                elif c[0] != "end":
                    assert c[0] in self.thrown, f"{name}.{end}: unknown turnout {c[0]}"
                    key = (c[0], c[1])
                    assert key not in legs, f"{key} used twice"
                    legs[key] = (name, end)
        for t in self.thrown:
            for leg in ("points", "closed", "thrown"):
                assert (t, leg) in legs, f"{t}.{leg} not connected"
        self.legs = legs

    def set_turnout(self, tid, thrown):
        for name, i in self.turnout_ids.items():
            if i == tid:
                self.thrown[name] = thrown

    def next_segment(self, seg, dir_):
        """Leaving `seg` moving in `dir_`: (next segment, its direction) or a reason to stop."""
        c = self.segs[seg]["b" if dir_ > 0 else "a"]
        if c[0] == "end":
            return None, "bumper"
        if c[0] == "joint":
            other = c[1]
            end = "a" if self.segs[other]["a"] == ["joint", seg] else "b"
        else:
            t, leg = c
            if leg == "points":
                out = "thrown" if self.thrown[t] else "closed"
            else:
                if (leg == "thrown") != self.thrown[t]:
                    return None, "runthrough"        # trailing through a turnout set against us
                out = "points"
            other, end = self.legs[(t, out)]
        return (other, 1 if end == "a" else -1), None

    # ---- trains --------------------------------------------------------------------
    def walk_back(self, tr, dist):
        """The (segment, offset) `dist` inches behind the head, along the trail."""
        seg, off, d = tr.head_seg, tr.head_off, tr.head_dir
        i = len(tr.trail) - 1
        while True:
            room = off if d > 0 else self.segs[seg]["length"] - off     # back to the entry end
            if dist <= room or i == 0:
                return seg, off - d * min(dist, room)
            dist -= room
            i -= 1
            seg, d = tr.trail[i]
            off = self.segs[seg]["length"] if d > 0 else 0.0              # its exit end

    def body(self, tr):
        """[(segment, lo, hi)] that the train covers."""
        out = []
        seg, off, d = tr.head_seg, tr.head_off, tr.head_dir
        left = tr.length
        i = len(tr.trail) - 1
        while True:
            room = off if d > 0 else self.segs[seg]["length"] - off
            take = min(left, room)
            lo, hi = sorted((off, off - d * take))
            out.append((seg, lo, hi))
            left -= take
            if left <= 1e-9 or i == 0:
                return out
            i -= 1
            seg, d = tr.trail[i]
            off = self.segs[seg]["length"] if d > 0 else 0.0

    def reverse(self, tr):
        """The tail becomes the head."""
        b = self.body(tr)
        tseg, toff = self.walk_back(tr, tr.length)
        dirs = {seg: d for seg, d in tr.trail}
        tr.trail = [(seg, -dirs[seg]) for seg, _, _ in b]
        tr.head_seg, tr.head_off = tseg, toff
        tr.head_dir = tr.trail[-1][1]
        tr.loco_at_head = not tr.loco_at_head

    def advance(self, tr, dist, events):
        while dist > 1e-9:
            L = self.segs[tr.head_seg]["length"]
            room = L - tr.head_off if tr.head_dir > 0 else tr.head_off
            if dist <= room:
                tr.head_off += tr.head_dir * dist
                break
            nxt, why = self.next_segment(tr.head_seg, tr.head_dir)
            if nxt is None:
                tr.head_off = L if tr.head_dir > 0 else 0.0
                tr.mph = 0.0
                tr.stopped_by = why
                events.append({"type": why, "train": tr.name, "segment": tr.head_seg})
                break
            dist -= room
            tr.head_seg, tr.head_dir = nxt
            tr.head_off = 0.0 if tr.head_dir > 0 else self.segs[tr.head_seg]["length"]
            tr.trail.append(nxt)
        # keep only as much trail as the train covers
        need = len(self.body(tr))
        tr.trail = tr.trail[-need:]

    # ---- time ----------------------------------------------------------------------
    def step(self, dt):
        """Move everything on by dt seconds. Returns a list of things that happened."""
        self.time += dt
        events = []
        for tr in self.trains.values():
            target = tr.top_mph * tr.step / 126.0 * (1 if tr.want_forward else -1)
            if tr.stopped_by:
                if tr.step == 0:
                    tr.stopped_by = None            # throttle back to 0 clears it
                target = 0.0
            dv = tr.accel * dt
            tr.mph = min(target, tr.mph + dv) if target > tr.mph else max(target, tr.mph - dv)
            if tr.mph == 0:
                continue
            leading_loco = tr.mph > 0
            if leading_loco != tr.loco_at_head:
                self.reverse(tr)
            dist = abs(tr.mph) * REAL_IN_PER_S / self.scale * dt
            self.advance(tr, dist, events)
        self.sense(events)
        return events

    def sense(self, events):
        bodies = {n: self.body(t) for n, t in self.trains.items()}

        def covered(seg, at):
            return any(s == seg and lo <= at <= hi for b in bodies.values() for s, lo, hi in b)

        occ = {b: False for b in self.blocks}
        for b in bodies.values():
            for seg, lo, hi in b:
                if hi > lo:
                    occ[self.segs[seg]["block"]] = True
        for blk, v in occ.items():
            if v != self.block_state[blk]:
                self.block_state[blk] = v
                events.append({"type": "block", "block": blk, "occupied": v})
        for name, s in self.ir.items():
            v = covered(s["segment"], s["at"])
            if v != self.ir_state[name]:
                self.ir_state[name] = v
                events.append({"type": "ir", "sensor": name, "covered": v})
        now = set()
        for rname, r in self.readers.items():
            for tr in self.trains.values():
                for behind, tag, veh in tr.tag_points():
                    seg, off = self.walk_back(tr, behind)
                    if seg == r["segment"] and abs(off - r["at"]) <= TAG_RANGE:
                        now.add((rname, tag))
                        if (rname, tag) not in self.tag_in_range:
                            events.append({"type": "rfid", "reader": rname, "uid": tag, "train": tr.name})
        self.tag_in_range = now

    def blocks_of(self, tr):
        return sorted({self.segs[s]["block"] for s, lo, hi in self.body(tr) if hi > lo})
