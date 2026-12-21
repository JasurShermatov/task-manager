"""Integratsiya parollarini bazada shifrlangan holda saqlash (Fernet). Kalit: SECRET_KEY yoki DATA_DIR/secret.key (o'zi yaratiladi)."""
import base64
import hashlib
import os

from . import config

_f = None


def _fernet():
    global _f
    if _f is None:
        from cryptography.fernet import Fernet
        env = os.environ.get("SECRET_KEY", "").strip()
        if env:
            key = base64.urlsafe_b64encode(hashlib.sha256(env.encode()).digest())
        else:
            p = config.DATA_DIR / "secret.key"
            if not p.exists():
                config.DATA_DIR.mkdir(parents=True, exist_ok=True)
                p.write_bytes(Fernet.generate_key())
                try:
                    os.chmod(p, 0o600)
                except OSError:
                    pass
            key = p.read_bytes().strip()
        _f = Fernet(key)
    return _f


def enc(text: str) -> str:
    return "enc:" + _fernet().encrypt((text or "").encode()).decode()


def dec(value: str) -> str:
    if not value:
        return ""
    if value.startswith("enc:"):
        return _fernet().decrypt(value[4:].encode()).decode()
    return value
