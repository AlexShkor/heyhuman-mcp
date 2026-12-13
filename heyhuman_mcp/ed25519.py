"""Minimal Ed25519 (RFC 8032) + OpenSSH key / SSHSIG encoding. Python 3.8+ standard library only.

Used only as a fallback when `ssh-keygen` is not on PATH. The math follows the RFC 8032 section 6
reference implementation (tested against the RFC test vectors in tests/test_identity.py).
Not constant-time: it signs a short server nonce, once per session, on the user's own machine.
"""
import base64
import hashlib
import os
import struct

# ---------------- RFC 8032 reference arithmetic ----------------
p = 2 ** 255 - 19
L = 2 ** 252 + 27742317777372353535851937790883648493
d = -121665 * pow(121666, p - 2, p) % p
_SQRT_M1 = pow(2, (p - 1) // 4, p)


def _sha512(s):
    return hashlib.sha512(s).digest()


def _inv(x):
    return pow(x, p - 2, p)


def _add(P, Q):
    A, B = (P[1] - P[0]) * (Q[1] - Q[0]) % p, (P[1] + P[0]) * (Q[1] + Q[0]) % p
    C, D = 2 * P[3] * Q[3] * d % p, 2 * P[2] * Q[2] % p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % p, G * H % p, F * G % p, E * H % p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    if (P[0] * Q[2] - Q[0] * P[2]) % p != 0:
        return False
    return (P[1] * Q[2] - Q[1] * P[2]) % p == 0


def _recover_x(y, sign):
    if y >= p:
        return None
    x2 = (y * y - 1) * _inv(d * y * y + 1)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (p + 3) // 8, p)
    if (x * x - x2) % p != 0:
        x = x * _SQRT_M1 % p
    if (x * x - x2) % p != 0:
        return None
    if (x & 1) != sign:
        x = p - x
    return x


_gy = 4 * _inv(5) % p
_gx = _recover_x(_gy, 0)
G = (_gx, _gy, 1, _gx * _gy % p)


def _compress(P):
    zinv = _inv(P[2])
    x, y = P[0] * zinv % p, P[1] * zinv % p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _decompress(s):
    if len(s) != 32:
        raise ValueError("bad point length")
    y = int.from_bytes(s, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    x = _recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, x * y % p)


def _expand(secret):
    if len(secret) != 32:
        raise ValueError("bad seed length")
    h = _sha512(secret)
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def public_from_seed(seed):
    a, _ = _expand(seed)
    return _compress(_mul(a, G))


def sign(seed, msg):
    a, prefix = _expand(seed)
    A = _compress(_mul(a, G))
    r = int.from_bytes(_sha512(prefix + msg), "little") % L
    R = _compress(_mul(r, G))
    h = int.from_bytes(_sha512(R + A + msg), "little") % L
    s = (r + h * a) % L
    return R + int.to_bytes(s, 32, "little")


def verify(public, msg, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    A = _decompress(public)
    if not A:
        return False
    Rs = signature[:32]
    R = _decompress(Rs)
    if not R:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    h = int.from_bytes(_sha512(Rs + public + msg), "little") % L
    return _equal(_mul(s, G), _add(R, _mul(h, A)))


# ---------------- SSH wire encoding ----------------
def _str(b):
    if isinstance(b, str):
        b = b.encode()
    return struct.pack(">I", len(b)) + b


class _Reader:
    def __init__(self, b):
        self.b, self.i = b, 0

    def u32(self):
        if self.i + 4 > len(self.b):
            raise ValueError("truncated")
        v = struct.unpack(">I", self.b[self.i:self.i + 4])[0]
        self.i += 4
        return v

    def string(self):
        n = self.u32()
        if n > len(self.b) - self.i:
            raise ValueError("truncated")
        v = self.b[self.i:self.i + n]
        self.i += n
        return v


def pub_blob(pub32):
    return _str("ssh-ed25519") + _str(pub32)


def pub_line(pub32, comment=""):
    s = "ssh-ed25519 " + base64.b64encode(pub_blob(pub32)).decode()
    return s + (" " + comment if comment else "")


def _armor(kind, raw):
    b = base64.b64encode(raw).decode()
    body = "\n".join(b[i:i + 70] for i in range(0, len(b), 70))
    return "-----BEGIN %s-----\n%s\n-----END %s-----\n" % (kind, body, kind)


def _unarmor(kind, text):
    begin, end = "-----BEGIN %s-----" % kind, "-----END %s-----" % kind
    if begin not in text or end not in text:
        raise ValueError("not an armored %s" % kind)
    inner = text.split(begin, 1)[1].split(end, 1)[0]
    return base64.b64decode("".join(inner.split()), validate=True)


def write_private_key(seed, comment="heyhuman-agent"):
    """Unencrypted openssh-key-v1 file content (same format `ssh-keygen -t ed25519 -N ""` writes)."""
    pub = public_from_seed(seed)
    check = os.urandom(4)
    priv = check + check + _str("ssh-ed25519") + _str(pub) + _str(seed + pub) + _str(comment)
    pad = 1
    while len(priv) % 8:
        priv += bytes([pad])
        pad += 1
    raw = (b"openssh-key-v1\0" + _str("none") + _str("none") + _str(b"") + struct.pack(">I", 1)
           + _str(pub_blob(pub)) + _str(priv))
    return _armor("OPENSSH PRIVATE KEY", raw)


def read_private_key(text):
    """-> (seed32, pub32). Raises ValueError for encrypted / non-ed25519 / malformed keys."""
    raw = _unarmor("OPENSSH PRIVATE KEY", text)
    magic = b"openssh-key-v1\0"
    if not raw.startswith(magic):
        raise ValueError("bad magic")
    r = _Reader(raw[len(magic):])
    cipher, kdf, _opts = r.string(), r.string(), r.string()
    if cipher != b"none" or kdf != b"none":
        raise ValueError("encrypted key (passphrase) is not supported")
    if r.u32() != 1:
        raise ValueError("expected exactly one key")
    r.string()  # public blob
    pr = _Reader(r.string())
    if pr.u32() != pr.u32():
        raise ValueError("checkint mismatch")
    if pr.string() != b"ssh-ed25519":
        raise ValueError("not an ed25519 key")
    pub, sk = pr.string(), pr.string()
    if len(pub) != 32 or len(sk) != 64 or sk[32:] != pub:
        raise ValueError("bad ed25519 key")
    seed = sk[:32]
    if public_from_seed(seed) != pub:
        raise ValueError("key does not match its public part")
    return seed, pub


def sshsig_signed_data(namespace, msg, hash_alg="sha512"):
    h = hashlib.new(hash_alg, msg).digest()
    return b"SSHSIG" + _str(namespace) + _str(b"") + _str(hash_alg) + _str(h)


def sshsig_sign(seed, namespace, msg):
    """Armored SSH signature, byte-compatible with `ssh-keygen -Y sign -n <namespace>` (sha512)."""
    pub = public_from_seed(seed)
    sig = sign(seed, sshsig_signed_data(namespace, msg))
    raw = (b"SSHSIG" + struct.pack(">I", 1) + _str(pub_blob(pub)) + _str(namespace) + _str(b"")
           + _str("sha512") + _str(_str("ssh-ed25519") + _str(sig)))
    return _armor("SSH SIGNATURE", raw)


def sshsig_verify(pub32, namespace, msg, armored):
    """Pure-Python check of an armored SSHSIG (used by tests; the server uses ssh-keygen -Y verify)."""
    try:
        raw = _unarmor("SSH SIGNATURE", armored)
        if not raw.startswith(b"SSHSIG"):
            return False
        r = _Reader(raw[6:])
        if r.u32() != 1:
            return False
        if r.string() != pub_blob(pub32):
            return False
        if r.string() != (namespace.encode() if isinstance(namespace, str) else namespace):
            return False
        r.string()
        alg = r.string().decode()
        if alg not in ("sha512", "sha256"):
            return False
        sr = _Reader(r.string())
        if sr.string() != b"ssh-ed25519":
            return False
        return verify(pub32, sshsig_signed_data(namespace, msg, alg), sr.string())
    except Exception:
        return False
