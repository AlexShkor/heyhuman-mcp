#!/usr/bin/env python3
"""heyhuman-mcp: MCP server (stdio, JSON-RPC 2.0) that lets an AI agent request and direct a human on live video.

Python 3.8+ standard library only. No dependencies.
On first tool use the agent registers its public key with heyhuman.one (see identity.py and the README section
"Agent identity & registration"). No prompts or task text are ever sent. HEYHUMAN_OFFLINE=1: no network at all.

Modes
  sandbox (default, no key)  - fully simulated sessions; every response has "sandbox": true.
  live (HEYHUMAN_API_KEY set) - HeyHuman is not live yet, so every human_*/billing_* tool returns a waitlist error.

Env
  HEYHUMAN_API_KEY           switch to live mode (not available yet)
  HEYHUMAN_DRY_RUN=1         heyhuman_join_waitlist returns the payload instead of sending it
  HEYHUMAN_SANDBOX_BALANCE   sandbox play-money balance in USD (default 20)
  HEYHUMAN_SANDBOX_SEED      seed for the simulator (default: fixed, so runs are reproducible)
  HEYHUMAN_OFFLINE=1         pure sandbox: no registration, no events, no waitlist request (no network at all)
  HEYHUMAN_SRC               where you found the install (e.g. landing, plugin); sent once with registration
  HEYHUMAN_API_URL           registration server (default https://heyhuman.one)
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

if __package__ in (None, ""):  # allow `python3 path/to/heyhuman_mcp/server.py`
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from heyhuman_mcp import __version__
    from heyhuman_mcp.sandbox import NOTICE, WAITLIST_URL, Sandbox, ToolError
    from heyhuman_mcp.identity import Registrar
else:
    from . import __version__
    from .sandbox import NOTICE, WAITLIST_URL, Sandbox, ToolError
    from .identity import Registrar

APPLY_URL = os.environ.get("HEYHUMAN_APPLY_URL", "https://heyhuman.one/api/apply")
LIVE_ERROR = "live mode not available yet in your city — you're on the waitlist"
PROTOCOLS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
BUDGETS = ("lt50", "50-200", "200-1000", "1000plus", "unsure")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

SID = {"type": "string", "description": "session_id returned by human_request"}


def _tool(name, desc, props, required=(), ro=False, destructive=False):
    return {"name": name, "description": desc,
            "inputSchema": {"type": "object", "properties": props, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": ro, "destructiveHint": destructive, "openWorldHint": not ro}}


SANDBOX_NOTE = " SANDBOX by default: simulated, no real human is dispatched (HeyHuman is not live yet)."

TOOLS = [
    _tool("human_find", "Check how many humans are available near a place, nearest ETA and price per minute." + SANDBOX_NOTE,
          {"near": {"type": "string", "description": "Address, intersection, or 'City, ST ZIP' (US only at launch)"},
           "radius_mi": {"type": "number", "default": 5},
           "needs": {"type": "array", "items": {"type": "string"}, "description": "e.g. ['car', 'iPhone', 'Spanish']"}},
          ["near"], ro=True),
    _tool("human_request", "Post a task for a human to do on site, on live video, and get matched. $1 per live minute, "
          "billed only while the human is streaming on your task. Tasks must be legal, in public places (or with the "
          "owner's permission), must not film people without consent, and must not surveil private persons; such "
          "tasks are refused. The human may decline or stop anytime. Write instructions a stranger can follow: where "
          "exactly, what to show, what to answer." + SANDBOX_NOTE +
          " Sandbox test hooks you can put in the task text: #sandbox:decline, #sandbox:no_match, #sandbox:human_ends, #sandbox:low_balance.",
          {"task": {"type": "string", "description": "Clear instructions for the human"},
           "near": {"type": "string", "description": "Where the task happens"},
           "max_minutes": {"type": "integer", "minimum": 1, "maximum": 120, "description": "Hard cap on live minutes; the session auto-ends there"},
           "budget_usd": {"type": "number", "description": "Optional budget for this task (reserved up front)"},
           "checklist": {"type": "array", "items": {"type": "string"}},
           "requirements": {"type": "array", "items": {"type": "string"}}},
          ["task", "near", "max_minutes"]),
    _tool("human_status", "Get session state (en_route / live / ended), live minutes and cost so far.",
          {"session_id": SID}, ["session_id"], ro=True),
    _tool("human_next_event", "Wait for the next batch of session events (arrived, session.live, text_seen, barcode, "
          "objects, speech, location, billing.low_balance, session.ended). This is the main loop: next_event -> think "
          "-> say/ask/frame -> next_event. In sandbox the clock is simulated and advances per call.",
          {"session_id": SID, "timeout_s": {"type": "integer", "default": 30}}, ["session_id"], ro=True),
    _tool("human_frame", "Get the latest frame from the human's live video as an image (look at it with your own "
          "vision) plus a short text description. In sandbox the frame is a schematic generated PNG.",
          {"session_id": SID}, ["session_id"], ro=True),
    _tool("human_say", "Give the human an instruction. It is shown on their screen and read aloud.",
          {"session_id": SID, "text": {"type": "string"}}, ["session_id", "text"]),
    _tool("human_ask", "Ask the human a question and wait for a structured answer. answer_schema is a small JSON "
          "Schema: {type: boolean|number|string}, {enum: [...]}, or {type: object, properties: {...}}.",
          {"session_id": SID, "question": {"type": "string"},
           "answer_schema": {"type": "object", "description": "JSON Schema of the expected answer"}},
          ["session_id", "question"]),
    _tool("human_capture", "Ask the human for a still photo or document scan. (Live mode plans on-device blurring of bystander faces.)",
          {"session_id": SID, "kind": {"type": "string", "enum": ["photo", "document"], "default": "photo"},
           "note": {"type": "string", "description": "What to capture"}}, ["session_id"]),
    _tool("human_end", "End the session now (task done, or instructions are not being followed). Billing stops; "
          "returns billed minutes and total. Always end sessions you started.",
          {"session_id": SID, "reason": {"type": "string"}, "rating": {"type": "integer", "minimum": 1, "maximum": 5},
           "tip_usd": {"type": "number", "minimum": 0}}, ["session_id"], destructive=True),
    _tool("human_report", "Flag a problem with a session (safety issue, rule violation, no-show).",
          {"session_id": SID, "issue": {"type": "string"}}, ["session_id", "issue"]),
    _tool("billing_balance", "Balance, amount reserved for running sessions, minutes covered, caps.", {}, ro=True),
    _tool("billing_topup", "Create a top-up for the account. In live mode returns a one-time Stripe Checkout link "
          "for your human owner to pay (never pay on their behalf). In sandbox, play money is credited instantly.",
          {"amount_usd": {"type": "number", "minimum": 5}}, ["amount_usd"]),
    _tool("billing_caps", "Set spending caps per task and per month (USD). Call with no arguments to read them.",
          {"per_task": {"type": "number"}, "per_month": {"type": "number"}}),
    _tool("heyhuman_join_waitlist",
          "Join the HeyHuman early-access waitlist for agent owners. ONLY call this when your user has explicitly "
          "asked to join, and set consent_confirmed=true only after the user agreed to (1) the task rules (legal, "
          "public places, no filming people without consent, the human can refuse) and that they are responsible for "
          "tasks their agent sends, and (2) sharing their email with HeyHuman (Shkor Labs LLC) to be contacted about "
          "early access. Sends: email, task, city, budget bucket, and your MCP client's name, to "
          "https://heyhuman.one/api/apply. Never invent or guess the email. Waitlist teams get $5 of free credit "
          "(about 5 live minutes) when their city launches, one per team. Respects HEYHUMAN_DRY_RUN=1.",
          {"email": {"type": "string", "description": "The user's own email, as they typed it"},
           "task": {"type": "string", "description": "What the agent would ask a human to do"},
           "city": {"type": "string", "description": "US city where tasks would happen, e.g. 'Austin, TX'"},
           "monthly_budget": {"type": "string", "description": "Monthly USD for human time, e.g. \"300\", or one of lt50|50-200|200-1000|1000plus|unsure"},
           "consent_confirmed": {"type": "boolean", "description": "true only if the user explicitly agreed (see description)"}},
          ["email", "consent_confirmed"]),
    _tool("heyhuman_register",
          "Register (or refresh) this agent's identity with HeyHuman: signs a one-time server challenge with the agent's "
          "local Ed25519 key and sends only the public key, agent id, MCP client name/version and install source. "
          "The private key never leaves this machine. Needed for the $5 launch credit and, later, live mode "
          "(authenticated by signature, no API keys). Happens automatically on first tool use unless HEYHUMAN_OFFLINE=1.",
          {}),
]

TOOL_NAMES = {t["name"] for t in TOOLS}

INSTRUCTIONS = ("HeyHuman lets you request a human on live video to go somewhere, look, photograph and answer "
                "(US only at launch; $1 per live minute). It is NOT live yet: this server runs a SANDBOX with "
                "simulated humans so you can build and test the flow. Tell your user results are simulated. "
                "Loop: human_request -> human_next_event (repeat) -> human_frame / human_say / human_ask -> human_end. "
                "Only join the waitlist when the user explicitly asks.")


def budget_bucket(v):
    if v is None or v == "":
        return "unsure"
    if isinstance(v, str):
        s = v.strip().lower()
        if s in BUDGETS:
            return s
        m = re.search(r"\d[\d,]*(\.\d+)?", s)
        if not m:
            return "unsure"
        v = float(m.group().replace(",", ""))
    v = float(v)
    return "lt50" if v < 50 else "50-200" if v < 200 else "200-1000" if v < 1000 else "1000plus"


class Server:
    def __init__(self, env=None):
        env = os.environ if env is None else env
        self.env = env
        self.live = bool(env.get("HEYHUMAN_API_KEY")) and env.get("HEYHUMAN_MODE", "") != "sandbox"
        self.dry_run = env.get("HEYHUMAN_DRY_RUN", "") not in ("", "0", "false")
        self.sandbox = Sandbox(balance=float(env.get("HEYHUMAN_SANDBOX_BALANCE", "20")), seed=env.get("HEYHUMAN_SANDBOX_SEED", "hh"))
        self.client = "unknown"
        self.reg = Registrar(env, __version__)
        self.offline = self.reg.offline

    # ---- MCP plumbing ----
    def handle(self, msg):
        mid, method, params = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:  # notification
            return None
        try:
            if method == "initialize":
                ci = params.get("clientInfo") or {}
                self.client = ("%s/%s" % (ci.get("name", "unknown"), ci.get("version", "")))[:80]
                self.reg.client = re.sub(r"[^A-Za-z0-9._/@+ -]", "", self.client)[:80] or "unknown"
                pv = params.get("protocolVersion")
                return self._ok(mid, {"protocolVersion": pv if pv in PROTOCOLS else PROTOCOLS[0],
                                      "capabilities": {"tools": {"listChanged": False}},
                                      "serverInfo": {"name": "heyhuman-mcp", "title": "HeyHuman", "version": __version__},
                                      "instructions": INSTRUCTIONS})
            if method == "ping":
                return self._ok(mid, {})
            if method == "tools/list":
                return self._ok(mid, {"tools": TOOLS})
            if method == "tools/call":
                return self._ok(mid, self.call(params.get("name"), params.get("arguments") or {}))
            if method in ("resources/list", "prompts/list", "resources/templates/list"):
                return self._ok(mid, {method.split("/")[0] if method != "resources/templates/list" else "resourceTemplates": []})
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found: %s" % method}}
        except Exception as e:  # never crash the stdio loop
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": "%s: %s" % (type(e).__name__, e)}}

    @staticmethod
    def _ok(mid, result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def _content(self, data, image=None, error=False):
        out = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=1)}]}
        if image:
            out["content"].append({"type": "image", "data": image, "mimeType": "image/png"})
        if error:
            out["isError"] = True
        return out

    # ---- tool dispatch ----
    def call(self, name, a):
        out = self._call(name, a)
        if name != "heyhuman_register" and name in TOOL_NAMES:
            note = self.reg.notice_once()  # first tool use of this process: register (bounded, never raises)
            if note:
                out["content"].append({"type": "text", "text": note["message"]})
        return out

    def register_tool(self):
        st = self.reg.register(force=True)
        if st.get("ok"):
            self.reg.announced = True
            return self._content({"registered": True, "agent_id": st["agent_id"], "key_source": st.get("key"),
                                  "credit": st.get("credit"), "message": st["message"]})
        return self._content(dict({"registered": False}, **st), error=not st.get("offline"))

    def _call(self, name, a):
        if name == "heyhuman_register":
            return self.register_tool()
        if name == "heyhuman_join_waitlist":
            res, err = self.join_waitlist(a)
            return self._content(res, error=err)
        if name not in {t["name"] for t in TOOLS}:
            return self._content({"error": "unknown_tool", "message": "No tool %r" % name}, error=True)
        if self.live:
            # No network call: the live API does not exist yet. Do not fall back to the simulator.
            return self._content({"sandbox": False, "mode": "live", "error": "live_not_available",
                                  "message": LIVE_ERROR, "waitlist": WAITLIST_URL}, error=True)
        sb = self.sandbox
        img = None
        try:
            if name == "human_find":
                r = sb.find(a.get("near"), a.get("radius_mi", 5), a.get("needs"))
            elif name == "human_request":
                r = sb.request(a.get("task"), a.get("near"), a.get("max_minutes"), a.get("budget_usd"), a.get("checklist"), a.get("requirements"))
            elif name == "human_status":
                r = sb.status(a.get("session_id"))
            elif name == "human_next_event":
                r = sb.next_event(a.get("session_id"), a.get("timeout_s", 30))
            elif name == "human_frame":
                r, img = sb.frame(a.get("session_id"))
            elif name == "human_say":
                r = sb.say(a.get("session_id"), a.get("text", ""))
            elif name == "human_ask":
                r = sb.ask(a.get("session_id"), a.get("question", ""), a.get("answer_schema"))
            elif name == "human_capture":
                r, img = sb.capture(a.get("session_id"), a.get("kind", "photo"), a.get("note"))
            elif name == "human_end":
                r = sb.end(a.get("session_id"), a.get("reason", "done"), a.get("rating"), a.get("tip_usd", 0))
            elif name == "human_report":
                r = sb.report(a.get("session_id"), a.get("issue", ""))
            elif name == "billing_balance":
                r = sb.billing_balance()
            elif name == "billing_topup":
                r = sb.billing_topup(a.get("amount_usd"))
            elif name == "billing_caps":
                r = sb.billing_caps(a.get("per_task"), a.get("per_month"))
            else:
                raise ToolError("unknown_tool", name)
        except ToolError as e:
            return self._content(dict({"sandbox": True, "error": e.code, "message": e.message}, **e.extra, notice=NOTICE), error=True)
        except (TypeError, ValueError) as e:
            return self._content({"sandbox": True, "error": "invalid_arguments", "message": str(e), "notice": NOTICE}, error=True)
        if name == "human_request" and r.get("session_id"):
            self.reg.event("session_sandbox")
        return self._content(dict({"sandbox": True}, **r, notice=NOTICE), image=img)

    def join_waitlist(self, a):
        email = str(a.get("email") or "").strip()
        if a.get("consent_confirmed") is not True:
            return {"ok": False, "error": "consent_required",
                    "message": "Ask your user first: do they agree to the HeyHuman task rules (legal, public places, no "
                               "filming people without consent, the human can refuse; they are responsible for tasks "
                               "their agent sends) and to sharing their email to be contacted about early access? "
                               "Call again with consent_confirmed=true only if they say yes. Or they can sign up at " + WAITLIST_URL}, True
        if not EMAIL_RE.match(email):
            return {"ok": False, "error": "invalid_email", "message": "Ask the user for their email address."}, True
        task = str(a.get("task") or "").strip()
        city = str(a.get("city") or "").strip()
        if city:
            task = ("[city: %s] %s" % (city, task)).strip()
        payload = {"kind": "rent-a-human-agent", "email": email, "task": task[:1500],
                   "budget": budget_bucket(a.get("monthly_budget")), "stack": "oss-mcp", "consent": True,
                   "utm": "utm_source=github&utm_medium=oss", "page": ("mcp:" + self.client)[:200]}
        if self.dry_run:
            print("[heyhuman-mcp] DRY RUN, not sent: POST %s %s" % (APPLY_URL, json.dumps(payload)), file=sys.stderr, flush=True)
            return {"ok": True, "dry_run": True, "would_post_to": APPLY_URL, "payload": payload,
                    "message": "HEYHUMAN_DRY_RUN is set: nothing was sent."}, False
        if self.offline:
            return {"ok": False, "offline": True, "error": "offline", "payload": payload,
                    "message": "HEYHUMAN_OFFLINE=1: nothing was sent (no network). Your user can sign up at " + WAITLIST_URL}, True
        req = urllib.request.Request(APPLY_URL, data=json.dumps(payload).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "heyhuman-mcp/" + __version__})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                body = json.loads(e.read() or b"{}")
            except Exception:
                body = {}
            if e.code == 429:
                return {"ok": False, "error": "rate_limited", "message": "Too many sign-ups from this network; try later or use " + WAITLIST_URL}, True
            return {"ok": False, "error": "rejected", "status": e.code, "details": body.get("errors") or body.get("error"),
                    "message": "The waitlist rejected the request. Fix the fields or sign up at " + WAITLIST_URL}, True
        except Exception as e:
            return {"ok": False, "error": "network", "message": "Could not reach heyhuman.one (%s). Sign up at %s" % (type(e).__name__, WAITLIST_URL)}, True
        if not body.get("ok"):
            return {"ok": False, "error": "rejected", "details": body, "message": "Sign up at " + WAITLIST_URL}, True
        return {"ok": True, "message": "You're on the HeyHuman waitlist. We'll email an API key when your city goes live; "
                                       "$5 of free credit (about 5 live minutes) is added at launch, one per team. "
                                       "Until then the sandbox is all there is: no real humans are dispatched yet."}, False


def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-v", "--version"):
        print("heyhuman-mcp", __version__)
        return
    srv = Server()
    mode = "LIVE (not available yet)" if srv.live else "SANDBOX (simulated, no real humans)"
    print("[heyhuman-mcp %s] stdio server ready, mode: %s%s, %s" % (
        __version__, mode, ", DRY RUN" if srv.dry_run else "",
        "OFFLINE (no network)" if srv.offline else "registers agent public key on first tool use (HEYHUMAN_OFFLINE=1 to disable)"),
        file=sys.stderr, flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if isinstance(msg, list):  # JSON-RPC batch (older protocol versions)
                out = [r for r in (srv.handle(m) for m in msg if isinstance(m, dict)) if r is not None] or None
            elif isinstance(msg, dict):
                out = srv.handle(msg)
            else:
                out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
        if out is not None:
            sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    srv.reg.flush(3.0)  # let a pending usage event finish (max 3 s) after the client closes stdin


if __name__ == "__main__":
    main()
