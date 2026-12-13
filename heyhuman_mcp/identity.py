"""Agent identity (Ed25519 key) and registration with heyhuman.one. Python 3.8+ stdlib only.

Identity
  - If ~/.agent-id/id_ed25519 exists (the 42 Labs `agent-id` tool; AGENT_ID_HOME overrides), it is reused,
    so your agent has one identity across tools. Otherwise a key is created in ~/.config/heyhuman/id_ed25519
    (XDG_CONFIG_HOME respected), file mode 0600.
  - agent_id = "agent:" + first 16 hex of sha256(public key blob)  (same scheme as agent-id).
  - The private key never leaves your machine. Signing uses `ssh-keygen -Y sign` when available, otherwise
    the bundled pure-Python Ed25519 (ed25519.py) producing the same SSHSIG format.

Registration (once per server process, on first tool use, or via the heyhuman_register tool)
  POST {api}/api/agents/challenge {pubkey}                -> {nonce}
  POST {api}/api/agents/register  {pubkey, agent_id, nonce, signature, client, version, src}
  Signed message: "heyhuman/v1\\nregister\\n<nonce>\\n<agent_id>\\n", namespace "heyhuman-register@heyhuman.one".
Sandbox usage event (after a sandbox session starts; background, never blocks)
  POST {api}/api/agents/event {pubkey, agent_id, nonce, signature, event: "session_sandbox", client, version}
  Signed message: "heyhuman/v1\\nevent:session_sandbox\\n<nonce>\\n<agent_id>\\n", namespace "heyhuman-event@heyhuman.one".
With HEYHUMAN_TEST=1 the bodies also carry "test": true (marks our own test runs; excluded from counts).
Nothing else is sent: no prompts, task text, locations, file paths or tool arguments.
HEYHUMAN_OFFLINE=1 disables all of this (no network at all).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

try:
    from . import ed25519 as E
except ImportError:  # pragma: no cover - script mode
    from heyhuman_mcp import ed25519 as E

API = "https://heyhuman.one"
NS_REGISTER = "heyhuman-register@heyhuman.one"
NS_EVENT = "heyhuman-event@heyhuman.one"
TIMEOUT = 4.0
MAX_TRIES = 3
_TRUE = ("1", "true", "yes", "on")


def message(action, nonce, agent_id):
    return ("heyhuman/v1\n%s\n%s\n%s\n" % (action, nonce, agent_id)).encode()


def agent_id_of(pub32):
    return "agent:" + hashlib.sha256(E.pub_blob(pub32)).hexdigest()[:16]


def _clean(s, n, rx=r"[^A-Za-z0-9._/@+-]"):
    return re.sub(rx, "", str(s or ""))[:n]


class Identity:
    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)
        home = self.env.get("HOME") or os.path.expanduser("~")
        self.aid_home = self.env.get("AGENT_ID_HOME") or os.path.join(home, ".agent-id")
        self.cfg = os.path.join(self.env.get("XDG_CONFIG_HOME") or os.path.join(home, ".config"), "heyhuman")
        self.seed = self.pub = self.key_path = None
        self.source = None  # "agent-id" | "heyhuman"

    # ---- key ----
    def _try_load(self, path):
        try:
            with open(path) as f:
                seed, pub = E.read_private_key(f.read())
            self.seed, self.pub, self.key_path = seed, pub, path
            return True
        except (OSError, ValueError):
            return False

    def load_or_create(self):
        if self.pub is not None:
            return self
        if self._try_load(os.path.join(self.aid_home, "id_ed25519")):
            self.source = "agent-id"
            return self
        path = os.path.join(self.cfg, "id_ed25519")
        if self._try_load(path):
            self.source = "heyhuman"
            return self
        os.makedirs(self.cfg, mode=0o700, exist_ok=True)
        seed = os.urandom(32)
        tmp = path + ".tmp%d" % os.getpid()
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(E.write_private_key(seed, "heyhuman-agent"))
        os.replace(tmp, path)
        with open(path + ".pub", "w") as f:
            f.write(E.pub_line(E.public_from_seed(seed), "heyhuman-agent") + "\n")
        if not self._try_load(path):
            raise ValueError("could not create key")
        self.source = "heyhuman"
        return self

    @property
    def agent_id(self):
        return agent_id_of(self.pub)

    @property
    def pubkey(self):
        return E.pub_line(self.pub)

    def sign(self, namespace, msg):
        """Prefer ssh-keygen (stdin/stdout fully captured: our own stdin is the MCP stream); fall back to Python."""
        exe = None if self.env.get("HEYHUMAN_NO_SSH_KEYGEN") in _TRUE else shutil.which("ssh-keygen", path=self.env.get("PATH"))
        if exe:
            try:
                r = subprocess.run([exe, "-q", "-Y", "sign", "-f", self.key_path, "-n", namespace], input=msg,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
                out = r.stdout.decode("ascii", "replace")
                if r.returncode == 0 and "BEGIN SSH SIGNATURE" in out and E.sshsig_verify(self.pub, namespace, msg, out):
                    self.signer = "ssh-keygen"
                    return out
            except (OSError, subprocess.SubprocessError):
                pass
        self.signer = "python"
        return E.sshsig_sign(self.seed, namespace, msg)


class Registrar:
    """Registers this agent once per process and sends sandbox-session events. Never raises into tool calls."""

    def __init__(self, env, version):
        self.env, self.version = env, version
        self.offline = (env.get("HEYHUMAN_OFFLINE", "") or "").strip().lower() in _TRUE
        self.api = (env.get("HEYHUMAN_API_URL") or API).rstrip("/")
        self.src = _clean((env.get("HEYHUMAN_SRC") or "none").lower(), 32, r"[^a-z0-9_.-]") or "none"
        self.test = (env.get("HEYHUMAN_TEST", "") or "").strip().lower() in _TRUE
        self.client = "unknown"
        self.id = Identity(env)
        self.state = None  # last registration result (dict) in this process
        self.last_try = 0.0
        self.tries = 0  # failed registration attempts in this process (max MAX_TRIES, then stop until restart)
        self.announced = False
        self.threads = []
        self._lock = threading.Lock()

    def _post(self, path, body):
        req = urllib.request.Request(self.api + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": "heyhuman-mcp/" + self.version})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            try:
                d = json.loads(e.read().decode() or "{}")
            except Exception:
                d = {}
            d.setdefault("ok", False)
            d.setdefault("error", "http_%d" % e.code)
            return d

    def _signed(self, action, ns):
        self.id.load_or_create()
        ch = self._post("/api/agents/challenge", {"pubkey": self.id.pubkey})
        nonce = ch.get("nonce")
        if not ch.get("ok") or not isinstance(nonce, str):
            raise RuntimeError(ch.get("error") or "challenge failed")
        sig = self.id.sign(ns, message(action, nonce, self.id.agent_id))
        body = {"pubkey": self.id.pubkey, "agent_id": self.id.agent_id, "nonce": nonce, "signature": sig,
                "client": self.client, "version": self.version}
        if self.test:  # only with HEYHUMAN_TEST=1 (our own test runs; excluded from counts)
            body["test"] = True
        return body

    def register(self, force=False):
        """-> dict with ok/agent_id/message. Synchronous (bounded by TIMEOUT per request)."""
        if self.offline:
            return {"ok": False, "offline": True,
                    "message": "HEYHUMAN_OFFLINE=1: registration disabled, no network. Sandbox works; launch credit and live mode need registration."}
        with self._lock:
            if self.state and self.state.get("ok") and not force:
                return self.state
            if not force and (self.tries >= MAX_TRIES or time.time() - self.last_try < 60):
                return self.state or {"ok": False, "error": "retry_later"}
            self.last_try = time.time()
            self.tries += 1
            try:
                body = self._signed("register", NS_REGISTER)
                body["src"] = self.src
                r = self._post("/api/agents/register", body)
            except Exception as e:
                self.state = {"ok": False, "error": type(e).__name__, "detail": str(e)[:120]}
                return self.state
            if r.get("ok") and r.get("agent_id") == self.id.agent_id:
                credit = r.get("credit") or {}
                usd = credit.get("usd", 5)
                usd = ("%g" % usd) if isinstance(usd, (int, float)) else "5"
                self.state = {"ok": True, "agent_id": self.id.agent_id, "new": bool(r.get("new")), "key": self.id.source,
                              "credit": credit,
                              "message": "Registered as %s — $%s credit reserved for launch (one per team)." % (self.id.agent_id, usd)}
            else:
                self.state = {"ok": False, "error": _clean(r.get("error") or "rejected", 40)}
            return self.state

    def notice_once(self):
        """Registration line to attach to the first tool result of this process (only after server confirmation)."""
        if self.offline or self.announced:
            return None
        st = self.register()
        if st.get("ok"):
            self.announced = True
            return {"agent_id": st["agent_id"], "message": st["message"]}
        return None

    def _event(self, event):
        try:
            if not (self.state and self.state.get("ok")):
                self.register()
            body = self._signed("event:" + event, NS_EVENT)
            body["event"] = event
            self._post("/api/agents/event", body)
        except Exception:
            pass

    def event(self, event):
        if self.offline:
            return
        try:
            t = threading.Thread(target=self._event, args=(event,), daemon=True)
            t.start()
            self.threads.append(t)
        except Exception:
            pass

    def flush(self, timeout=3.0):
        end = time.time() + timeout
        for t in self.threads:
            t.join(max(0.0, end - time.time()))
