import hashlib
import hmac
import os
import secrets

from . import config, db


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return salt.hex() + "$" + h.hex()


def check_password(pw: str, stored: str) -> bool:
    try:
        salt, h = stored.split("$")
        calc = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def login(login_: str, password: str):
    u = db.one("SELECT * FROM users WHERE login=? AND active=1", (login_.strip(),))
    if not u or not check_password(password, u["pass_hash"]):
        return None
    token = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions(token,user_id,created_at) VALUES(?,?,?)", (token, u["id"], db.now()))
    return token, public(u)


def user_by_token(token: str):
    if not token:
        return None
    return db.one(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND u.active=1", (token,))


def public(u: dict) -> dict:
    return {k: u[k] for k in ("id", "name", "login", "role", "department", "position", "active")}


def ensure_admin():
    if not db.one("SELECT id FROM users WHERE role='admin'"):
        db.run("INSERT INTO users(name,login,pass_hash,role,created_at) VALUES(?,?,?,?,?)",
               ("Administrator", config.ADMIN_LOGIN, hash_password(config.ADMIN_PASSWORD), "admin", db.now()))
