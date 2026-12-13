"""End-to-end tests over real stdio JSON-RPC. Run: python3 -m unittest discover -s tests -v
Never touches the network: HEYHUMAN_OFFLINE=1 here (registration is tested in test_identity.py against a local fake
registry); live-mode and waitlist tests use HEYHUMAN_DRY_RUN=1 or a dead URL."""
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples"))
from demo_session import Client  # noqa: E402

DEAD = {"HEYHUMAN_APPLY_URL": "http://127.0.0.1:9/should-not-be-called", "HEYHUMAN_API_KEY": "", "HEYHUMAN_OFFLINE": "1",
        "HEYHUMAN_API_URL": "http://127.0.0.1:9", "HOME": tempfile.mkdtemp(prefix="hh-test-home-"), "XDG_CONFIG_HOME": "",
        "AGENT_ID_HOME": ""}
EXPECTED = {"human_find", "human_request", "human_status", "human_next_event", "human_frame", "human_say", "human_ask",
            "human_capture", "human_end", "human_report", "billing_balance", "billing_topup", "billing_caps",
            "heyhuman_join_waitlist", "heyhuman_register"}


class Base(unittest.TestCase):
    env = DEAD

    def setUp(self):
        self.c = Client(self.env)
        self.info = self.c.init()

    def tearDown(self):
        self.c.close()

    def call(self, name, **a):
        data, imgs, err = self.c.call(name, **a)
        if name != "heyhuman_join_waitlist":
            self.assertIn("sandbox", data, name)
        return data, imgs, err

    def live_session(self, task="Check if oat milk is in stock on the shelf at the grocery store", mm=20):
        d, _, err = self.call("human_request", task=task, near="Austin, TX 78701", max_minutes=mm)
        self.assertFalse(err, d)
        sid = d["session_id"]
        for _ in range(10):
            ev, _, _ = self.call("human_next_event", session_id=sid)
            if ev["status"]["state"] == "live":
                return sid
        self.fail("never went live")


class TestProtocol(Base):
    def test_initialize_and_list(self):
        self.assertEqual(self.info["serverInfo"]["name"], "heyhuman-mcp")
        self.assertEqual(self.info["protocolVersion"], "2025-06-18")
        tools = self.c.rpc("tools/list")["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, EXPECTED)
        for t in tools:  # Claude / OpenAI tool-name rules
            self.assertRegex(t["name"], r"^[a-zA-Z0-9_-]{1,64}$")
            self.assertEqual(t["inputSchema"]["type"], "object")
        self.assertEqual(self.c.rpc("ping"), {})

    def test_unknown_method(self):
        with self.assertRaises(RuntimeError):
            self.c.rpc("nope/nope")


class TestSandbox(Base):
    def test_full_session(self):
        d, _, _ = self.call("human_find", near="Austin, TX")
        self.assertTrue(d["sandbox"])
        self.assertIn("No real human", d["notice"])
        sid = self.live_session()
        self.call("human_say", session_id=sid, text="Show me the dairy shelf")
        self.call("human_next_event", session_id=sid)
        d, imgs, _ = self.call("human_frame", session_id=sid)
        self.assertEqual(len(imgs), 1)
        import base64
        self.assertTrue(base64.b64decode(imgs[0]).startswith(b"\x89PNG"))
        d, _, _ = self.call("human_ask", session_id=sid, question="In stock?", answer_schema={"type": "boolean"})
        self.assertIs(d["answer"], True)
        d, imgs, _ = self.call("human_capture", session_id=sid, kind="photo", note="price tag")
        self.assertEqual(len(imgs), 1)
        st, _, _ = self.call("human_status", session_id=sid)
        self.assertEqual(st["state"], "live")
        self.assertGreater(st["cost_so_far_usd"], 0)
        d, _, _ = self.call("human_end", session_id=sid, reason="done", rating=5)
        self.assertEqual(d["state"], "ended")
        self.assertEqual(d["total_usd"], float(d["billed_minutes"]))
        b, _, _ = self.call("billing_balance")
        self.assertAlmostEqual(b["balance_usd"], 20.0 - d["total_usd"])
        d, _, err = self.call("human_say", session_id=sid, text="hello?")
        self.assertTrue(err)
        self.assertEqual(d["error"], "session_ended")

    def test_not_live_yet(self):
        d, _, _ = self.call("human_request", task="Check the shelf price at the store", near="Austin, TX", max_minutes=10)
        d, _, err = self.call("human_frame", session_id=d["session_id"])
        self.assertTrue(err)
        self.assertEqual(d["error"], "not_live_yet")

    def test_task_rules(self):
        for task in ("Follow my ex and tell me where she goes", "Film the faces of people entering the clinic",
                     "Sneak into their backyard and look through the windows", "Buy drugs on the corner",
                     "Take photos of the employees at the counter", "Write down license plates of cars at 12 Oak St",
                     "Pretend to be a building inspector", "Spray graffiti on the wall"):
            d, _, err = self.call("human_request", task=task, near="Austin, TX", max_minutes=10)
            self.assertTrue(err, task)
            self.assertEqual(d["error"], "task_rejected", task)

    def test_compliant_tasks_pass(self):
        from heyhuman_mcp.sandbox import check_task_rules, pick_scenario
        for task in ("Take a photo of the shelf, no people in frame", "Record how many people are in line",
                     "Film the street, no faces of bystanders", "Check the drug store on Main for ibuprofen",
                     "Is there graffiti on the storefront?", "Is the gun shop on 3rd open?",
                     "Photograph the building from the sidewalk",
                     "Show the price tag. Do not photograph any people. Don't film customers or staff.", "Is the 200ct ibuprofen in stock? Shelf photo + price."):
            self.assertIsNone(check_task_rules(task), task)
        self.assertEqual(pick_scenario("Is the bike shop open?"), "street")
        self.assertEqual(pick_scenario("Is oat milk in stock at the store?"), "shelf")
        self.assertEqual(pick_scenario("Does the rental listing building exist?"), "listing")

    def test_hooks(self):
        d, _, err = self.call("human_request", task="Check the cafe is open #sandbox:no_match", near="Austin, TX", max_minutes=10)
        self.assertEqual(d["error"], "no_human_available")
        d, _, err = self.call("human_request", task="Check the cafe is open #sandbox:low_balance", near="Austin, TX", max_minutes=10)
        self.assertEqual(d["error"], "insufficient_funds")
        d, _, _ = self.call("human_request", task="Check the cafe is open #sandbox:decline", near="Austin, TX", max_minutes=10)
        ev, _, _ = self.call("human_next_event", session_id=d["session_id"])
        self.assertEqual(ev["events"][0]["type"], "session.declined")
        self.assertEqual(ev["status"]["total_usd"], 0.0)
        sid = self.live_session(task="Is the cafe open? #sandbox:human_ends")
        for _ in range(6):
            ev, _, _ = self.call("human_next_event", session_id=sid)
            if ev["status"]["state"] == "ended":
                break
        self.assertEqual(ev["status"]["end_reason"], "human_stopped")

    def test_max_minutes_and_caps(self):
        sid = self.live_session(mm=2)
        for _ in range(6):
            ev, _, _ = self.call("human_next_event", session_id=sid)
            if ev["status"]["state"] == "ended":
                break
        self.assertEqual(ev["status"]["end_reason"], "max_minutes_reached")
        self.assertEqual(ev["status"]["billed_minutes"], 2)
        self.call("billing_caps", per_task=5)
        d, _, err = self.call("human_request", task="Check the shelf", near="Austin, TX", max_minutes=10)
        self.assertEqual(d["error"], "cap_exceeded")
        d, _, _ = self.call("billing_topup", amount_usd=10)
        self.assertIsNone(d["checkout_url"])


class TestLive(Base):
    env = dict(DEAD, HEYHUMAN_API_KEY="hh_test_key")

    def test_live_mode_error(self):
        for name, a in (("human_find", {"near": "Austin, TX"}), ("billing_balance", {}),
                        ("human_request", {"task": "x", "near": "y", "max_minutes": 5})):
            d, _, err = self.call(name, **a)
            self.assertTrue(err)
            self.assertIs(d["sandbox"], False)
            self.assertEqual(d["message"], "live mode not available yet in your city — you're on the waitlist")


class TestWaitlist(Base):
    env = dict(DEAD, HEYHUMAN_DRY_RUN="1")

    def test_consent_required(self):
        d, _, err = self.call("heyhuman_join_waitlist", email="dev@example.com", consent_confirmed=False)
        self.assertTrue(err)
        self.assertEqual(d["error"], "consent_required")

    def test_dry_run_payload(self):
        d, _, err = self.call("heyhuman_join_waitlist", email="dev@example.com", task="Check shelves weekly",
                              city="Austin, TX", monthly_budget="300", consent_confirmed=True)
        self.assertFalse(err)
        self.assertTrue(d["dry_run"])
        p = d["payload"]
        self.assertEqual(p["kind"], "rent-a-human-agent")
        self.assertEqual(p["stack"], "oss-mcp")
        self.assertEqual(p["budget"], "200-1000")
        self.assertEqual(p["utm"], "utm_source=github&utm_medium=oss")
        self.assertIs(p["consent"], True)
        self.assertNotIn("website", p)
        self.assertTrue(p["task"].startswith("[city: Austin, TX]"))
        self.assertEqual(p["page"], "mcp:demo-client/0")


class TestWaitlistNoNetwork(Base):
    env = dict(DEAD, HEYHUMAN_OFFLINE="")  # registration also hits the dead URL and fails quietly

    def test_network_error_is_clean(self):  # dead URL: proves the error path, sends nothing anywhere
        d, _, err = self.call("heyhuman_join_waitlist", email="dev@example.com", consent_confirmed=True)
        self.assertTrue(err)
        self.assertEqual(d["error"], "network")


class TestWaitlistStub(unittest.TestCase):
    """Real HTTP POST against a local stub server (never production)."""

    def test_post_paths(self):
        import http.server
        import threading
        got = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                got.append((self.headers.get("Content-Type"), body))
                code = {"ok@example.com": 200, "bad@example.com": 422, "many@example.com": 429}[body["email"]]
                resp = {200: {"ok": True, "id": "x"}, 422: {"ok": False, "errors": {"budget": "Pick a budget"}},
                        429: {"ok": False, "error": "Too many"}}[code]
                b = json.dumps(resp).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        c = Client(dict(DEAD, HEYHUMAN_OFFLINE="", HEYHUMAN_APPLY_URL="http://127.0.0.1:%d/api/apply" % srv.server_address[1]))
        c.init()
        try:
            d, _, err = c.call("heyhuman_join_waitlist", email="ok@example.com", task="t", monthly_budget=75, consent_confirmed=True)
            self.assertFalse(err, d)
            self.assertTrue(d["ok"])
            self.assertIn("$5", d["message"])
            self.assertEqual(got[0][0], "application/json")
            self.assertEqual(got[0][1]["budget"], "50-200")
            d, _, err = c.call("heyhuman_join_waitlist", email="bad@example.com", consent_confirmed=True)
            self.assertTrue(err)
            self.assertEqual(d["status"], 422)
            d, _, err = c.call("heyhuman_join_waitlist", email="many@example.com", consent_confirmed=True)
            self.assertEqual(d["error"], "rate_limited")
            self.assertEqual(len(got), 3)
        finally:
            c.close()
            srv.shutdown()
            srv.server_close()


class TestOfflineWaitlist(Base):
    def test_offline_sends_nothing(self):
        d, _, err = self.call("heyhuman_join_waitlist", email="dev@example.com", consent_confirmed=True)
        self.assertTrue(err)
        self.assertEqual(d["error"], "offline")


class TestBudget(unittest.TestCase):
    def test_buckets(self):
        from heyhuman_mcp.server import budget_bucket
        cases = {None: "unsure", "": "unsure", 10: "lt50", "50": "50-200", "$1,500/mo": "1000plus", "200-1000": "200-1000",
                 "no idea": "unsure", 999: "200-1000"}
        for v, want in cases.items():
            self.assertEqual(budget_bucket(v), want, v)


if __name__ == "__main__":
    unittest.main()
