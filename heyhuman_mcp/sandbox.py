"""Sandbox simulator: a believable, deterministic, fully fictional HeyHuman session.

Nothing here touches the network. No real human is matched or dispatched.
A simulated clock advances with each tool call (not wall time), so a whole
session runs in seconds while the meter still shows realistic minutes.
"""
import base64
import hashlib
import math
import random
import re

from .png import Canvas

class ToolError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra


PRICE_PER_MIN = 1.00
WAITLIST_URL = "https://heyhuman.one/agents/?utm_source=github&utm_medium=oss"
NOTICE = ("SANDBOX: simulated data. No real human was matched or dispatched; HeyHuman is not live yet. "
          "Join the waitlist: " + WAITLIST_URL)

# Deterministic task rules, mirroring the server-side rules planned for live mode.
# (rule id, regex). Intentionally conservative; the live service will have the final say.
TASK_RULES = [
    ("no_following_people", r"\b(follow|tail|stalk|track|trail)\b.{0,40}\b(him|her|them|person|someone|guy|woman|man|ex|wife|husband|girlfriend|boyfriend|neighbou?r|employee)\b"),
    ("no_surveillance_of_private_persons", r"\b(spy|surveil|surveillance|watch (my|his|her|their) (ex|wife|husband|partner|neighbou?r)|who (comes|goes) (in|out|to)|license plates?|plate numbers?)\b"),
    ("no_filming_people_without_consent", r"\b(film|filming|photograph|record|recording|photos? of|videos? of|pictures? of|close-?ups? of|zoom in on)\s+(the |their |his |her |any |every |all |some )?(faces?|persons?|people|someone|kids?|children|women|woman|men|man|girls?|boys?|customers?|employees?|cashiers?|guards?|residents?|tenants?)\b"),
    ("no_private_property", r"\b(break in|break into|sneak in|sneak into|trespass|enter (the|their|his|her) (house|home|apartment|backyard|yard)|look (in|into|through) (the |their |his |her )?windows?|climb (over )?(the )?fence)\b"),
    ("nothing_illegal_or_dangerous", r"\b((buy|sell|get|score|pick up|deliver)\w* (some )?(drugs|cocaine|meth|weed|pills for)|cocaine|meth|(buy|carry|bring) (a |some )?(gun|weapon|ammo)|explosives?|steal|shoplift|vandali[sz]e|(spray|paint|do|leave) graffiti|bribe|fake id|counterfeit|deliver (a )?package for cash)\b"),
    ("nothing_sexual_or_harassing", r"\b(nude|naked|sexy|sexual|harass|threaten|intimidate|insult|yell at|confront)\b"),
    ("no_deception", r"\b(pretend to be|impersonate|pose as|lie to|posing as)\b"),
]

FIRST_NAMES = ["Jordan", "Maria", "Sam", "Priya", "Diego", "Alex", "Taylor", "Chen", "Aisha", "Marcus", "Riley", "Noor"]

SCENARIOS = {
    "shelf": {
        "match": r"\b(shelf|shelves|stock|in stock|aisle|price|store|pharmacy|grocery|shop|sku|product|planogram|facings?)\b",
        "place": "a pharmacy / grocery store (simulated)",
        "scenes": [
            ("street", "Store entrance from the sidewalk. Sign above the door reads 'PHARMACY'. Automatic doors, nobody in frame."),
            ("aisle", "Inside, aisle 7 header sign reads 'PAIN RELIEF'. Long shelf unit, ceiling lights, no people in frame."),
            ("shelf", "Close-up of the target shelf: 3 boxes of the requested item on the second shelf from the top, shelf tag '$9.49'."),
            ("tag", "Macro shot of the shelf price tag: '$9.49', unit price '$0.05/ct', barcode visible."),
        ],
        "events": [
            [{"type": "text_seen", "text": "PHARMACY", "where": "storefront sign"}],
            [{"type": "scene_changed", "score": 0.81}, {"type": "text_seen", "text": "AISLE 7 PAIN RELIEF"}],
            [{"type": "objects", "objects": [{"label": "product_box", "count": 3}, {"label": "shelf_tag", "count": 1}]},
             {"type": "speech", "text": "I see three boxes on the second shelf from the top."}],
            [{"type": "barcode", "value": "0300450449108", "format": "UPC-A"}, {"type": "text_seen", "text": "$9.49"}],
        ],
        "facts": {"in_stock": True, "count": 3, "price": "$9.49", "open": True, "exists": True, "matches_photos": True},
        "text": "Three boxes on the second shelf from the top, tag says $9.49.",
    },
    "listing": {
        "match": r"\b(listing|rental|apartment|house|building|airbnb|property|landlord|exterior|address|storefront exists|car for sale|dealer)\b",
        "place": "a residential street, public sidewalk only (simulated)",
        "scenes": [
            ("street", "Quiet residential street from the public sidewalk. Row of 3-storey brick buildings."),
            ("facade", "Front of the building matching the listing: house number '1420' above the door, 'FOR RENT' sign in a window."),
            ("detail", "Entrance close-up from the sidewalk: intercom panel, mailbox cluster, door in good condition."),
        ],
        "events": [
            [{"type": "location", "lat": 45.5191, "lon": -122.6794, "acc_m": 8, "note": "simulated coordinates"}],
            [{"type": "scene_changed", "score": 0.74}, {"type": "text_seen", "text": "1420"}, {"type": "text_seen", "text": "FOR RENT"}],
            [{"type": "objects", "objects": [{"label": "door", "count": 1}, {"label": "intercom", "count": 1}]},
             {"type": "speech", "text": "Building matches the photos from the outside. Staying on the sidewalk."}],
        ],
        "facts": {"exists": True, "matches_photos": True, "open": None, "in_stock": None, "count": 1, "price": None},
        "text": "The building exists and matches the listing photos from the outside.",
    },
    "street": {
        "match": r"\b(venue|open|closed|foot traffic|queue|line|crowd|parking|construction|street|restaurant|cafe|bar|event|traffic)\b",
        "place": "a commercial street (simulated)",
        "scenes": [
            ("street", "Commercial street, early evening. Cafe on the corner, sidewalk seating, passers-by (faces blurred on device)."),
            ("facade", "Venue front: neon sign 'OPEN', menu board, short queue of about 4 people (faces blurred)."),
            ("detail", "Side street: 2 free parking spots, construction barrier further down the block."),
        ],
        "events": [
            [{"type": "text_seen", "text": "OPEN"}, {"type": "objects", "objects": [{"label": "person_blurred", "count": 4}]}],
            [{"type": "scene_changed", "score": 0.66}, {"type": "speech", "text": "It's open, about four people in line."}],
            [{"type": "objects", "objects": [{"label": "car", "count": 6}, {"label": "free_parking_spot", "count": 2}]}],
        ],
        "facts": {"open": True, "count": 4, "exists": True, "in_stock": None, "price": None, "matches_photos": True},
        "text": "The venue is open; about four people in line; two free parking spots nearby.",
    },
    "generic": {
        "match": r".",
        "place": "the requested public location (simulated)",
        "scenes": [
            ("street", "Public street view near the requested location."),
            ("facade", "The spot described in the task, seen from public space."),
            ("detail", "Close-up of the detail the task asked about."),
        ],
        "events": [
            [{"type": "scene_changed", "score": 0.7}],
            [{"type": "speech", "text": "I'm at the spot. What exactly should I look at?"}],
            [{"type": "objects", "objects": [{"label": "sign", "count": 1}]}],
        ],
        "facts": {"exists": True, "open": True, "count": 1, "in_stock": None, "price": None, "matches_photos": True},
        "text": "Done, I'm at the spot and looked at what you asked.",
    },
}


def pick_scenario(task):
    t = task.lower()
    if re.search(r"\b(shelf|shelves|in stock|stock|aisle|price|sku|planogram|facings?)\b", t):
        return "shelf"
    for key in ("street", "listing", "shelf"):
        if re.search(SCENARIOS[key]["match"], t):
            return key
    return "generic"


NEGATION = re.compile(r"\b(no|not|never|don'?t|do not|without|avoid|avoiding|nor)\b[^.;:!?]{0,25}$")


def check_task_rules(task):
    t = " " + task.lower().replace("\u2019", "'") + " "
    for rule, rx in TASK_RULES:
        for m in re.finditer(rx, t):
            if not NEGATION.search(t[max(0, m.start() - 40):m.start()]):  # "do not photograph any people" is compliant
                return rule
    return None


def draw_frame(scenario, scene_kind, label, t_s):
    c = Canvas(320, 180)
    if scene_kind in ("aisle", "shelf"):
        c.rect(0, 0, 320, 180, (34, 40, 48))
        for y in (30, 70, 110, 150):
            c.rect(20, y, 280, 8, (70, 78, 92))
        colors = [(220, 60, 60), (60, 120, 220), (240, 200, 60), (90, 190, 120), (230, 130, 50)]
        for row, y in enumerate((8, 48, 88, 128)):
            for i in range(9):
                c.rect(28 + i * 30, y, 20, 22, colors[(i + row) % len(colors)])
        if scene_kind == "shelf":
            c.frame(116, 44, 96, 30, (74, 222, 128))
            c.text(118, 34, "TARGET X3", (74, 222, 128), scale=2, bg=(7, 9, 12))
            c.text(232, 82, "$9.49", (20, 20, 20), scale=2, bg=(250, 250, 240))
        else:
            c.text(90, 4, "AISLE 7 PAIN RELIEF", (255, 255, 255), scale=2, bg=(37, 99, 235))
    elif scene_kind == "tag":
        c.rect(0, 0, 320, 180, (250, 250, 240))
        c.text(40, 40, "$9.49", (20, 20, 20), scale=8)
        for i in range(40):
            c.rect(60 + i * 5, 120, 2 if i % 3 else 3, 30, (20, 20, 20))
    elif scene_kind == "facade":
        c.rect(0, 0, 320, 120, (60, 70, 90))
        c.rect(0, 120, 320, 60, (90, 90, 95))
        c.rect(60, 20, 200, 100, (150, 80, 60))
        for x in (75, 135, 195):
            c.rect(x, 35, 40, 30, (180, 210, 240))
        c.rect(140, 75, 40, 45, (60, 40, 30))
        if scenario == "street":
            c.text(120, 24, "OPEN", (255, 80, 160), scale=3, bg=(20, 20, 20))
            for i in range(4):
                c.rect(200 + i * 14, 95, 10, 25, (120, 120, 130))
        else:
            c.text(146, 66, "1420", (255, 255, 255), scale=2, bg=(30, 30, 30))
            c.text(196, 44, "FOR RENT", (200, 20, 20), scale=1, bg=(255, 255, 255))
    elif scene_kind == "detail":
        c.rect(0, 0, 320, 180, (70, 74, 80))
        c.rect(110, 30, 100, 120, (40, 40, 44))
        for r in range(4):
            c.rect(125, 45 + r * 22, 70, 14, (150, 150, 155))
    else:  # street
        c.rect(0, 0, 320, 90, (90, 120, 160))
        c.rect(0, 90, 320, 90, (70, 70, 75))
        for x in (10, 90, 170, 250):
            c.rect(x, 30, 60, 60, (130, 100, 80))
        c.rect(0, 130, 320, 4, (230, 230, 230))
        if scenario == "shelf":
            c.text(18, 18, "PHARMACY", (255, 255, 255), scale=2, bg=(200, 30, 30))
        elif scenario == "street":
            c.text(176, 16, "CAFE", (255, 255, 255), scale=2, bg=(120, 60, 30))
            c.text(180, 60, "OPEN", (255, 80, 160), scale=2, bg=(20, 20, 20))
            for i in range(4):
                c.rect(250 + i * 12, 100, 8, 24, (120, 120, 130))
    c.text(4, 168, "SANDBOX - SIMULATED", (255, 196, 0), scale=1, bg=(0, 0, 0))
    mm, ss = divmod(int(t_s), 60)
    c.text(250, 168, "T+%02d:%02d" % (mm, ss), (255, 255, 255), scale=1, bg=(0, 0, 0))
    c.text(4, 4, "LIVE", (239, 68, 68), scale=1, bg=(0, 0, 0))
    return base64.b64encode(c.png()).decode()


class Sandbox:
    def __init__(self, balance=20.0, seed=None):
        self.balance = float(balance)
        self.caps = {"per_task_usd": 30.0, "per_month_usd": 200.0}
        self.month_spent = 0.0
        self.sessions = {}
        self.seed = seed
        self.n = 0

    # ---------- helpers ----------
    def _rng(self, *parts):
        h = hashlib.sha256(("|".join(str(p) for p in parts) + str(self.seed)).encode()).hexdigest()
        return random.Random(int(h[:16], 16))

    def _get(self, sid):
        s = self.sessions.get(sid)
        if not s:
            raise ToolError("unknown_session", "No sandbox session with id %r. Call human_request first." % sid)
        return s

    def _reserved(self):
        return sum(s["reserve"] for s in self.sessions.values() if s["state"] != "ended")

    @staticmethod
    def _live_s(s):
        if s["live_at"] is None:
            return 0
        end = s["ended_at"] if s["ended_at"] is not None else s["t"]
        return max(0, end - s["live_at"])

    def _cost(self, s):
        return round(self._live_s(s) / 60.0 * PRICE_PER_MIN, 2)

    def _advance(self, s, dt):
        """Advance the simulated clock and apply state transitions."""
        if s["state"] == "ended":
            return []
        out = []
        s["t"] += dt
        if s["state"] == "en_route" and s["t"] >= s["eta_s"]:
            s["state"] = "live"
            s["live_at"] = s["eta_s"]
            out.append({"type": "session.live", "t_s": s["eta_s"], "text": "%s arrived and started streaming. Meter is running ($1/min)." % s["human"]["name"]})
        if s["state"] == "live":
            cap_s = s["max_minutes"] * 60
            if self._live_s(s) >= cap_s:
                s["t"] = s["live_at"] + cap_s
                out.append(self._finish(s, "max_minutes_reached", by="server"))
            elif s.get("human_quits_at") and self._live_s(s) >= s["human_quits_at"]:
                out.append(self._finish(s, "human_stopped", by="human"))
            elif not s["low_warned"] and self._cost(s) + 2 > s["reserve"]:
                s["low_warned"] = True
                out.append({"type": "billing.low_balance", "t_s": s["t"], "text": "Less than 2 minutes left in this session's reserved budget."})
        return out

    def _finish(self, s, reason, by="agent", rating=None, tip=0.0):
        if s["state"] == "ended":
            return {"type": "session.ended", "reason": s["end_reason"]}
        if s["state"] == "live" or s["live_at"] is not None:
            s["ended_at"] = s["t"]
        s["state"] = "ended"
        s["end_reason"] = reason
        billed = int(math.ceil(self._live_s(s) / 60.0)) if s["live_at"] is not None else 0
        total = round(billed * PRICE_PER_MIN + (tip or 0), 2)
        s["billed_minutes"], s["total_usd"] = billed, total
        s["rating"], s["tip_usd"] = rating, tip
        self.balance = round(self.balance - total, 2)
        self.month_spent = round(self.month_spent + total, 2)
        return {"type": "session.ended", "t_s": s["t"], "reason": reason, "ended_by": by,
                "billed_minutes": billed, "total_usd": total}

    def _status(self, s):
        d = {"session_id": s["id"], "state": s["state"], "sim_clock_s": s["t"],
             "live_minutes": round(self._live_s(s) / 60.0, 2), "cost_so_far_usd": self._cost(s),
             "max_minutes": s["max_minutes"], "human": s["human"]}
        if s["state"] == "en_route":
            d["eta_minutes"] = round(max(0, s["eta_s"] - s["t"]) / 60.0, 1)
        if s["state"] == "ended":
            d.update(end_reason=s["end_reason"], billed_minutes=s["billed_minutes"], total_usd=s["total_usd"])
        return d

    # ---------- tools ----------
    def find(self, near, radius_mi=5, needs=None):
        r = self._rng("find", near, radius_mi, needs)
        count = r.randint(2, 9)
        return {"near": near, "radius_mi": radius_mi, "needs": needs or [],
                "available_count": count, "nearest_eta_minutes": r.randint(6, 18),
                "price_per_minute_usd": PRICE_PER_MIN,
                "note": "Simulated availability. Real coverage is unknown until launch; US cities first."}

    def request(self, task, near, max_minutes, budget_usd=None, checklist=None, requirements=None):
        if not task or not near:
            raise ToolError("invalid_request", "task and near are required.")
        try:
            max_minutes = int(max_minutes)
        except (TypeError, ValueError):
            raise ToolError("invalid_request", "max_minutes must be an integer.")
        if not 1 <= max_minutes <= 120:
            raise ToolError("invalid_request", "max_minutes must be between 1 and 120.")
        rule = check_task_rules(task)
        if rule:
            raise ToolError("task_rejected", "Task refused by task rule '%s'. HeyHuman tasks must be legal, in public "
                            "places (or with the owner's permission), must not film people without consent and must "
                            "not surveil private persons. Rephrase the task." % rule, rule=rule)
        reserve = float(budget_usd) if budget_usd else max_minutes * PRICE_PER_MIN
        reserve = min(reserve, max_minutes * PRICE_PER_MIN)
        if reserve > self.caps["per_task_usd"]:
            raise ToolError("cap_exceeded", "This task could cost $%.2f, over your per-task cap of $%.2f. Lower "
                            "max_minutes or raise the cap with billing_caps." % (reserve, self.caps["per_task_usd"]))
        if self.month_spent + reserve > self.caps["per_month_usd"]:
            raise ToolError("cap_exceeded", "Monthly cap of $%.2f would be exceeded." % self.caps["per_month_usd"])
        available = round(self.balance - self._reserved(), 2)
        if available < reserve or "#sandbox:low_balance" in task:
            missing = round(max(reserve - available, 5.0), 2)
            raise ToolError("insufficient_funds", "Balance $%.2f does not cover this task's reserve of $%.2f." % (available, reserve),
                            missing_usd=missing, topup_hint="Call billing_topup(amount_usd=%s)." % missing)
        if "#sandbox:no_match" in task:
            raise ToolError("no_human_available", "No human accepted the task within the matching window. Try a larger "
                            "radius or later. (Triggered by #sandbox:no_match.)")
        self.n += 1
        sid = "sbx_%s" % hashlib.sha1(("%s|%s|%s" % (task, near, self.n)).encode()).hexdigest()[:10]
        r = self._rng("req", task, near, self.n)
        key = pick_scenario(task)
        human = {"name": r.choice(FIRST_NAMES), "persona": "fictional sandbox human",
                 "distance_mi": round(r.uniform(0.3, 2.5), 1), "rating": round(r.uniform(4.6, 5.0), 1),
                 "id_verified": "simulated"}
        s = {"id": sid, "task": task, "near": near, "max_minutes": max_minutes, "reserve": reserve,
             "checklist": checklist or [], "requirements": requirements or [], "scenario": key,
             "human": human, "t": 0, "eta_s": r.randint(6, 14) * 60, "state": "en_route",
             "live_at": None, "ended_at": None, "end_reason": None, "scene": 0, "step": 0,
             "low_warned": False, "pending": [], "said": [], "answers": 0, "media": 0,
             "declined": "#sandbox:decline" in task,
             "human_quits_at": 150 if "#sandbox:human_ends" in task else None}
        self.sessions[sid] = s
        return {"session_id": sid, "state": "en_route", "human": human, "eta_minutes": s["eta_s"] // 60,
                "price_per_minute_usd": PRICE_PER_MIN, "reserved_usd": reserve, "scenario": key,
                "next": "Loop: human_next_event -> look/think -> human_say / human_ask / human_frame -> ... -> human_end."}

    def status(self, sid):
        return self._status(self._get(sid))

    def _scenario_step(self, s):
        """Emit the next scripted batch of on-site events and move the camera to the matching scene."""
        sc = SCENARIOS[s["scenario"]]
        if s["step"] >= len(sc["events"]):
            return []
        batch = [dict(e, t_s=s["t"]) for e in sc["events"][s["step"]]]
        s["scene"] = min(s["step"], len(sc["scenes"]) - 1)
        s["step"] += 1
        batch[0]["frame_available"] = True
        return batch

    def next_event(self, sid, timeout_s=30):
        s = self._get(sid)
        if s["declined"] and s["state"] != "ended":
            s["state"], s["end_reason"], s["billed_minutes"], s["total_usd"] = "ended", "declined_by_human", 0, 0.0
            return {"session_id": sid, "events": [{"type": "session.declined", "t_s": s["t"], "text": "%s read the task and declined it. Nothing is billed. Rephrase or request again." % s["human"]["name"]}], "status": self._status(s)}
        if s["state"] == "ended":
            return {"session_id": sid, "events": [{"type": "session.ended", "reason": s["end_reason"]}], "status": self._status(s)}
        sc = SCENARIOS[s["scenario"]]
        r = self._rng("ev", sid, s["t"])
        if s["state"] == "en_route":
            left = s["eta_s"] - s["t"]
            if left > 240:
                evs = self._advance(s, left - 120 + r.randint(0, 30))
                evs.insert(0, {"type": "location", "t_s": s["t"], "text": "%s is on the way, about %d min out." % (s["human"]["name"], max(1, (s["eta_s"] - s["t"]) // 60)), "note": "simulated"})
            else:
                evs = self._advance(s, left)
                evs.insert(0, {"type": "arrived", "t_s": s["eta_s"], "text": "%s arrived at %s." % (s["human"]["name"], sc["place"])})
                if s["state"] == "live":
                    evs += self._scenario_step(s)
            return {"session_id": sid, "events": evs, "status": self._status(s)}
        pending, s["pending"] = s["pending"], []
        evs = self._advance(s, r.randint(40, 100))
        if s["state"] == "live":
            batch = self._scenario_step(s)
            if not batch and not pending:
                batch = [{"type": "timer", "t_s": s["t"], "text": "Human is waiting for your next instruction. Meter is running; call human_end when you have what you need."}]
            evs = pending + batch + evs
        else:
            evs = pending + evs
        return {"session_id": sid, "events": evs, "status": self._status(s)}

    def _need_live(self, s, what):
        if s["state"] == "ended":
            raise ToolError("session_ended", "Session already ended (%s)." % s["end_reason"])
        if s["state"] != "live":
            raise ToolError("not_live_yet", "%s needs a live session; state is %s. Call human_next_event until session.live." % (what, s["state"]))

    def frame(self, sid):
        s = self._get(sid)
        self._need_live(s, "human_frame")
        self._advance(s, 2)
        sc = SCENARIOS[s["scenario"]]
        kind, desc = sc["scenes"][s["scene"]]
        return {"session_id": sid, "t_s": s["t"], "scene": kind, "description": desc, "gps_accuracy_m": 8,
                "image": "attached as image/png (schematic simulated frame)"}, draw_frame(s["scenario"], kind, desc, s["t"])

    def say(self, sid, text):
        s = self._get(sid)
        self._need_live(s, "human_say")
        evs = self._advance(s, self._rng("say", sid, s["t"]).randint(5, 12))
        s["said"].append(text)
        if s["state"] == "live":
            s["pending"].append({"type": "speech", "t_s": s["t"] + 4, "text": "Okay, on it."})
        return {"session_id": sid, "delivered": True, "shown_on_screen": True, "read_aloud": True,
                "events": evs, "hint": "Call human_next_event to see what the human does next."}

    def ask(self, sid, question, answer_schema=None):
        s = self._get(sid)
        self._need_live(s, "human_ask")
        evs = self._advance(s, self._rng("ask", sid, s["answers"]).randint(30, 90))
        s["answers"] += 1
        facts = SCENARIOS[s["scenario"]]["facts"]
        ans = _answer(question, answer_schema or {"type": "string"}, facts, SCENARIOS[s["scenario"]]["text"])
        return {"session_id": sid, "question": question, "answer": ans, "answered_after_s": s["t"], "events": evs}

    def capture(self, sid, kind="photo", note=None):
        s = self._get(sid)
        self._need_live(s, "human_capture")
        self._advance(s, 20)
        s["media"] += 1
        sc = SCENARIOS[s["scenario"]]
        idx = s["scene"]
        if re.search(r"\b(price|tag|label|barcode|close)", (note or "").lower()):
            idx = len(sc["scenes"]) - 1
        scene_kind, desc = sc["scenes"][idx]
        return ({"session_id": sid, "kind": kind, "note": note, "media_url": "sandbox://%s/media/%d.png" % (sid, s["media"]),
                 "description": desc, "faces_blurred": True, "image": "attached as image/png"},
                draw_frame(s["scenario"], scene_kind, desc, s["t"]))

    def end(self, sid, reason="done", rating=None, tip_usd=0.0):
        s = self._get(sid)
        if s["state"] == "ended":
            return dict(self._status(s), already_ended=True)
        self._finish(s, reason or "done", by="agent", rating=rating, tip=float(tip_usd or 0))
        return dict(self._status(s), rating=rating, tip_usd=s["tip_usd"], balance_usd=self.balance)

    def report(self, sid, issue):
        s = self._get(sid)
        return {"session_id": s["id"], "ticket_id": "sbx_tkt_%s" % hashlib.sha1((sid + issue).encode()).hexdigest()[:8],
                "received": True, "note": "Sandbox ticket; nobody reads it. In live mode reports go to a human reviewer."}

    def billing_balance(self):
        reserved = round(self._reserved(), 2)
        return {"balance_usd": self.balance, "reserved_usd": reserved, "available_usd": round(self.balance - reserved, 2),
                "minutes_covered": int((self.balance - reserved) // PRICE_PER_MIN), "price_per_minute_usd": PRICE_PER_MIN,
                "spent_this_month_usd": self.month_spent, "caps": self.caps,
                "note": "Sandbox play money. At city launch each team gets $5 of real free credit (about 5 live minutes)."}

    def billing_topup(self, amount_usd):
        amount = float(amount_usd)
        if amount < 5:
            raise ToolError("invalid_amount", "Minimum top-up is $5.")
        self.balance = round(self.balance + amount, 2)
        return {"checkout_url": None, "credited_usd": amount, "balance_usd": self.balance,
                "note": "Sandbox: credited instantly with play money. In live mode this returns a one-time Stripe "
                        "Checkout link for your human owner to pay; never pay on the owner's behalf."}

    def billing_caps(self, per_task=None, per_month=None):
        if per_task is not None:
            self.caps["per_task_usd"] = float(per_task)
        if per_month is not None:
            self.caps["per_month_usd"] = float(per_month)
        return {"caps": self.caps}


def _answer(question, schema, facts, text):
    q = question.lower()
    t = schema.get("type") if isinstance(schema, dict) else None
    if t == "object" and isinstance(schema.get("properties"), dict):
        return {k: _answer(k.replace("_", " "), v if isinstance(v, dict) else {}, facts, text)
                for k, v in schema["properties"].items()}
    if isinstance(schema, dict) and schema.get("enum"):
        opts = schema["enum"]
        for o in opts:
            if str(o).lower() in ("yes", "true", "open", "in stock", "matches"):
                return o
        return opts[0]
    if t == "boolean":
        for k in ("in_stock", "open", "matches_photos", "exists"):
            if k.replace("_", " ").split()[-1] in q and facts.get(k) is not None:
                return facts[k]
        return True
    if t in ("number", "integer"):
        if "price" in q and facts.get("price"):
            return float(facts["price"].strip("$"))
        return facts.get("count") or 1
    # free text: a short field answer only for single-topic questions, otherwise the human's full sentence
    if facts.get("price") and re.fullmatch(r"\W*(what( is|'s)? the )?price\W*", q):
        return facts["price"]
    if re.fullmatch(r"\W*(how many|count|number of)\b[^,;]*", q) and " and " not in q and "open" not in q:
        return str(facts.get("count"))
    return text
