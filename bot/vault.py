"""Encryption for everything the bot saves.

Format (shared with docs/index.html, which decrypts it with WebCrypto):
  meta.json  : {"v":1,"kdf":"pbkdf2-sha256","iter":N,"salt":b64,"check":<sealed "watch-flipper">}
  *.enc      : {"v":1,"iv":b64,"ct":b64}   AES-256-GCM, ct includes the 16-byte tag
The key is PBKDF2-SHA256(passphrase, salt, iter). Without the passphrase the files are noise.
"""
import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ITERATIONS = 310_000
CHECK_TEXT = "watch-flipper"


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.b64decode(s)


class WrongPassphrase(Exception):
    pass


def derive_key(passphrase: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, iterations, 32)


def seal(key: bytes, obj) -> str:
    iv = os.urandom(12)
    pt = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ct = AESGCM(key).encrypt(iv, pt, None)
    return json.dumps({"v": 1, "iv": _b64(iv), "ct": _b64(ct)})


def open_sealed(key: bytes, text: str):
    d = json.loads(text)
    try:
        pt = AESGCM(key).decrypt(_unb64(d["iv"]), _unb64(d["ct"]), None)
    except Exception as e:  # InvalidTag
        raise WrongPassphrase("could not decrypt: wrong passphrase or damaged file") from e
    return json.loads(pt.decode("utf-8"))


class Vault:
    """Reads and writes encrypted files in one folder (a checkout of the data branch)."""

    def __init__(self, folder: str, passphrase: str):
        if not passphrase:
            raise SystemExit("PASSPHRASE is not set. Add it under Settings > Secrets and variables > Actions.")
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        meta_path = os.path.join(folder, "meta.json")
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
            self.key = derive_key(passphrase, _unb64(meta["salt"]), meta["iter"])
            if open_sealed(self.key, meta["check"]) != CHECK_TEXT:
                raise WrongPassphrase("passphrase check failed")
            self.created = False
        else:
            salt = os.urandom(16)
            self.key = derive_key(passphrase, salt)
            meta = {"v": 1, "kdf": "pbkdf2-sha256", "iter": ITERATIONS, "salt": _b64(salt),
                    "check": seal(self.key, CHECK_TEXT)}
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump(meta, f)
            self.created = True

    def load(self, name: str, default=None):
        path = os.path.join(self.folder, name)
        if not os.path.exists(path):
            return default
        with open(path, encoding="utf-8") as f:
            return open_sealed(self.key, f.read())

    def save(self, name: str, obj) -> None:
        path = os.path.join(self.folder, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(seal(self.key, obj))
        os.replace(tmp, path)
