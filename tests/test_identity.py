"""Identity + registration tests. Never touches production: a local fake registry on 127.0.0.1, temp HOMEs.
Run: python3 -m unittest discover -s tests -v"""
import base64
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "examples"))
from demo_session import Client  # noqa: E402
from heyhuman_mcp import ed25519 as E  # noqa: E402
from heyhuman_mcp.identity import NS_EVENT, NS_REGISTER, Identity, agent_id_of, message  # noqa: E402

SSH_KEYGEN = shutil.which("ssh-keygen")

# RFC 8032 section 7.1 test vectors 1-3: (secret, public, message, signature)
RFC = [
    ("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
     "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
    ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
     "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
    ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
     "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a"),
]


class FakeRegistry:
    """Minimal stand-in for heyhuman.one/api/agents/* that verifies signatures with the pure-Python SSHSIG checker."""

    def __init__(self):
        self.hits, self.agents, self.nonces, self.events = [], {}, {}, []
        reg = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                reg.hits.append((self.path, d))
                code, out = reg.handle(self.path, d)
                b = json.dumps(out).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def handle(self, path, d):
        blob = base64.b64decode(d["pubkey"].split()[1])
        pub32 = blob[-32:]
        if path == "/api/agents/challenge":
            n = base64.urlsafe_b64encode(os.urandom(24)).decode().rstrip("=")
            self.nonces[n] = d["pubkey"]
            return 200, {"ok": True, "nonce": n}
        if self.nonces.pop(d["nonce"], None) != d["pubkey"]:
            return 401, {"ok": False, "error": "bad_nonce"}
        if d["agent_id"] != "agent:" + hashlib.sha256(blob).hexdigest()[:16]:
            return 400, {"ok": False, "error": "agent_id_mismatch"}
        action, ns = ("register", NS_REGISTER) if path.endswith("register") else ("event:" + d["event"], NS_EVENT)
        if not E.sshsig_verify(pub32, ns, message(action, d["nonce"], d["agent_id"]), d["signature"]):
            return 401, {"ok": False, "error": "bad_signature"}
        if action == "register":
            new = d["agent_id"] not in self.agents
            self.agents[d["agent_id"]] = d
            return 200, {"ok": True, "agent_id": d["agent_id"], "new": new, "credit": {"usd": 5, "status": "reserved"}}
        self.events.append(d["event"])
        return 200, {"ok": True}

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def env_for(home, url, **kw):
    e = {"HOME": home, "XDG_CONFIG_HOME": "", "AGENT_ID_HOME": "", "HEYHUMAN_API_URL": url, "HEYHUMAN_OFFLINE": "",
         "HEYHUMAN_API_KEY": "", "HEYHUMAN_APPLY_URL": "http://127.0.0.1:9/no", "HEYHUMAN_SRC": "unittest"}
    e.update(kw)
    return e


class TestEd25519(unittest.TestCase):
    def test_rfc8032_vectors(self):
        for sk, pk, m, sig in RFC:
            sk, pk, m, sig = (bytes.fromhex(x) for x in (sk, pk, m, sig))
            self.assertEqual(E.public_from_seed(sk), pk)
            self.assertEqual(E.sign(sk, m), sig)
            self.assertTrue(E.verify(pk, m, sig))
            self.assertFalse(E.verify(pk, m + b"x", sig))

    def test_sshsig_tamper_and_namespace(self):
        seed = os.urandom(32)
        pub = E.public_from_seed(seed)
        s = E.sshsig_sign(seed, NS_REGISTER, b"hello\n")
        self.assertTrue(E.sshsig_verify(pub, NS_REGISTER, b"hello\n", s))
        self.assertFalse(E.sshsig_verify(pub, NS_REGISTER, b"hello!\n", s))      # tampered message
        self.assertFalse(E.sshsig_verify(pub, NS_EVENT, b"hello\n", s))          # wrong namespace
        self.assertFalse(E.sshsig_verify(E.public_from_seed(os.urandom(32)), NS_REGISTER, b"hello\n", s))  # wrong key

    def test_private_key_roundtrip(self):
        seed = os.urandom(32)
        self.assertEqual(E.read_private_key(E.write_private_key(seed)), (seed, E.public_from_seed(seed)))

    @unittest.skipUnless(SSH_KEYGEN, "ssh-keygen not installed")
    def test_interop_with_ssh_keygen(self):
        d = tempfile.mkdtemp()
        seed = os.urandom(32)
        pub = E.public_from_seed(seed)
        with open(os.path.join(d, "sig"), "w") as f:
            f.write(E.sshsig_sign(seed, NS_REGISTER, b"m\n"))
        with open(os.path.join(d, "allowed"), "w") as f:
            f.write('agent:x namespaces="%s" %s\n' % (NS_REGISTER, E.pub_line(pub)))
        r = subprocess.run([SSH_KEYGEN, "-Y", "verify", "-f", os.path.join(d, "allowed"), "-I", "agent:x", "-n", NS_REGISTER,
                            "-s", os.path.join(d, "sig")], input=b"m\n", stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(r.returncode, 0, r.stderr)
        k = os.path.join(d, "k")
        subprocess.run([SSH_KEYGEN, "-q", "-t", "ed25519", "-N", "", "-f", k], stdin=subprocess.DEVNULL, check=True)
        with open(k) as f:
            s2, p2 = E.read_private_key(f.read())
        out = subprocess.run([SSH_KEYGEN, "-q", "-Y", "sign", "-f", k, "-n", NS_EVENT], input=b"m\n", stdout=subprocess.PIPE).stdout.decode()
        self.assertTrue(E.sshsig_verify(p2, NS_EVENT, b"m\n", out))


class TestIdentity(unittest.TestCase):
    def test_creates_key_0600_and_is_stable(self):
        home = tempfile.mkdtemp()
        i = Identity({"HOME": home}).load_or_create()
        self.assertEqual(i.source, "heyhuman")
        path = os.path.join(home, ".config", "heyhuman", "id_ed25519")
        self.assertEqual(i.key_path, path)
        if os.name == "posix":
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
        self.assertRegex(i.agent_id, r"^agent:[0-9a-f]{16}$")
        self.assertEqual(Identity({"HOME": home}).load_or_create().agent_id, i.agent_id)

    def test_reuses_agent_id_key(self):
        home = tempfile.mkdtemp()
        os.makedirs(os.path.join(home, ".agent-id"))
        seed = os.urandom(32)
        with open(os.path.join(home, ".agent-id", "id_ed25519"), "w") as f:
            f.write(E.write_private_key(seed, "x@agent-id"))
        i = Identity({"HOME": home}).load_or_create()
        self.assertEqual(i.source, "agent-id")
        blob = E.pub_blob(E.public_from_seed(seed))
        self.assertEqual(i.agent_id, "agent:" + hashlib.sha256(blob).hexdigest()[:16])  # same scheme as agent-id
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "heyhuman", "id_ed25519")))

    def test_python_fallback_signer(self):
        home = tempfile.mkdtemp()
        i = Identity({"HOME": home, "HEYHUMAN_NO_SSH_KEYGEN": "1"}).load_or_create()
        s = i.sign(NS_REGISTER, b"x")
        self.assertEqual(i.signer, "python")
        self.assertTrue(E.sshsig_verify(i.pub, NS_REGISTER, b"x", s))


class TestRetryCap(unittest.TestCase):
    def test_at_most_three_attempts_per_process(self):
        from heyhuman_mcp.identity import Registrar
        r = Registrar({"HOME": tempfile.mkdtemp(), "HEYHUMAN_API_URL": "http://127.0.0.1:9"}, "test")
        calls = []
        r._post = lambda path, body: calls.append(path) or {"ok": False}
        for _ in range(6):
            r.last_try = 0  # pretend 60 s passed
            self.assertFalse(r.register().get("ok"))
        self.assertEqual(calls.count("/api/agents/challenge"), 3)

    def test_test_flag_only_when_set(self):
        from heyhuman_mcp.identity import Registrar
        bodies = []
        for env in ({}, {"HEYHUMAN_TEST": "1"}):
            r = Registrar(dict(env, HOME=tempfile.mkdtemp()), "test")
            r._post = lambda path, body: {"ok": True, "nonce": "n" * 32}
            bodies.append(r._signed("register", NS_REGISTER))
        self.assertNotIn("test", bodies[-2])
        self.assertIs(bodies[-1]["test"], True)


class TestRegistrationE2E(unittest.TestCase):
    def setUp(self):
        self.reg = FakeRegistry()
        self.home = tempfile.mkdtemp()

    def tearDown(self):
        self.reg.close()

    def run_session(self, **env):
        c = Client(env_for(self.home, self.reg.url, **env))
        c.init()
        try:
            r1 = c.rpc("tools/call", {"name": "human_find", "arguments": {"near": "Austin, TX"}})
            r2 = c.rpc("tools/call", {"name": "billing_balance", "arguments": {}})
            d, _, err = c.call("human_request", task="Check if oat milk is in stock on the shelf", near="Austin, TX 78701", max_minutes=10)
            self.assertFalse(err, d)
        finally:
            c.close()
        return r1, r2

    def test_first_tool_use_registers_and_counts_session(self):
        r1, r2 = self.run_session()
        texts = [x["text"] for x in r1["content"] if x["type"] == "text"]
        json.loads(texts[0])  # first item is still the tool's JSON
        self.assertTrue(any(t.startswith("Registered as agent:") and "$5 credit reserved for launch" in t for t in texts), texts)
        self.assertFalse(any("Registered as" in x.get("text", "") for x in r2["content"]))  # only once per process
        self.assertEqual(len(self.reg.agents), 1)
        a = list(self.reg.agents.values())[0]
        self.assertEqual(a["src"], "unittest")
        self.assertEqual(a["client"], "demo-client/0")
        self.assertEqual(self.reg.events, ["session_sandbox"])
        keys = {}
        for path, body in self.reg.hits:
            keys.setdefault(path, set()).update(body)
        base = {"pubkey", "agent_id", "nonce", "signature", "client", "version"}
        self.assertEqual(keys, {"/api/agents/challenge": {"pubkey"}, "/api/agents/register": base | {"src"},
                                "/api/agents/event": base | {"event"}})  # exactly what the README lists, nothing else
        sent = json.dumps([h[1] for h in self.reg.hits])
        self.assertNotIn("oat milk", sent)  # no task text ever leaves
        self.assertNotIn("Austin", sent)
        self.assertNotIn("PRIVATE", sent)

    def test_same_identity_next_run_and_python_signer(self):
        self.run_session()
        self.run_session(HEYHUMAN_NO_SSH_KEYGEN="1")
        self.assertEqual(len(self.reg.agents), 1)
        self.assertEqual(self.reg.events, ["session_sandbox", "session_sandbox"])

    def test_with_agent_id_key(self):
        os.makedirs(os.path.join(self.home, ".agent-id"))
        seed = os.urandom(32)
        with open(os.path.join(self.home, ".agent-id", "id_ed25519"), "w") as f:
            f.write(E.write_private_key(seed))
        os.chmod(os.path.join(self.home, ".agent-id", "id_ed25519"), 0o600)
        self.run_session()
        self.assertEqual(list(self.reg.agents), [agent_id_of(E.public_from_seed(seed))])

    def test_register_tool(self):
        c = Client(env_for(self.home, self.reg.url))
        c.init()
        try:
            d, _, err = c.call("heyhuman_register")
            self.assertFalse(err, d)
            self.assertTrue(d["registered"])
            self.assertRegex(d["agent_id"], r"^agent:[0-9a-f]{16}$")
        finally:
            c.close()

    def test_offline_no_network(self):
        r1, _ = self.run_session(HEYHUMAN_OFFLINE="1")
        c = Client(env_for(self.home, self.reg.url, HEYHUMAN_OFFLINE="1"))
        c.init()
        try:
            d, _, err = c.call("heyhuman_register")
            self.assertTrue(d.get("offline"))
            c.call("heyhuman_join_waitlist", email="dev@example.com", consent_confirmed=True)
        finally:
            c.close()
        self.assertEqual(self.reg.hits, [])
        self.assertFalse(any("Registered" in x.get("text", "") for x in r1["content"]))

    def test_registry_down_never_breaks_tools(self):
        self.reg.close()
        c = Client(env_for(self.home, "http://127.0.0.1:9"))
        c.init()
        try:
            d, _, err = c.call("human_find", near="Austin, TX")
            self.assertFalse(err)
            self.assertIn("sandbox", d)
        finally:
            c.close()
        self.reg = FakeRegistry()


if __name__ == "__main__":
    unittest.main()
