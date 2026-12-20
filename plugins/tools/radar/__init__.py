"""Presence radar (LD2410) zones and calibration for a yashGen device: the per-gate thresholds, the farthest gates and the
timeout from the entities its description names by role (radar_*), and a calibration that samples the empty room with
engineering mode on and proposes thresholds = the background peak + a margin. Engineering mode is always switched off
again: at the end, on cancel, on an error, when the window stops asking, and after a restart. Thresholds are written in
the background, `gap` s apart, read back and written again when they did not take (Writer)."""
import json
import math
import threading
import time
import uuid

from fastapi import HTTPException, Request

import app as core

from . import _hold, _triggers

PLUGIN = {"name": "Presence radar", "version": "0.5.0", "icon": "chart", "title": "Presence radar",
          "description": "Zones and calibration of a yashGen presence radar (LD2410): thresholds per gate, from the empty room."}

GATE_M = 0.75                   # one LD2410 gate is 0.75 m of distance
GATE_M_LD2420 = 0.7             # an LD2420 has 16 gates of ~0.7 m (it is the one whose description has radar_apply)
GATES = range(0, 16)
GATE_ROLES = {"radar_move_threshold": ("threshold", "move"), "radar_still_threshold": ("threshold", "still"),
              "radar_move_energy": ("energy", "move"), "radar_still_energy": ("energy", "still")}
ONE_ROLES = ("radar_max_move_gate", "radar_max_still_gate", "radar_timeout", "radar_min_gate", "radar_max_gate")
MODULE_CAL_S = (30, 300)        # the module's own calibration (LD2420 Calibrate mode): seconds of the empty room
OLD_FW = "the radar module firmware is older than 1.5.4: it has Simple mode only, no calibration of its own"
# the energies come at most every 2 s: 10 s is the shortest measure worth having; gap: seconds between two writes
# (an LD2410 drops writes sent back to back, 3 s was enough on radar-1); readback: how long the states may take after
# radar_query_params; tries: how often a value is written at most (once, then again while it does not take)
# still_seconds: how long the person sits still first; leave_s: after "I have left" the room is not read for this long
# (the person walking out is no noise); min_ratio: a threshold under this many times the noise is warned about;
# live_s: how often the card's live state is read
DEFAULTS = {"seconds": 30, "margin": 10, "timeout_max": 600, "gap": 3.0, "readback": 8, "tries": 3,
            "still_seconds": 30, "leave_s": 15, "min_ratio": 3.0, "live_s": 5, **_triggers.DEFAULTS}
LIMITS = {"seconds": (10, 300), "margin": (0, 100), "timeout_max": (10, 65535), "gap": (0.5, 10), "readback": (2, 30),
          "tries": (1, 5), "still_seconds": (10, 300), "leave_s": (0, 120), "min_ratio": (1, 10), "live_s": (2, 60), **_triggers.LIMITS}
FLOATS = ("gap", "min_ratio")
CEILING = 100                   # the top of the radar's scale: a threshold there makes the gate deaf
IDLE_S = 20                     # the window stopped asking this long: engineering mode off
MAX_S = 900                     # no calibration runs longer
MAX_SESSIONS = 3
RETAINED_S = 3                  # the zones' own connection: how long the retained states may take
MAX_JOBS = 20                   # finished writes kept for the windows that follow them
_lock = threading.RLock()
_sessions = {}                  # session id -> Session
_jobs = {}                      # job id -> Writer


# ---- what a description offers ----
def spec_of(desc: dict) -> dict:
    """The radar entities of a description (topics already expanded): {threshold: {move: {gate: e}, still}, energy: {...},
    one: {role: e}, engineering, query: e | None, presence: [e]}; e = {state, command, min, max, step, unit, name, on, off, press}."""
    out = {"threshold": {"move": {}, "still": {}}, "energy": {"move": {}, "still": {}}, "one": {}, "engineering": None, "query": None, "presence": [],
           "apply": None, "mode": None, "firmware": None}
    for e in (desc or {}).get("entities") or []:
        if not isinstance(e, dict):
            continue
        role = e.get("role")
        x = {"state": e.get("state_topic") if isinstance(e.get("state_topic"), str) else "",
             "command": e.get("command_topic") if isinstance(e.get("command_topic"), str) else "",
             "min": _num(e.get("min"), 0), "max": _num(e.get("max"), 100), "step": _num(e.get("step"), 1),
             "unit": str(e.get("unit") or ""), "name": str(e.get("name") or role or "")[:60],
             "on": str(e.get("payload_on") or "ON"), "off": str(e.get("payload_off") or "OFF"), "press": str(e.get("payload_press") or "PRESS")}
        if role in GATE_ROLES:
            gate = e.get("gate")
            kind, way = GATE_ROLES[role]
            if isinstance(gate, int) and not isinstance(gate, bool) and gate in GATES and (x["command"] or kind == "energy") and x["state"]:
                out[kind][way][gate] = x
        elif role in ONE_ROLES and x["command"]:
            out["one"][role] = x
        elif role == "radar_engineering" and x["command"]:
            out["engineering"] = x
        elif role == "radar_query_params" and x["command"]:
            out["query"] = x                                # the device publishes its settings again
        elif role == "radar_apply" and x["command"]:
            out["apply"] = x                                # LD2420: the numbers only stage, this writes them into the module
        elif role == "radar_mode" and x["command"] and "Calibrate" in (e.get("options") or []):
            out["mode"] = x                                 # LD2420: Calibrate samples the empty room in the module
        elif role == "radar_firmware" and x["state"]:
            out["firmware"] = x
        elif e.get("domain") == "binary_sensor" and x["state"]:
            out["presence"].append(x)
    for kind in ("threshold", "energy"):                   # an LD2410 has gates 0..8: a gate beyond is no gate of it
        for way in ("move", "still"):
            out[kind][way] = {g: x for g, x in out[kind][way].items() if g < n_gates(out)}
    return out


def can_edit(spec: dict) -> bool:
    return bool(spec["threshold"]["move"] or spec["threshold"]["still"] or spec["one"])


def can_calibrate(spec: dict) -> bool:
    return bool(spec["engineering"] and (spec["energy"]["move"] or spec["energy"]["still"])
                and (spec["threshold"]["move"] or spec["threshold"]["still"]))


def n_gates(spec: dict) -> int:
    """16 gates on an LD2420 (radar_apply in its description), 9 on an LD2410."""
    return 16 if spec["apply"] else 9


def can_module_calibrate(spec: dict) -> bool:
    """The module calibrates itself (LD2420: Calibrate mode, then Apply keeps what it found)."""
    return bool(spec["mode"] and spec["apply"])


def gate_m(spec: dict) -> float:
    return GATE_M_LD2420 if spec["apply"] else GATE_M


def _num(v, default):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def reading(v):
    """A radar number as a finite float, else None: a module may say "nan" or "inf" (a gate it could not measure), which
    float() takes but JSON cannot carry (a session or live view would answer 500)."""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _gates(spec: dict) -> list:
    g = set()
    for kind in ("threshold", "energy"):
        for way in ("move", "still"):
            g |= set(spec[kind][way])
    return list(range(max(g) + 1)) if g else []


def propose(peak: dict, old: dict, margin, lo=0, hi=100) -> dict:
    """{gate: threshold}: the background peak of a gate + margin, within lo..hi; a gate never sampled keeps its old value,
    a gate whose value the device never said gets None (not written: the device may ignore it there)."""
    m = max(0, min(100, margin))
    out = {}
    for g in set(peak) | set(old):
        p = peak.get(g)
        out[g] = None if old.get(g) is None else old[g] if p is None else max(lo, min(hi, round(p + m)))
    return out


def assess(noise: dict, thresholds: dict, sit: dict, min_ratio: float, ceiling=CEILING) -> dict:
    """{gate: {ratio, warn, warns}} for thresholds over the measured noise. warns, all that hold: `ceiling` (at the top of
    the scale, a number or {gate: top}: refused, also with no noise reading), `deaf` (at or above the sitting person's
    energy), `thin` (under min_ratio times the noise, compared unrounded); warn is the first of them or None. ratio is cut
    down to 0.1 for the display only. A gate with no threshold, or no noise reading and under the ceiling, has no entry."""
    out = {}
    for g, t in thresholds.items():
        if t is None:
            continue
        top = ceiling.get(g, CEILING) if isinstance(ceiling, dict) else ceiling
        n = noise.get(g)
        warns = ["ceiling"] if t >= top else []
        if n is None and not warns:
            continue
        if n is not None and sit.get(g) is not None and sit[g] > n and t >= sit[g]:
            warns.append("deaf")
        if n is not None and n > 0 and t < min_ratio * n:
            warns.append("thin")
        ratio = math.floor(t * 10 / n + 1e-9) / 10 if n is not None and n > 0 else None
        out[g] = {"ratio": ratio, "warn": warns[0] if warns else None, "warns": warns}
    return out


def _of_device(dev_id: str):
    """(device, node, spec) of a generic-MQTT device whose description names radar entities; 404 otherwise."""
    dev = core.DEVICES.get(dev_id)
    fw = core.use("fwdesc")
    if dev is None or dev.get("transport") != "mqtt" or fw is None:
        raise HTTPException(404, "no such radar device")
    node, desc = fw.description_of(dev)
    spec = spec_of(desc or {})
    if not can_edit(spec):
        raise HTTPException(404, "no such radar device")
    return dev, node, spec


def radar_devices() -> dict:
    """{device id: {calibrate, hide, zones, hold}}: the devices whose description has radar entities (zones) and those
    with a presence that can be held (hold); hide = their card's channels the radar section shows instead (per gate)."""
    fw = core.use("fwdesc")
    out = {}
    for dev in list(core.DEVICES.values()) if fw is not None else []:
        if dev.get("transport") != "mqtt":
            continue
        try:
            spec = spec_of(fw.description_of(dev)[1] or {})
        except Exception:                                   # noqa: BLE001 - one bad record must not hide the others
            continue
        if not can_edit(spec):
            continue
        topics = {x["state"] for k in ("threshold", "energy") for w in ("move", "still") for x in spec[k][w].values()}
        topics |= {x["state"] for x in spec["one"].values()} | ({spec["engineering"]["state"]} if spec["engineering"] else set())
        hide = [c["code"] for c in dev.get("controls") or [] if c.get("state_topic") in topics]
        out[dev["id"]] = {"calibrate": can_calibrate(spec), "module_calibrate": can_module_calibrate(spec), "hide": hide, "zones": True}
    for dev_id in _hold.candidates():                       # "Keep presence while still": any radar with a presence
        out.setdefault(dev_id, {"calibrate": False, "module_calibrate": False, "hide": [], "zones": False})["hold"] = True
    return out


# ---- settings (the wizard remembers what was used last) ----
def _settings_path():
    return core.plugin_data("radar") / "settings.json"


def settings() -> dict:
    try:
        raw = json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = {}
    out = dict(DEFAULTS)
    for k in LIMITS:
        v = raw.get(k) if isinstance(raw, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = _clamp(k, v)
    return out


_triggers.SETTINGS = lambda: settings()


def _clamp(k: str, v):
    lo, hi = LIMITS[k]
    v = max(lo, min(hi, v))
    return round(float(v), 1) if k in FLOATS else int(v)


def _remember(**kw) -> dict:
    cur = settings()
    for k, v in kw.items():
        cur[k] = _clamp(k, v)
    p = _settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    core.atomic_json_dump(p, cur, indent=1)
    return cur


# ---- the broker: a calibration's own connection (tests put a fake here) ----
class Bus:
    """One connection of the plug-in's own (docs/plugins.md): subscribe to the radar's topics, publish its commands."""

    def __init__(self, on_message):
        self.cli = core.paho.Client(core.paho.CallbackAPIVersion.VERSION2, client_id=f"home-radar-{uuid.uuid4().hex[:6]}")
        self.cli.on_message = lambda c, u, m: on_message(m.topic, m.payload.decode("utf-8", "replace"), bool(m.retain))

    def open(self, topics) -> None:
        core.mqtt_auth(self.cli).connect(core.MQTT_HOST, core.MQTT_PORT, keepalive=15)
        for t in sorted(set(topics)):
            self.cli.subscribe(t)
        self.cli.loop_start()

    def publish(self, topic: str, payload: str) -> None:
        info = self.cli.publish(topic, payload, qos=1)
        info.wait_for_publish(timeout=3)
        if not info.is_published():
            raise RuntimeError(f"{topic}: not published")

    def close(self) -> None:
        try:
            self.cli.loop_stop()
            self.cli.disconnect()
        except Exception:                                   # noqa: BLE001
            pass


BUS = Bus


# ---- engineering mode: switched off again whatever happens ----
def _open_path():
    return core.plugin_state("radar") / "open.json"


def _open_list() -> dict:
    try:
        raw = json.loads(_open_path().read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _mark_open(sid: str, topic: str, on: bool, off: str = "OFF") -> None:
    """A session whose engineering mode is (maybe) on: a restart switches it off from this list."""
    with _lock:
        cur = _open_list()
        if on:
            cur[sid] = {"topic": topic, "off": off, "since": time.time()}
        else:
            cur.pop(sid, None)
        core.atomic_json_dump(_open_path(), cur, indent=1)


def engineering_off(topic: str, bus=None, off: str = "OFF") -> bool:
    """OFF to the engineering switch: through the session's connection, else the house's own; False when neither took it."""
    if bus is not None:
        try:
            bus.publish(topic, off)
            return True
        except Exception as e:                              # noqa: BLE001
            core.log.warning(f"[radar] {topic}: OFF through the session failed: {e}")
    try:
        core.mqtt_pub(core.mqtt_client, topic, off)
        return True
    except Exception as e:                                  # noqa: BLE001
        core.log.warning(f"[radar] {topic}: OFF failed, retried in a moment: {e}")
        return False


# ---- writing: paced, read back, retried (tests put a fake clock here) ----
def _clock() -> float:
    return time.monotonic()


def _wait(stop: threading.Event, seconds: float) -> bool:
    """Sleep up to `seconds`; True when the write was stopped meanwhile."""
    return stop.wait(seconds)


def _spawn(fn) -> None:
    threading.Thread(target=fn, name="radar-write", daemon=True).start()


class _Stopped(Exception):
    pass


def _same(a, b) -> bool:
    return a is not None and b is not None and abs(float(a) - float(b)) < 1e-6


class Writer:
    """One Apply in the background: the values that differ from the device's are written one by one `gap` s apart, then
    radar_query_params is pressed and the states compared with what was asked; what did not take is written again (`tries`
    in all). state: reading -> writing -> checking -> done | stopped | error. bus None: an own connection, whose retained
    states are the current values; else the session's, and `current(item)` says what the device said last."""

    def __init__(self, dev_id: str, items: list, query, st: dict, bus=None, current=None, on_end=None, apply=None):
        self.id, self.dev, self.items, self.query, self.apply = uuid.uuid4().hex[:12], dev_id, items, query, apply
        self.gap, self.readback, self.tries = st["gap"], st["readback"], st["tries"]
        self.bus, self._own, self.current, self.on_end = bus, bus is None, current, on_end
        self.said = {}                                      # state topic -> value (the own connection)
        self.state, self.error, self.sent, self.total, self.round = "reading", "", 0, 0, 0
        self.stop, self.thread, self._last, self.ended = threading.Event(), None, None, 0.0
        for x in items:
            x.update(ok=None, tries=0, unchanged=False)

    def running(self) -> bool:
        return self.state in ("reading", "writing", "checking")

    def on_message(self, topic: str, payload: str, retained: bool) -> None:
        v = reading(payload)
        if v is None:
            return
        with _lock:
            self.said[topic] = v

    def _now(self, x):
        if self.current is not None:
            return self.current(x)
        with _lock:
            return self.said.get(x["state"])

    def _publish(self, topic: str, payload: str) -> None:
        if self._last is not None:
            left = self.gap - (_clock() - self._last)
            if left > 0 and _wait(self.stop, left):
                raise _Stopped
        if self.stop.is_set():
            raise _Stopped
        self.bus.publish(topic, payload)
        self._last = _clock()

    def _settle(self, seconds: float, done, at_least: float = 0) -> None:
        start = _clock()
        while _clock() < start + at_least or (not done() and _clock() < start + seconds):
            if _wait(self.stop, 0.25):
                raise _Stopped

    def _set(self, **kw) -> None:
        with _lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def run(self) -> None:
        self.thread = threading.current_thread()            # a close joins it (a stop before this: nothing is sent)
        try:
            heard = [x for x in self.items if x["state"]]  # no state topic: written once, never read back (ok None)
            if self._own:
                self.bus = BUS(self.on_message)
                self.bus.open([x["state"] for x in heard])
                self._settle(RETAINED_S, lambda: all(self._now(x) is not None for x in heard))
            todo = [x for x in self.items if not _same(self._now(x), x["value"])]
            with _lock:
                for x in self.items:
                    if x not in todo:
                        x.update(ok=True, unchanged=True)
                self.total = len(todo)
            while todo and self.round < self.tries:
                self._set(state="writing", round=self.round + 1, total=self.total + (len(todo) if self.round else 0))
                for x in todo:
                    self._publish(x["command"], _fmt(x["value"]))
                    with _lock:
                        x["tries"] += 1
                        self.sent += 1
                if self.apply:                              # LD2420: the numbers only staged them; Apply writes the module
                    self._publish(self.apply["command"], self.apply["press"])
                self._set(state="checking")
                if self.query:
                    self._publish(self.query["command"], self.query["press"])
                # at least `gap`: a write's own echo may say the new value before the read-back says the real one
                self._settle(self.readback, lambda: all(_same(self._now(x), x["value"]) for x in todo if x["state"]), self.gap)
                with _lock:
                    for x in todo:
                        x["ok"] = _same(self._now(x), x["value"]) if x["state"] else None
                todo = [x for x in todo if x["ok"] is False]
            self._set(state="done")
        except _Stopped:
            self._set(state="stopped")
        except Exception as e:                              # noqa: BLE001 - the window shows it
            core.log.warning(f"[radar] {self.dev}: write failed: {e}")
            self._set(state="error", error=f"the thresholds were not sent: {e}")
        finally:
            if self._own and self.bus is not None:
                self.bus.close()
            self._set(ended=time.time())
            if self.on_end is not None:
                self.on_end(self)

    def view(self) -> dict:
        with _lock:
            return {"id": self.id, "device": self.dev, "state": self.state, "error": self.error, "sent": self.sent,
                    "total": self.total, "round": self.round, "gap": self.gap, "tries": self.tries,
                    "items": [{k: x.get(k) for k in ("key", "way", "gate", "value", "ok", "tries", "unchanged")} for x in self.items]}


def _start_writer(w: Writer, owner=None) -> Writer:
    """One write per device at a time (409); the finished ones beyond MAX_JOBS are forgotten. owner (a Session) knows
    its writer before it starts, so that a close at any moment stops it."""
    with _lock:
        if any(j.dev == w.dev and j.running() for j in _jobs.values()):
            raise HTTPException(409, "values are being written to this device already")
        done = sorted((j for j in _jobs.values() if not j.running()), key=lambda j: j.ended)
        for j in done[:max(0, len(_jobs) + 1 - MAX_JOBS)]:
            _jobs.pop(j.id, None)
        _jobs[w.id] = w
        if owner is not None:
            owner.writer = w
    _spawn(w.run)
    return w


class Session:
    """One calibration of one device: sampling -> sampled -> (apply) checking -> closed; error at any step."""

    def __init__(self, dev_id: str, spec: dict, seconds: int, sit_s: int = 0):
        self.id, self.dev, self.spec = uuid.uuid4().hex[:12], dev_id, spec
        self.state, self.error, self.seconds = "starting", "", seconds
        self.sit_s, self.grace = sit_s, 0                    # sit_s > 0: sitting still comes first; grace: leave time
        self.sit = {"move": {}, "still": {}}
        self.t0 = self.seen = time.time()
        self.created = self.t0
        self.live = {"move": {}, "still": {}}
        self.peak = {"move": {}, "still": {}}
        self.old = {"move": {}, "still": {}}
        self.now = {"move": {}, "still": {}}               # the thresholds as the device last said (read back after Apply)
        self.presence = {}
        self.eng, self.eng_on, self.eng_off = spec["engineering"]["command"], spec["engineering"]["on"], spec["engineering"]["off"]
        self._topic = {}                                    # state topic -> ("energy" | "threshold" | "presence", way, gate)
        for kind in ("energy", "threshold"):
            for way in ("move", "still"):
                for g, x in spec[kind][way].items():
                    self._topic[x["state"]] = (kind, way, g)
        for x in spec["presence"]:
            self._topic[x["state"]] = ("presence", x["name"], None)
        self.bus = self.writer = None

    def on_message(self, topic: str, payload: str, retained: bool) -> None:
        what = self._topic.get(topic)
        if what is None:
            return
        kind, way, g = what
        if kind == "presence":
            self.presence[way] = payload.strip().upper() in ("ON", "TRUE", "1")
            return
        v = reading(payload)
        if v is None:
            return
        with _lock:
            if kind == "threshold":
                self.old[way].setdefault(g, v)              # the value before anything of this session
                self.now[way][g] = v
            elif not retained:                              # an energy kept from before is no reading of now
                self.live[way][g] = v
                if self.state == "sitting":
                    self.sit[way][g] = max(v, self.sit[way].get(g, v))
                elif self.state == "sampling" and time.time() >= self.t0 + self.grace:
                    self.peak[way][g] = max(v, self.peak[way].get(g, v))

    def start(self) -> None:
        self.bus = BUS(self.on_message)
        _mark_open(self.id, self.eng, True, self.eng_off)
        try:
            self.bus.open(list(self._topic))
            self.bus.publish(self.eng, self.eng_on)
        except Exception as e:                              # noqa: BLE001
            self.fail(f"the radar did not take engineering mode: {e}")
            raise
        if self.sit_s:
            with _lock:
                self.t0, self.state = time.time(), "sitting"
        else:
            self.sample(self.seconds)

    def sample(self, seconds: int, grace: int = 0) -> None:
        with _lock:
            self.peak = {"move": {}, "still": {}}
            self.seconds, self.grace, self.t0, self.state = seconds, grace, time.time(), "sampling"

    def tick(self, now: float) -> None:
        with _lock:
            if self.state == "sampling" and now - self.t0 >= self.grace + self.seconds:
                self.state = "sampled"
            elif self.state == "sitting" and now - self.t0 >= self.sit_s:
                self.state = "sat"

    def apply(self, move: dict, still: dict) -> Writer:
        """The thresholds written in the background on the session's connection (never one whose value the device did not
        say; the Writer skips the ones it has already); engineering stays on for the check."""
        items = []
        with _lock:
            if self.writer is not None and self.writer.running():
                raise HTTPException(409, "values are being written to this device already")
            for way, vals in (("move", move), ("still", still)):
                for g, v in vals.items():
                    x = self.spec["threshold"][way].get(g)
                    if x is not None and v is not None and self.old[way].get(g) is not None:
                        items.append({"key": "threshold", "way": way, "gate": g, "value": v, "state": x["state"], "command": x["command"]})
            self.state = "checking"

        def current(x):
            with _lock:
                return self.now[x["way"]].get(x["gate"])
        return _start_writer(Writer(self.dev, items, self.spec["query"], settings(), self.bus, current, self._written), self)

    def _written(self, w: Writer) -> None:
        with _lock:
            for x in w.items:
                if x["ok"]:
                    self.old[x["way"]][x["gate"]] = x["value"]
        if w.state == "error":
            self.fail(w.error)

    def fail(self, why: str) -> None:
        core.log.warning(f"[radar] {self.dev}: {why}")
        self.error = why
        self.close("error")

    def close(self, state: str = "closed") -> bool:
        """Engineering off and the connection closed; True when the OFF was taken (else the loop retries it)."""
        with _lock:
            if self.state in ("closed", "error") and self.bus is None:
                return True
            self.state = state
            bus, self.bus, w = self.bus, None, self.writer
        if w is not None and w.running():                   # stopped first: no write may follow the OFF
            w.stop.set()
            if w.thread is not None and w.thread is not threading.current_thread():
                w.thread.join(timeout=10)
        ok = engineering_off(self.eng, bus, self.eng_off)
        if bus is not None:
            bus.close()
        if ok:
            _mark_open(self.id, self.eng, False)
        with _lock:
            _sessions.pop(self.id, None)
        return ok

    def view(self) -> dict:
        lst = lambda d: [d.get(g) for g in _gates(self.spec)]          # noqa: E731
        with _lock:
            return {"id": self.id, "device": self.dev, "state": self.state, "error": self.error, "seconds": self.seconds,
                    "elapsed": round(time.time() - self.t0, 1), "gates": _gates(self.spec), "gate_m": GATE_M,
                    "sit_seconds": self.sit_s, "grace": self.grace,
                    "sit": {w: lst(self.sit[w]) for w in ("move", "still")},
                    "live": {w: lst(self.live[w]) for w in ("move", "still")},
                    "peak": {w: lst(self.peak[w]) for w in ("move", "still")},
                    "old": {w: lst(self.old[w]) for w in ("move", "still")},
                    "now": {w: lst(self.now[w]) for w in ("move", "still")},
                    "presence": [{"name": k, "on": v} for k, v in sorted(self.presence.items())],
                    "job": self.writer.view() if self.writer is not None else None}


def _fmt(v) -> str:
    return str(int(v)) if float(v) == int(v) else str(v)


def _session(sid: str) -> Session:
    with _lock:
        s = _sessions.get(sid)
    if s is None:
        raise HTTPException(404, "no such calibration (it ended)")
    s.seen = time.time()
    return s


def reap(now: float = None) -> None:
    """Sessions the window stopped asking about (IDLE_S) or that ran too long (MAX_S) end; OFFs that failed are sent again."""
    now = time.time() if now is None else now
    with _lock:
        live = list(_sessions.values())
    for s in live:
        s.tick(now)
        if now - s.seen > IDLE_S or now - s.created > MAX_S:
            core.log.info(f"[radar] {s.dev}: calibration left open, engineering mode off")
            s.close("closed")
    with _lock:
        mine = {s.id for s in _sessions.values()}
        left = {sid: r for sid, r in _open_list().items() if sid not in mine}
    for sid, r in left.items():                              # a restart, or an OFF that did not go out
        if engineering_off(str(r.get("topic") or ""), off=str(r.get("off") or "OFF")):
            _mark_open(sid, "", False)


MODULE_TIMEOUT_S = 10           # an LD2420 keeps presence 30 s after the last movement, then the house's leave delay


def _defaults_path():
    return core.plugin_data("radar") / "module-defaults.json"


def module_defaults() -> list:
    """Once per radar with its own calibration (LD2420), online: its presence timeout set to MODULE_TIMEOUT_S and
    applied, so a light goes off soon after the room empties. Done once: a value set later on the card stays.
    -> the devices it started on."""
    fw = core.use("fwdesc")
    try:
        done = set(json.loads(_defaults_path().read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        done = set()
    started = []
    for dev in list(core.DEVICES.values()) if fw is not None else []:
        if dev.get("transport") != "mqtt" or dev["id"] in done or core.is_offline(dev["id"]):
            continue
        try:
            spec = spec_of(fw.description_of(dev)[1] or {})
        except Exception:                                   # noqa: BLE001 - one bad record must not stop the others
            continue
        x = spec["one"].get("radar_timeout")
        if not can_module_calibrate(spec) or x is None or not spec["apply"]:
            continue
        item = {"key": "timeout", "way": None, "gate": None, "value": _in_range(_capped("timeout", x), MODULE_TIMEOUT_S, "timeout"),
                "state": x["state"], "command": x["command"]}
        _start_writer(Writer(dev["id"], [item], spec["query"], settings(), apply=spec["apply"]))
        core.log.info(f"[radar] {dev['id']}: module presence timeout set to {MODULE_TIMEOUT_S} s (once)")
        done.add(dev["id"])
        started.append(dev["id"])
    if started:
        p = _defaults_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        core.atomic_json_dump(p, sorted(done), indent=1)
    return started


def _loop() -> None:
    n = 0
    while True:
        try:
            reap()
            _hold.tick()
            _triggers.tick()
            n += 1
            if n % 30 == 1:                                 # about a minute: a radar paired meanwhile
                module_defaults()
        except Exception as e:                              # noqa: BLE001
            core.log.warning(f"[radar] reap: {e}")
        time.sleep(2)


# ---- routes (the house token: the owner's dashboard only) ----
def _gate_list(v, name: str, n: int = 9) -> dict:
    if v is None:
        return {}
    if not isinstance(v, list) or len(v) > n:
        raise HTTPException(400, f"{name}: a list of at most {n} numbers")
    out = {}
    for g, x in enumerate(v):
        if x is None:
            continue
        if not isinstance(x, (int, float)) or isinstance(x, bool):
            raise HTTPException(400, f"{name}: a list of at most {n} numbers")
        out[g] = x
    return out


def _in_range(x: dict, v, name: str):
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not x["min"] <= v <= x["max"]:
        raise HTTPException(400, f"{name}: {x['min']}-{x['max']}")
    return v


class ConfigBody(core.Body):
    move: list | None = None
    still: list | None = None
    max_move_gate: float | None = None
    max_still_gate: float | None = None
    timeout: float | None = None
    min_gate: float | None = None                         # LD2420
    max_gate: float | None = None


class ModuleBody(core.Body):
    seconds: int | None = None


class SettingsBody(core.Body):
    seconds: int | None = None
    margin: int | None = None
    timeout_max: int | None = None
    gap: float | None = None
    readback: int | None = None
    tries: int | None = None
    still_seconds: int | None = None
    leave_s: int | None = None
    min_ratio: float | None = None
    live_s: int | None = None
    trig_n: int | None = None
    trig_blip_s: int | None = None
    trig_window_s: int | None = None
    trig_log: int | None = None


def _capped(key: str, x: dict) -> dict:
    """The hold time within timeout_max (the device takes 0..65535 s, more than a room ever needs)."""
    return {**x, "max": min(x["max"], settings()["timeout_max"])} if key == "timeout" else x


class StartBody(core.Body):
    seconds: int | None = None
    sit: bool | None = None


class ProposeBody(core.Body):
    margin: int | None = None


class ApplyBody(core.Body):
    move: list | None = None
    still: list | None = None


def _checks(s, move: dict, still: dict) -> dict:
    """assess() of the thresholds (lists per gate) over the session's noise and the sitting phase; the ceiling of a gate is
    the one api_apply refuses: min(its max, CEILING)."""
    ratio = settings()["min_ratio"]
    gates = _gates(s.spec)
    top = {w: {g: min(x["max"], CEILING) for g, x in s.spec["threshold"][w].items()} for w in ("move", "still")}
    with _lock:
        res = {w: assess(s.peak[w], vals, s.sit[w], ratio, top[w]) for w, vals in (("move", move), ("still", still))}
    return {w: [res[w].get(g) for g in gates] for w in res}


@core.app.get("/api/radar/devices")
def api_devices(request: Request):
    core.house_token_only(request)
    return {"devices": radar_devices()}


def live_of(dev_id: str, now: float = None) -> dict:
    """The card's live state: the presence, what the radar sees, why it is held and when it lets go, and the energy of
    each gate (only while engineering mode is on) against the thresholds, all from what the core already has."""
    now = time.time() if now is None else now
    dev = core.DEVICES.get(dev_id) or {}
    pres = _hold.presence_of(dev)
    h = _hold.view(dev_id)
    cfg = _hold.config(dev_id)
    vals = core.status_copy(dev_id, {}).get("values") or {}
    if not cfg.get("on"):                                   # the targets are read only while the hold is on: unknown
        h = {**h, "raw": None, "moving": None, "still": None, "gate": None, "door_gate": None, "held": False}
    out = {"device": dev_id, "hold_on": bool(cfg.get("on")), "present": vals.get(pres["code"]) if pres else None,
           "raw": h["raw"], "moving": h["moving"], "still": h["still"], "gate": h["gate"], "held": bool(h["held"]),
           "since": h["since"], "released": h["released"], "silent_s": cfg["silent_s"], "energy": None,
           "last_motion_s": round(now - h["last_motion"]) if h["held"] and h["last_motion"] else None,
           "release": _hold.expected_release(dev_id, now) if h["held"] else None, "live_s": settings()["live_s"],
           "door_gate": h["door_gate"], "gate_cm": h["gate_cm"], "triggers": _triggers.view(dev_id, now)}
    fw = core.use("fwdesc")
    try:
        spec = spec_of(fw.description_of(dev)[1] or {}) if fw is not None else None
    except Exception:                                       # noqa: BLE001 - a bad record: no bars, the words stay
        spec = None
    code = {c.get("state_topic"): c["code"] for c in dev.get("controls") or [] if c.get("state_topic")}
    eng = spec["engineering"] if spec else None
    eng_v = vals.get(code.get(eng["state"])) if eng and eng["state"] else None
    eng_on = eng_v is True or str(eng_v).strip().lower() in {"on", "true", "1", str(eng["on"]).lower()} if eng else False
    if spec and eng_on and (spec["energy"]["move"] or spec["energy"]["still"]):
        gates = _gates(spec)

        def col(kind, way):
            return [reading(vals.get(code.get(spec[kind][way][g]["state"]))) if g in spec[kind][way] else None for g in gates]
        out["energy"] = {"gates": gates, "gate_m": gate_m(spec), "move": col("energy", "move"), "still": col("energy", "still"),
                         "move_threshold": col("threshold", "move"), "still_threshold": col("threshold", "still")}
    return out


@core.app.get("/api/radar/{dev_id}/live")
def api_live(dev_id: str, request: Request):
    """The live state in words and bars: {present, moving, still, gate, held, since, last_motion_s, release: {why, in_s},
    energy: {gates, move, still, move_threshold, still_threshold} | null, live_s}."""
    core.house_token_only(request)
    dev = core.DEVICES.get(dev_id)
    if _hold.presence_of(dev) is None:
        raise HTTPException(404, "no such radar device")
    return live_of(dev_id)


@core.app.get("/api/radar/{dev_id}")
def api_config(dev_id: str, request: Request):
    """The zones as the device keeps them (its retained states), the limits, and the wizard's last settings."""
    core.house_token_only(request)
    dev, node, spec = _of_device(dev_id)
    gates = _gates(spec)
    topics = [x["state"] for w in ("move", "still") for x in spec["threshold"][w].values()] + [x["state"] for x in spec["one"].values()]
    got = core.retained_values(topics, timeout=3.0) if topics else {}

    def val(x):
        return reading(got.get(x["state"]))
    first = next((x for w in ("move", "still") for x in spec["threshold"][w].values()), {"min": 0, "max": 100, "step": 1, "unit": "%"})
    fw_v = core.retained_values([spec["firmware"]["state"]], timeout=2.0).get(spec["firmware"]["state"]) if spec["firmware"] else None
    return {"device": dev_id, "node": node, "gates": gates, "gate_m": gate_m(spec), "calibrate": can_calibrate(spec),
            "module_calibrate": can_module_calibrate(spec), "firmware": fw_v,
            "move": [val(spec["threshold"]["move"][g]) if g in spec["threshold"]["move"] else None for g in gates],
            "still": [val(spec["threshold"]["still"][g]) if g in spec["threshold"]["still"] else None for g in gates],
            "limits": {k: first[k] for k in ("min", "max", "step", "unit")},
            "one": {r.removeprefix("radar_"): {"value": val(x), "min": x["min"], "max": _capped(r.removeprefix("radar_"), x)["max"],
                                               "step": x["step"], "unit": x["unit"]} for r, x in spec["one"].items()},
            "settings": settings()}


@core.app.post("/api/radar/{dev_id}")
def api_config_set(dev_id: str, body: ConfigBody, request: Request):
    """The zones edited by hand, written in the background like an Apply (paced, read back, retried) on a connection of
    its own; the job at once (GET /api/radar/jobs/{id} follows it). Nothing about engineering mode."""
    core.house_token_only(request)
    dev, node, spec = _of_device(dev_id)
    items = []
    for way, vals in (("move", _gate_list(body.move, "move", n_gates(spec))), ("still", _gate_list(body.still, "still", n_gates(spec)))):
        for g, v in vals.items():
            x = spec["threshold"][way].get(g)
            if x is not None:
                items.append({"key": "threshold", "way": way, "gate": g, "value": _in_range(x, v, f"{way} {g}"),
                              "state": x["state"], "command": x["command"]})
    for key in ("max_move_gate", "max_still_gate", "timeout", "min_gate", "max_gate"):
        v = getattr(body, key)
        x = spec["one"].get("radar_" + key)
        if v is not None and x is not None:
            items.append({"key": key, "way": None, "gate": None, "value": _in_range(_capped(key, x), v, key),
                          "state": x["state"], "command": x["command"]})
    return _start_writer(Writer(dev_id, items, spec["query"], settings(), apply=spec["apply"])).view()


class ModuleCal:
    """The module's own calibration (LD2420): Calibrate mode for `seconds` of the empty room, then Apply keeps the
    thresholds it found (and puts the module back to Normal). The mode must say Calibrate within a few seconds, else the
    module firmware is older than 1.5.4 (Simple mode only). A stop before the end sets Normal: nothing is kept.
    state: starting -> listening -> applying -> done | stopped | error; a job like a Writer (GET /api/radar/jobs/{id})."""

    def __init__(self, dev_id: str, spec: dict, seconds: int):
        self.id, self.dev, self.spec, self.seconds = uuid.uuid4().hex[:12], dev_id, spec, seconds
        self.state, self.error, self.left, self.ended, self.mode = "starting", "", seconds, 0.0, None
        self.stop, self.bus = threading.Event(), None

    def running(self) -> bool:
        return self.state in ("starting", "listening", "applying")

    def _said(self, topic: str, payload: str, retained: bool) -> None:
        if topic == self.spec["mode"]["state"]:
            with _lock:
                self.mode = payload

    def _set(self, **kw) -> None:
        with _lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def run(self) -> None:
        mode, apply = self.spec["mode"], self.spec["apply"]
        try:
            self.bus = BUS(self._said)
            self.bus.open([mode["state"]] if mode["state"] else [])
            self.bus.publish(mode["command"], "Calibrate")
            start = _clock()
            while self.mode != "Calibrate" and _clock() < start + 6:
                if _wait(self.stop, 0.25):
                    raise _Stopped
            if self.mode != "Calibrate":
                raise RuntimeError(OLD_FW)
            self._set(state="listening")
            end = _clock() + self.seconds
            while _clock() < end:
                self._set(left=max(0, round(end - _clock())))
                if _wait(self.stop, 0.5):
                    raise _Stopped
            self._set(state="applying", left=0)
            self.bus.publish(apply["command"], apply["press"])
            _wait(self.stop, 3)
            self._set(state="done")
        except _Stopped:
            self._normal()
            self._set(state="stopped")
        except Exception as e:                              # noqa: BLE001 - the window shows it
            self._normal()
            core.log.warning(f"[radar] {self.dev}: module calibration: {e}")
            self._set(state="error", error=str(e))
        finally:
            if self.bus is not None:
                self.bus.close()
            self._set(ended=time.time())

    def _normal(self) -> None:
        try:
            if self.bus is not None:
                self.bus.publish(self.spec["mode"]["command"], "Normal")
        except Exception:                                   # noqa: BLE001 - the module goes back to Normal at its next start
            pass

    def view(self) -> dict:
        with _lock:
            return {"id": self.id, "device": self.dev, "state": self.state, "error": self.error, "left": self.left,
                    "seconds": self.seconds, "mode": self.mode}


@core.app.post("/api/radar/{dev_id}/module-calibrate")
def api_module_calibrate(dev_id: str, body: ModuleBody, request: Request):
    """The module calibrates itself on the empty room for `seconds` (30-300, default 60), then Apply keeps it; the job
    at once (GET /api/radar/jobs/{id}, DELETE it to stop: nothing is kept then)."""
    core.house_token_only(request)
    dev, node, spec = _of_device(dev_id)
    if not can_module_calibrate(spec):
        raise HTTPException(409, "this radar has no calibration of its own (no Calibrate mode or Apply in its description)")
    lo, hi = MODULE_CAL_S
    return _start_writer(ModuleCal(dev_id, spec, max(lo, min(hi, body.seconds or 60)))).view()


@core.app.delete("/api/radar/jobs/{jid}")
def api_job_stop(jid: str, request: Request):
    core.house_token_only(request)
    with _lock:
        w = _jobs.get(jid)
    if w is None:
        raise HTTPException(404, "no such job")
    w.stop.set()
    return {"ok": True}


@core.app.get("/api/radar/jobs/{jid}")
def api_job(jid: str, request: Request):
    """A write in the background: {state, sent, total, round, items: [{key, way, gate, value, ok, tries, unchanged}]}."""
    core.house_token_only(request)
    with _lock:
        w = _jobs.get(jid)
    if w is None:
        raise HTTPException(404, "no such write (it is forgotten)")
    return w.view()


@core.app.patch("/api/radar/settings")
def api_settings(body: SettingsBody, request: Request):
    """The limits the dashboard sets: the longest hold time the zones offer (timeout_max), the seconds between two writes
    (gap, 0.5-10), the read-back wait (readback, 2-30 s), the tries (1-5), the defaults of the wizard."""
    core.house_token_only(request)
    out = _remember(**{k: v for k, v in body.model_dump().items() if v is not None})
    _triggers.drop_cfg()
    return out


@core.app.post("/api/radar/{dev_id}/calibrate")
def api_calibrate(dev_id: str, body: StartBody, request: Request):
    """Engineering mode on and the empty room sampled for `seconds` (remembered for the next time)."""
    core.house_token_only(request)
    dev, node, spec = _of_device(dev_id)
    if not can_calibrate(spec):
        raise HTTPException(409, "this radar has no engineering mode or no energies in its description")
    st = _remember(seconds=body.seconds) if body.seconds is not None else settings()
    with _lock:
        if any(s.dev == dev_id for s in _sessions.values()):
            raise HTTPException(409, "a calibration of this device runs already")
        if len(_sessions) >= MAX_SESSIONS:
            raise HTTPException(409, "too many calibrations at once")
        s = Session(dev_id, spec, st["seconds"], st["still_seconds"] if body.sit else 0)
        _sessions[s.id] = s
    try:
        s.start()
    except Exception as e:                                  # noqa: BLE001 - it is off again (fail closed it)
        raise HTTPException(502, f"the radar did not take engineering mode: {e}")
    return s.view()


@core.app.get("/api/radar/sessions/{sid}")
def api_session(sid: str, request: Request):
    """Live energies, the peaks so far and the old thresholds; each read keeps the session alive (IDLE_S)."""
    core.house_token_only(request)
    s = _session(sid)
    s.tick(time.time())
    return s.view()


@core.app.post("/api/radar/sessions/{sid}/propose")
def api_propose(sid: str, body: ProposeBody, request: Request):
    core.house_token_only(request)
    s = _session(sid)
    margin = _remember(margin=body.margin)["margin"] if body.margin is not None else settings()["margin"]
    gates = _gates(s.spec)
    out = {}
    with _lock:
        for way in ("move", "still"):
            spec = s.spec["threshold"][way]
            lo = min((x["min"] for x in spec.values()), default=0)
            hi = max((x["max"] for x in spec.values()), default=100)
            p = propose({g: v for g, v in s.peak[way].items() if g in spec}, {g: s.old[way].get(g) for g in spec}, margin, lo, hi)
            out[way] = [p.get(g) for g in gates]
    return {"margin": margin, **out, "min_ratio": settings()["min_ratio"],
            "checks": _checks(s, {g: v for g, v in enumerate(out["move"]) if v is not None},
                              {g: v for g, v in enumerate(out["still"]) if v is not None})}


@core.app.post("/api/radar/sessions/{sid}/check")
def api_check(sid: str, body: ApplyBody, request: Request):
    """The warnings for thresholds as edited: {checks: {move, still}: lists per gate of {ratio, warn} | null}."""
    core.house_token_only(request)
    s = _session(sid)
    return {"checks": _checks(s, _gate_list(body.move, "move"), _gate_list(body.still, "still")), "min_ratio": settings()["min_ratio"]}


@core.app.post("/api/radar/sessions/{sid}/apply")
def api_apply(sid: str, body: ApplyBody, request: Request):
    core.house_token_only(request)
    s = _session(sid)
    move, still = _gate_list(body.move, "move"), _gate_list(body.still, "still")
    for way, vals in (("move", move), ("still", still)):
        for g, v in vals.items():
            x = s.spec["threshold"][way].get(g)
            if x is not None:
                _in_range(x, v, f"{way} {g}")
                if v >= min(x["max"], CEILING):
                    raise HTTPException(400, f"{way} {g}: a threshold at the top of the scale makes the gate deaf")
    s.apply(move, still)                                    # in the background: `job` of the session's view follows it
    return s.view()


@core.app.post("/api/radar/sessions/{sid}/sample")
def api_sample(sid: str, body: StartBody, request: Request):
    """Retry: the empty room sampled again (engineering mode is still on)."""
    core.house_token_only(request)
    s = _session(sid)
    st = _remember(seconds=body.seconds) if body.seconds is not None else settings()
    s.sample(st["seconds"], st["leave_s"] if s.sit_s and s.state in ("sitting", "sat") else 0)
    return s.view()


@core.app.delete("/api/radar/sessions/{sid}")
def api_close(sid: str, request: Request):
    """Done or cancel: engineering mode off."""
    core.house_token_only(request)
    with _lock:
        s = _sessions.get(sid)
    if s is None:
        return {"ok": True, "off": True}
    return {"ok": True, "off": s.close("closed")}


core.STARTUP_TASKS.append(_loop)
