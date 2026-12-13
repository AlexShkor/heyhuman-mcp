#!/usr/bin/env python3
"""Minimal stdlib MCP client: starts heyhuman-mcp over stdio and runs one full sandbox session.

    python3 examples/demo_session.py            # prints an ASCII transcript
    python3 examples/demo_session.py --save-frames out/   # also writes the PNG frames

This is the same flow your agent runs: request -> next_event loop -> frame/say/ask -> end.
"""
import base64
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Client:
    def __init__(self, env=None):
        e = dict(os.environ)
        e.update(env or {})
        self.p = subprocess.Popen([sys.executable, os.path.join(ROOT, "heyhuman_mcp", "server.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=e)
        self.n = 0

    def rpc(self, method, params=None, notify=False):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        if not notify:
            self.n += 1
            msg["id"] = self.n
        self.p.stdin.write(json.dumps(msg) + "\n")
        self.p.stdin.flush()
        if notify:
            return None
        resp = json.loads(self.p.stdout.readline())
        assert resp.get("id") == self.n, resp
        if "error" in resp:
            raise RuntimeError(resp["error"])
        return resp["result"]

    def init(self):
        r = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                    "clientInfo": {"name": "demo-client", "version": "0"}})
        self.rpc("notifications/initialized", notify=True)
        return r

    def call(self, name, **args):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        data = json.loads(r["content"][0]["text"])
        imgs = [c["data"] for c in r["content"] if c["type"] == "image"]
        return data, imgs, r.get("isError", False)

    def close(self):
        self.p.stdin.close()
        self.p.wait(timeout=5)
        self.p.stdout.close()
        self.p.stderr.close()


def show(name, args, data, err=False):
    a = ", ".join("%s=%s" % (k, json.dumps(v)) for k, v in args.items())
    print("\n> %s(%s)%s" % (name, a, "  [error]" if err else ""))
    for k in ("notice", "sandbox", "session_id", "human" if name != "human_request" else "-", "next", "image", "hint"):
        data.pop(k, None)
    st = data.pop("status", None)
    if st:  # compact status line
        data["status"] = "%s, %.2f live min, $%.2f" % (st["state"], st["live_minutes"], st["cost_so_far_usd"])
    s = json.dumps(data, ensure_ascii=False)
    print("  " + (s if len(s) < 400 else s[:400] + " ..."))


def main():
    save = sys.argv[sys.argv.index("--save-frames") + 1] if "--save-frames" in sys.argv else None
    c = Client()
    info = c.init()
    print("# connected to %s %s" % (info["serverInfo"]["name"], info["serverInfo"]["version"]))
    print("# every response carries \"sandbox\": true and a notice: no real human is dispatched (omitted below)")

    def step(name, **args):
        data, imgs, err = c.call(name, **args)
        show(name, args, dict(data), err)
        if imgs:
            print("  [image/png %d bytes attached]" % len(base64.b64decode(imgs[0])))
            if save:
                os.makedirs(save, exist_ok=True)
                fn = os.path.join(save, "%s_%d.png" % (name, step.k))
                step.k += 1
                open(fn, "wb").write(base64.b64decode(imgs[0]))
        return data
    step.k = 0

    step("human_find", near="Portland, OR 97204")
    r = step("human_request", task="Is 200ct ibuprofen in stock at the pharmacy on 5th & Pine? Shelf photo + price. No people in frame.",
             near="Portland, OR 97204", max_minutes=20)
    sid = r["session_id"]
    for _ in range(12):
        ev = step("human_next_event", session_id=sid)
        if ev["status"]["state"] == "live":
            break
    step("human_say", session_id=sid, text="Go to the pain relief aisle and show me the ibuprofen shelf.")
    step("human_next_event", session_id=sid)
    step("human_next_event", session_id=sid)
    step("human_frame", session_id=sid)
    step("human_ask", session_id=sid, question="Is 200ct ibuprofen in stock? How many boxes and what price?",
         answer_schema={"type": "object", "properties": {"in_stock": {"type": "boolean"}, "count": {"type": "integer"}, "price": {"type": "string"}}})
    step("human_capture", session_id=sid, kind="photo", note="Shelf tag with price")
    step("human_end", session_id=sid, reason="done", rating=5)
    step("billing_balance")
    c.close()


if __name__ == "__main__":
    main()
