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
        """With no passphrase, files are saved as plain (readable) JSON."""
        self.folder = folder
        os.makedirs(folder, exist_ok=True)
        meta_path = os.path.join(folder, "meta.json")
        if not passphrase:
            if os.path.exists(meta_path):
                with open(meta_path, encoding="utf-8") as f:
                    if not json.load(f).get("plain"):
                        raise WrongPassphrase("saved data is encrypted but PASSPHRASE is not set")
                self.created = False
            else:
                with open(meta_path, "w", encoding="utf-8") as f:
                    json.dump({"v": 1, "plain": True}, f)
                self.created = True
            self.key = None
            return
        meta = None
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = json.load(f)
        if meta and meta.get("plain"):
            # a passphrase was just set: encrypt the saved files in place, so price history and notes are kept
            salt = os.urandom(16)
            self.key = derive_key(passphrase, salt)
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if name.endswith(".enc") and os.path.isfile(path):
                    with open(path, encoding="utf-8") as f:
                        obj = json.load(f)
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(seal(self.key, obj))
            with open(meta_path, "w", encoding="utf-8") as f:
                json.dump({"v": 1, "kdf": "pbkdf2-sha256", "iter": ITERATIONS, "salt": _b64(salt),
                           "check": seal(self.key, CHECK_TEXT)}, f)
            self.created = False
            return
        if meta:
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
            text = f.read()
        if self.key is None:
            return json.loads(text)
        obj = json.loads(text)
        if not (isinstance(obj, dict) and "ct" in obj and "iv" in obj):
            return obj  # a plain copy from before the passphrase was set (a device saving notes late)
        return open_sealed(self.key, text)

    def save(self, name: str, obj) -> None:
        path = os.path.join(self.folder, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(json.dumps(obj, separators=(",", ":"), ensure_ascii=False) if self.key is None else seal(self.key, obj))
        os.replace(tmp, path)
