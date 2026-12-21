"""HTTP API (Starlette) + fon ishlari (muddat nazorati, manba sinxroni, xotira indeksi)."""
import contextlib
import os
import json
import mimetypes
import secrets
import re
import threading
import time
from pathlib import Path

import requests
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Route

from . import agent, auth, clock, config, db, erp, group, memory, reports, sources, tasks, vault


class ApiError(Exception):
    def __init__(self, msg, status=400):
        self.msg, self.status = msg, status


def api(*roles):
    """Dekorator: token tekshiradi, JSON/formani o'qiydi, sinxron funksiyani thread-pool'da ishlatadi."""
    def deco(fn):
        async def handler(request: Request):
            token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or request.query_params.get("t", "")
            data, uploads = {}, []
            ctype = request.headers.get("content-type", "")
            try:
                if ctype.startswith("application/json"):
                    data = await request.json()
                elif ctype.startswith("multipart/form-data"):
                    form = await request.form()
                    for k, v in form.multi_items():
                        if hasattr(v, "filename"):
                            uploads.append((v.filename, v.content_type or "", await v.read()))
                        else:
                            data[k] = v
            except Exception:
                return JSONResponse({"error": "So'rov formati noto'g'ri"}, status_code=400)

            def work():
                user = auth.user_by_token(token) if roles != ("public",) else None
                if roles != ("public",):
                    if not user:
                        raise ApiError("Kirish talab qilinadi", 401)
                    if roles and user["role"] not in roles:
                        raise ApiError("Ruxsat yo'q", 403)
                return fn({"user": user, "data": data if isinstance(data, dict) else {}, "uploads": uploads,
                           "path": request.path_params, "query": dict(request.query_params), "token": token})
            try:
                out = await run_in_threadpool(work)
            except ApiError as e:
                return JSONResponse({"error": e.msg}, status_code=e.status)
            except ValueError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            except Exception as e:
                import traceback; traceback.print_exc()
                return JSONResponse({"error": f"Ichki xatolik: {str(e)[:200]}"}, status_code=500)
            return out if not isinstance(out, (dict, list)) else JSONResponse(out, headers={"Cache-Control": "no-store"})
        return handler
    return deco


# ---------------- auth ----------------
_fails = {}   # login -> muvaffaqiyatsiz urinish vaqtlari (parol tanlashdan himoya; bitta jarayon ichida)
FAIL_LIMIT, FAIL_WINDOW = 8, 600


@api("public")
def login(c):
    lg = str(c["data"].get("login", "")).strip()
    now = time.time()
    recent = [t for t in _fails.get(lg.lower(), []) if now - t < FAIL_WINDOW]
    if len(recent) >= FAIL_LIMIT:
        raise ApiError("Juda ko'p noto'g'ri urinish. 10 daqiqadan keyin qayta urinib ko'ring.", 429)
    r = auth.login(lg, str(c["data"].get("password", "")))
    if not r:
        if len(_fails) > 5000:
            _fails.clear()
        _fails[lg.lower()] = recent + [now]
        raise ApiError("Login yoki parol noto'g'ri", 401)
    _fails.pop(lg.lower(), None)
    return {"token": r[0], "user": r[1]}


@api()
def me(c):
    return {"user": auth.public(c["user"]), "company": db.setting("company_name"), "mock": config.MOCK_LLM,
            "stt": bool(db.setting("openai_api_key"))}     # ovoz→matn serverda bormi (yo'q bo'lsa brauzer diktovkasi ishlaydi)


@api()
def me_update(c):
    """Har kim o'z login va parolini o'zgartira oladi (joriy parol bilan tasdiqlanadi)."""
    u, d = c["user"], c["data"]
    if not auth.check_password(str(d.get("current_password", "")), u["pass_hash"]):
        raise ApiError("Joriy parol noto'g'ri")
    lg, pw = str(d.get("login", "")).strip(), str(d.get("password", ""))
    if lg and lg != u["login"]:
        if db.one("SELECT id FROM users WHERE login=? AND id<>?", (lg, u["id"])):
            raise ApiError("Bu login band")
        db.run("UPDATE users SET login=? WHERE id=?", (lg, u["id"]))
    if pw:
        if len(pw) < 4:
            raise ApiError("Parol kamida 4 belgi")
        db.run("UPDATE users SET pass_hash=? WHERE id=?", (auth.hash_password(pw), u["id"]))
        db.run("DELETE FROM sessions WHERE user_id=? AND token<>?", (u["id"], c["token"]))
    return {"user": auth.public(db.one("SELECT * FROM users WHERE id=?", (u["id"],)))}


@api()
def logout(c):
    db.run("DELETE FROM sessions WHERE token=?", (c["token"],))
    return {"ok": True}


# ---------------- admin: foydalanuvchilar ----------------
@api("admin", "boss")
def users_list(c):
    rows = db.q("SELECT * FROM users ORDER BY role, department, name")
    if c["user"]["role"] != "admin":      # administrator boshqalarga ko'rinmaydi
        rows = [u for u in rows if u["role"] != "admin"]
    return {"users": [auth.public(u) for u in rows]}


def _departments():
    names = {r["name"] for r in db.q("SELECT name FROM departments")}
    names |= {r["department"] for r in db.q("SELECT DISTINCT department FROM users WHERE role='head' AND department<>''")}
    return sorted(names, key=str.lower)


def _add_department(name: str):
    name = " ".join((name or "").split())[:60]
    if name:
        db.run("INSERT OR IGNORE INTO departments(name,created_at) VALUES(?,?)", (name, db.now()))
    return name


@api("admin")
def departments_get(c):
    used = {r["department"]: r["n"] for r in db.q("SELECT department, COUNT(*) n FROM users WHERE role='head' AND active=1 GROUP BY department")}
    return {"departments": [{"name": d, "heads": used.get(d, 0)} for d in _departments()]}


@api("admin")
def departments_post(c):
    name = _add_department(str(c["data"].get("name", "")))
    if not name:
        raise ApiError("Bo'lim nomini kiriting")
    return {"name": name}


@api("admin")
def departments_delete(c):
    name = str(c["data"].get("name", "")).strip()
    if db.one("SELECT id FROM users WHERE role='head' AND department=?", (name,)):
        raise ApiError("Bu bo'limda bo'lim boshlig'i bor — avval uni boshqa bo'limga o'tkazing")
    db.run("DELETE FROM departments WHERE name=?", (name,))
    return {"ok": True}


@api("admin")
def users_create(c):
    d = c["data"]
    name, lg, pw, role = (str(d.get(k, "")).strip() for k in ("name", "login", "password", "role"))
    if not name or not lg or len(pw) < 4 or role not in ("admin", "boss", "head"):
        raise ApiError("Ism, login, parol (kamida 4 belgi) va rol kerak")
    if role == "head" and not str(d.get("department", "")).strip():
        raise ApiError("Bo'lim boshlig'i uchun bo'lim nomi kerak")
    if db.one("SELECT id FROM users WHERE login=?", (lg,)):
        raise ApiError("Bu login band")
    dept = _add_department(str(d.get("department", ""))) if role == "head" else ""
    uid = db.run("INSERT INTO users(name,login,pass_hash,role,department,position,created_at) VALUES(?,?,?,?,?,?,?)",
                 (name, lg, auth.hash_password(pw), role, dept,
                  str(d.get("position", "")).strip(), db.now()))
    return {"user": auth.public(db.one("SELECT * FROM users WHERE id=?", (uid,)))}


@api("admin")
def users_update(c):
    uid, d = int(c["path"]["id"]), c["data"]
    u = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not u:
        raise ApiError("Topilmadi", 404)
    if str(d.get("login", "")).strip() and db.one("SELECT id FROM users WHERE login=? AND id<>?", (str(d["login"]).strip(), uid)):
        raise ApiError("Bu login band")
    if uid == c["user"]["id"] and d.get("role") not in (None, "", "admin"):
        raise ApiError("O'z rolingizni o'zgartira olmaysiz")
    for k in ("name", "login", "department", "position"):
        if k not in d:
            continue
        v = str(d[k]).strip()
        if v or k in ("department", "position"):
            db.run(f"UPDATE users SET {k}=? WHERE id=?", (v, uid))
    if d.get("role") in ("admin", "boss", "head"):
        db.run("UPDATE users SET role=? WHERE id=?", (d["role"], uid))
    cur = db.one("SELECT role, department FROM users WHERE id=?", (uid,))
    if cur["role"] == "head":
        if not cur["department"]:
            raise ApiError("Bo'lim boshlig'i uchun bo'limni tanlang")
        _add_department(cur["department"])
    elif cur["department"]:
        db.run("UPDATE users SET department='' WHERE id=?", (uid,))
    if "active" in d:
        if uid == c["user"]["id"] and not d["active"]:
            raise ApiError("O'zingizni o'chira olmaysiz")
        db.run("UPDATE users SET active=? WHERE id=?", (1 if d["active"] else 0, uid))
        if not d["active"]:
            db.run("DELETE FROM sessions WHERE user_id=?", (uid,))
    if d.get("password"):
        if len(str(d["password"])) < 4:
            raise ApiError("Parol kamida 4 belgi")
        db.run("UPDATE users SET pass_hash=? WHERE id=?", (auth.hash_password(str(d["password"])), uid))
        # parol tiklandi — shu xodimning eski kirishlari yopiladi (admin o'zinikini o'zgartirsa, joriy kirishi qoladi)
        db.run("DELETE FROM sessions WHERE user_id=? AND token<>?", (uid, c["token"]))
    return {"user": auth.public(db.one("SELECT * FROM users WHERE id=?", (uid,)))}


# ---------------- admin: sozlamalar ----------------
EDITABLE = ["company_name", "boss_instructions", "llm_provider", "openai_llm_model", "openai_fast_model", "anthropic_api_key", "llm_model", "llm_fast_model", "web_search", "auto_memory", "openai_api_key", "stt_model", "stt_language", "stt_fix",
            "embed_provider", "openai_embed_model", "ollama_url", "ollama_embed_model", "work_start", "work_end",
            "work_days", "short_deadline_hours", "history_messages", "memory_top_k", "source_sync_minutes", "daily_report_time"]


def _mask(v):
    return ("••••" + v[-4:]) if v else ""


def _clean_key(v: str) -> str:
    """API kalit faqat oddiy belgilardan iborat. Nusxalashda qo'shilib qolgan ko'rinmas belgi, emoji va bo'shliqlar olib tashlanadi
    (aks holda so'rov sarlavhasi yuborilmay, «latin-1 codec» xatosi chiqadi)."""
    return "".join(ch for ch in (v or "") if 33 <= ord(ch) < 127)


def _extract_key(raw: str) -> str:
    """Qo'yilgan matn ichidan kalitning o'zini ajratib oladi (yonida nom, «Bearer», qo'shtirnoq, bo'shliq bo'lsa ham).
    Kalit topilmasa — nima qo'yilganini ko'rsatib, aniq xato beradi."""
    v = _clean_key(raw)
    if not v:
        return ""
    spaced = "".join(ch if 33 <= ord(ch) < 127 else " " for ch in (raw or ""))   # yonidagi so'zlar kalitga yopishib qolmasin
    m = re.search(r"sk-[A-Za-z0-9_\-]{20,}", spaced) or re.search(r"sk-[A-Za-z0-9_\-]{20,}", v)
    if m:
        return m.group(0)
    seen = f"Siz qo'ygan matn «{v[:6]}…» bilan boshlanadi, uzunligi {len(v)} belgi."
    if "sk-" in v:
        raise ApiError("Bu kalitning qisqartirilgan ko'rinishi (masalan «sk-...AbCd»), to'liq kalit emas. Kalit sahifasidagi ro'yxatda faqat "
                       "qisqartirilgani ko'rinadi — to'liq kalit faqat yaratilgan paytda bir marta beriladi. Yangi kalit yarating "
                       "(Create new secret key) va chiqqan oynadagi «Copy» tugmasi bilan nusxalang. " + seen)
    raise ApiError("Bu API kalit emas: ichida «sk-» bilan boshlanadigan kalit yo'q. " + seen + " Kalit sahifasida yangi kalit yarating "
                   "(OpenAI: platform.openai.com → API keys → Create new secret key) va chiqqan oynadagi «Copy» tugmasi bilan nusxalang — "
                   "kalit nomi yoki ro'yxatdagi qator emas, aynan kalitning o'zi kerak.")


def _fix_keys():
    for k in config.SECRET_KEYS:      # avval saqlangan kalitlarni tozalaymiz
        r = db.one("SELECT value FROM settings WHERE key=?", (k,))
        if r and r["value"] and r["value"] != _clean_key(r["value"]):
            db.run("UPDATE settings SET value=? WHERE key=?", (_clean_key(r["value"]), k))
    _fix_keys_move()


def _fix_keys_move():
    """Kalit noto'g'ri maydonga qo'yilgan bo'lsa o'zi to'g'rilaydi: Claude kaliti (sk-ant-…) OpenAI maydonida bo'lsa — Claude'ga
    ko'chiradi va provayderni Claude qiladi; aksincha bo'lsa — OpenAI'ga."""
    raw = lambda k: (db.one("SELECT value FROM settings WHERE key=?", (k,)) or {}).get("value") or ""
    oa, an = raw("openai_api_key"), raw("anthropic_api_key")
    if oa.startswith("sk-ant-"):
        db.set_setting("anthropic_api_key", oa)
        db.run("UPDATE settings SET value='' WHERE key='openai_api_key'")
        db.set_setting("llm_provider", "anthropic")
    elif an and an.startswith("sk-") and not an.startswith("sk-ant-"):
        db.set_setting("openai_api_key", an)
        db.run("UPDATE settings SET value='' WHERE key='anthropic_api_key'")
        db.set_setting("llm_provider", "openai")


@api("admin")
def settings_get(c):
    out = {k: db.setting(k) for k in EDITABLE}
    for k in config.SECRET_KEYS:
        out[k] = _mask(out[k])
    from . import llm
    return {"settings": out, "memory": memory.stats(), "active_provider": llm.provider(), "active_model": llm.resolve_model(),
            "usage": db.q("SELECT u.name, g.model, SUM(g.input_tokens) input_tokens, SUM(g.output_tokens) output_tokens, "
                          "SUM(g.calls) calls FROM usage g LEFT JOIN users u ON u.id=g.user_id "
                          "WHERE g.day>=? GROUP BY g.user_id, g.model ORDER BY input_tokens DESC",
                          (clock.local_now().strftime("%Y-%m-01"),))}


@api("admin")
def settings_put(c):
    before = memory.model_name()
    for k, v in c["data"].items():
        if k not in EDITABLE:
            continue
        v = str(v).strip()
        if k in config.SECRET_KEYS and v == "__clear__":
            db.run("UPDATE settings SET value='' WHERE key=?", (k,))     # kalitni o'chirish
            continue
        if k in config.SECRET_KEYS and (v.startswith("••••") or v == ""):
            continue   # o'zgartirilmagan
        if k in config.SECRET_KEYS:
            v = _extract_key(v)
            if not v:
                continue
        db.set_setting(k, v)
    _fix_keys()
    if memory.model_name() != before:
        memory.reindex_all()
    return {"ok": True}


@api("admin")
def memory_reindex(c):
    memory.reindex_all()
    return {"ok": True, "memory": memory.stats()}


# ---------------- fayllar ----------------
def _save_upload(user, name, mime, raw):
    if len(raw) > 30_000_000:
        raise ApiError("Fayl 30 MB dan katta")
    name = Path(name or "fayl").name
    mime = mime or mimetypes.guess_type(name)[0] or "application/octet-stream"
    p = config.UPLOAD_DIR / f"{secrets.token_hex(8)}_{name}"
    p.write_bytes(raw)
    fid = db.run("INSERT INTO files(owner_id,name,mime,path,size,created_at) VALUES(?,?,?,?,?,?)",
                 (user["id"], name, mime, str(p), len(raw), db.now()))
    return {"id": fid, "name": name, "mime": mime}


@api()
def upload(c):
    if not c["uploads"]:
        raise ApiError("Fayl yo'q")
    return {"files": [_save_upload(c["user"], *u) for u in c["uploads"]]}


@api()
def file_get(c):
    f = db.one("SELECT * FROM files WHERE id=?", (int(c["path"]["id"]),))
    if not f or not Path(f["path"]).exists():
        raise ApiError("Topilmadi", 404)
    u = c["user"]
    if u["role"] == "head" and f["owner_id"] != u["id"]:
        # faqat o'ziga berilgan vazifaga biriktirilgan faylni ko'ra oladi
        ok = any(f["id"] in (db.jload(t["file_ids"], []) or []) for t in db.q("SELECT file_ids FROM tasks WHERE assignee_id=?", (u["id"],)))
        if not ok:
            raise ApiError("Ruxsat yo'q", 403)
    return FileResponse(f["path"], media_type=f["mime"], filename=f["name"], content_disposition_type="inline")


@api()
def transcribe(c):
    key = _clean_key(db.setting("openai_api_key"))
    if not key:
        raise ApiError("Ovozli xabar uchun OpenAI kaliti kerak — hozir kiritilmagan. Matn bilan yozing yoki admin Sozlamalar'da OpenAI kalitini kiritsin.")
    if not c["uploads"]:
        raise ApiError("Audio yo'q")
    name, mime, raw = c["uploads"][0]
    words = _stt_words()
    data = {"model": db.setting("stt_model")}
    lang = (db.setting("stt_language", "uz") or "uz").strip().lower()
    if lang in ("uz", "ru", "en"):
        data["language"] = lang                    # til aniq aytilsa, o'zbekcha boshqa turkiy tilga adashtirilmaydi
    # lug'at: model shu so'zlarni to'g'ri yozishi uchun (ismlar, bo'limlar, kompaniya atamalari)
    data["prompt"] = "Ish yuzasidan o'zbekcha ovozli xabar. Uchrashi mumkin bo'lgan so'zlar: " + ", ".join(words) + "."

    def ask(d):
        return requests.post("https://api.openai.com/v1/audio/transcriptions", timeout=120,
                             headers={"Authorization": "Bearer " + key},
                             files={"file": (name or "audio.webm", raw, mime or "audio/webm")}, data=d)
    r = ask(data)
    if r.status_code == 400:                       # model til/lug'at parametrini qabul qilmasa — ularsiz
        r = ask({"model": data["model"]})
    if r.status_code == 401:
        raise ApiError("Ovozli xabar ishlamadi: OpenAI kaliti noto'g'ri. Admin Sozlamalar'da OpenAI kalitini qayta kiritsin (platform.openai.com → API keys).")
    if r.status_code == 429:
        raise ApiError("Ovozli xabar ishlamadi: OpenAI hisobida mablag' yo'q yoki limit tugagan (platform.openai.com → Billing).")
    if r.status_code != 200:
        raise ApiError(f"Ovozni o'qib bo'lmadi ({r.status_code}). Matn bilan yozib ko'ring.")
    raw_text = (r.json().get("text", "") or "").strip()
    fixed = raw_text
    if raw_text and db.setting("stt_fix", "1") == "1":
        try:
            fixed = _stt_fix(raw_text, words, c["user"]) or raw_text
        except Exception as e:
            print("[ovoz] tuzatish o'tmadi:", repr(e)[:200])
    return {"text": fixed, "raw": raw_text}


def _stt_words():
    """Ovozni tanishda uchraydigan o'ziga xos so'zlar: kompaniya, xodimlar, bo'limlar, obyekt va atamalar."""
    words = [db.setting("company_name") or ""]
    for u in db.q("SELECT name, department FROM users WHERE active=1 AND role IN ('boss','head')"):
        words += [u["name"], u["department"] or ""]
    words += [s["name"].replace("Chatdan: ", "") for s in db.q("SELECT name FROM sources LIMIT 30")]
    words += ["vazifa", "topshiriq", "hisobot", "sotuv", "lid", "shartnoma", "to'lov", "qarzdorlik", "tushum", "xarajat", "obyekt",
              "kvartira", "qurilish", "smeta", "marketing", "moliya", "kadrlar", "yuridik", "ERP", "SAFF", "Uysot", "grafik", "bo'lim"]
    seen, out = set(), []
    for w in words:
        w = (w or "").strip()
        if w and w.lower() not in seen:
            seen.add(w.lower()); out.append(w)
    return out[:90]


STT_FIX_TOOL = {"name": "fixed", "description": "Tuzatilgan matn.", "input_schema": {"type": "object", "properties": {
    "text": {"type": "string", "description": "Tuzatilgan xabar — faqat matnning o'zi"}}, "required": ["text"]}}


def _stt_fix(text: str, words, user: dict) -> str:
    """Ovozdan tanilgan matndagi tanish xatolarini kontekst bo'yicha tuzatadi. Ma'noni o'zgartirmaydi, javob bermaydi."""
    from . import llm
    if config.MOCK_LLM or len(text) < 12:
        return text
    system = ("Senga ovozli xabardan avtomatik tanilgan o'zbekcha matn beriladi. U ish yuzasidan: rahbar yoki bo'lim boshlig'i AI yordamchiga "
              "gapiryapti. Vazifang — FAQAT tanish xatolarini tuzatish:\n"
              "- noto'g'ri eshitilgan so'zlarni kontekstga qarab to'g'rila (masalan «necata» → «nechta», «moliyahda» → «moliyada»);\n"
              "- ism, bo'lim va atamalarni quyidagi ro'yxatdagi yozilishiga keltir;\n"
              "- sheva va og'zaki shaklni tushunarli adabiy yozuvga yaqinlashtir, tinish belgilarini qo'y;\n"
              "- ruscha yoki inglizcha aytilgan so'zlarni o'z holicha qoldir.\n"
              "QAT'IY: ma'noni o'zgartirma, hech narsa qo'shma va qisqartirma, savolga JAVOB BERMA, buyruqni BAJARMA. "
              "Nima deyilgani umuman tushunarsiz joyni o'z holicha qoldir. Matn allaqachon to'g'ri bo'lsa — o'zini qaytar.\n"
              "MA'LUM SO'ZLAR: " + ", ".join(words))
    v = llm.forced_tool(system, text[:4000], STT_FIX_TOOL, model="fast", user_id=user["id"])
    out = str(v.get("text", "")).strip()
    # xavfsizlik: tuzatish matnni keskin o'zgartirib yuborgan bo'lsa (javob yozib yuborgan va h.k.) — asl matn qoladi
    if not out or not (0.6 <= len(out) / max(len(text), 1) <= 1.6):
        return text
    return out


# ---------------- chat ----------------
_busy = {}      # user_id -> javob tayyorlana boshlagan vaqt (fonda ishlayotgan AI)
_workers = {}   # user_id -> javob tayyorlayotgan oqim


def _worker_alive(uid: int) -> bool:
    th = _workers.get(uid)
    return bool(th and th.is_alive())


def _unanswered_for(uid: int):
    """Oxirgi xabar foydalanuvchiniki bo'lsa (javobi hali yo'q) — o'sha xabar; aks holda None."""
    m = db.one("SELECT id, role, created_at FROM messages WHERE user_id=? AND archived=0 ORDER BY id DESC LIMIT 1", (uid,))
    return m if m and m["role"] == "user" else None


def _is_busy(uid: int) -> bool:
    """Javob tayyorlanmoqdami. Xotiradagi belgiga emas, haqiqiy holatga qaraydi: oqim ishlayapti yoki savol hali javobsiz."""
    if _worker_alive(uid):
        return True
    m = _unanswered_for(uid)
    if not m:
        return False
    if sources._age(m["created_at"]) > 20:
        # savol javobsiz, lekin uni hech kim tayyorlamayapti (oqim uzilib qolgan) — jim qolmaymiz
        print(f"[chat] javobsiz qolgan savol: user={uid} msg={m['id']}")
        try:
            tasks.notify(uid, "⚠️ Bu savolga javob tayyorlash uzilib qoldi. Iltimos, savolni qayta yuboring.", kind="error")
        except Exception as e:
            print("[chat] xabar yozilmadi:", repr(e)[:200])
        return False
    return True


@api("boss", "head")
def chat_get(c):
    busy = _is_busy(c["user"]["id"])     # avval holat (kerak bo'lsa «uzilib qoldi» xabarini yozadi), keyin xabarlar
    rows = db.q("SELECT * FROM messages WHERE user_id=? AND archived=0 ORDER BY id DESC LIMIT 200", (c["user"]["id"],))[::-1]
    if rows:
        db.seen_set(c["user"]["id"], "chat", rows[-1]["id"])     # chat ochiq — o'qildi
    return {"messages": [agent.msg_view(m) for m in rows], "busy": busy}


@api("boss", "head")
def chat_post(c):
    u = c["user"]
    text = str(c["data"].get("text", ""))
    fids = [int(x) for x in c["data"].get("file_ids", []) or []]
    if not text.strip() and not fids:
        raise ApiError("Xabar bo'sh")
    if config.MOCK_LLM and not os.environ.get("CHAT_ASYNC"):
        return {"message": agent.chat_turn(u, text, fids)}
    if _is_busy(u["id"]):
        raise ApiError("Oldingi savolga javob hali tayyorlanmoqda — bir oz kuting", 409)
    # Chuqur tahlil bir necha daqiqa olishi mumkin, tarmoq (Cloudflare) esa uzoq so'rovni uzadi —
    # shuning uchun javob fonda tayyorlanadi, sahifa uni o'zi so'rab oladi.
    _busy[u["id"]] = time.time()

    def work():
        try:
            agent.chat_turn(u, text, fids)
        except BaseException as e:
            import traceback; traceback.print_exc()
            for attempt in range(3):          # xato haqida albatta xabar qoldiramiz
                try:
                    tasks.notify(u["id"], f"⚠️ Javob tayyorlashda xatolik: {str(e)[:200]}. Savolni qayta yuboring.", kind="error")
                    break
                except Exception as e2:
                    print("[chat] xato xabari yozilmadi:", repr(e2)[:200]); time.sleep(2)
        finally:
            _busy.pop(u["id"], None)
    th = threading.Thread(target=work, daemon=True)
    _workers[u["id"]] = th
    th.start()
    return {"pending": True}


@api("boss", "head")
def chat_clear(c):
    db.run("UPDATE messages SET archived=1 WHERE user_id=?", (c["user"]["id"],))
    return {"ok": True}


@api("boss")
def report_daily(c):
    """Kunlik hisobotni hozir (qo'lda) olish."""
    mid = reports.send(c["user"])
    return {"message": agent.msg_view(db.one("SELECT * FROM messages WHERE id=?", (mid,)))}


# ---------------- guruhlar ----------------
@api("boss", "head")
def groups_list(c):
    return {"can_manage": c["user"]["role"] == "boss", "groups": group.my_groups(c["user"])}


@api("boss")
def groups_create(c):
    return {"group": group.create(c["user"], str(c["data"].get("name", "")))}


@api("boss", "head")
def group_get(c):
    return group.state(c["user"], int(c["path"]["id"]))


@api("boss", "head")
def group_post(c):
    return {"message": group.post(c["user"], int(c["path"]["id"]), str(c["data"].get("text", "")),
                                  [int(x) for x in c["data"].get("file_ids", []) or []])}


@api("boss")
def group_update(c):
    gid = int(c["path"]["id"])
    if not group.get(gid):
        raise ApiError("Guruh topilmadi", 404)
    group.rename(gid, str(c["data"].get("name", "")))
    return {"ok": True}


@api("boss")
def group_delete(c):
    group.delete(int(c["path"]["id"]))
    return {"ok": True}


@api("boss")
def group_members(c):
    gid = int(c["path"]["id"])
    if not group.get(gid):
        raise ApiError("Guruh topilmadi", 404)
    return {"members": group.set_members(gid, c["data"].get("user_ids", []) or [])}


# ---------------- admin: xotira nazorati ----------------
@api("admin")
def admin_memory(c):
    q, kind = c["query"].get("q", "").strip(), c["query"].get("kind", "").strip()
    kinds = [kind] if kind in ("doc", "task", "fact") else ["doc", "task", "fact"]   # shaxsiy suhbatlar kirmaydi
    results = []
    if q:
        results = [{"id": r["id"], "kind": r["kind"], "title": r["title"], "department": r["department"], "text": r["text"],
                    "created": clock.fmt_local(r["created_at"]), "score": r["score"]}
                   for r in memory.search({"id": -1, "role": "admin", "department": ""}, q, k=20, kinds=kinds)]
    facts = [{"id": f["id"], "text": f["text"], "scope": f["scope"], "department": f["department"],
              "user_name": f["user_name"] or "", "created": clock.fmt_local(f["created_at"])}
             for f in db.q("SELECT f.*, u.name user_name FROM facts f LEFT JOIN users u ON u.id=f.created_by ORDER BY f.id DESC LIMIT 500")]
    return {"stats": memory.stats(), "facts": facts, "results": results}


@api("admin")
def admin_fact_delete(c):
    return {"ok": memory.forget_fact(c["user"], int(c["path"]["id"]))}


# ---------------- vazifalar ----------------
@api("boss", "head", "admin")
def tasks_get(c):
    u, qp = c["user"], c["query"]
    if u["role"] == "head":
        return {"tasks": tasks.list_tasks(assignee_id=u["id"], status=qp.get("status"), limit=200)}
    return {"tasks": tasks.list_tasks(assignee_id=int(qp["assignee_id"]) if qp.get("assignee_id") else None,
                                      department=qp.get("department"), status=qp.get("status"),
                                      period=qp.get("period"), limit=300)}


@api("boss")
def tasks_post(c):
    d = c["data"]
    return {"task": tasks.create(c["user"], int(d.get("assignee_id", 0)), str(d.get("title", "")), str(d.get("description", "")),
                                 deadline_hours=d.get("deadline_hours"), deadline_at=d.get("deadline_at"),
                                 until_end_of_day=bool(d.get("until_end_of_day")), file_ids=d.get("file_ids") or [])}


@api("head")
def task_answer(c):
    d = c["data"]
    return {"task": tasks.answer(c["user"], int(c["path"]["id"]), str(d.get("text", "")), [int(x) for x in d.get("file_ids", []) or []])}


@api("head")
def task_draft(c):
    t = tasks.get(int(c["path"]["id"]))
    if not t or t["assignee_id"] != c["user"]["id"]:
        raise ApiError("Topilmadi", 404)
    return {"draft": agent.draft_answer(c["user"], t)}


@api("boss")
def task_decision(c):
    return {"task": tasks.decision(c["user"], int(c["path"]["id"]), str(c["data"].get("action", "")), str(c["data"].get("comment", "")))}


@api("boss", "admin")
def dashboard(c):
    period = c["query"].get("period", "month")
    tasks.mark_overdue()
    alerts = [tasks.view(t) for t in db.q(
        "SELECT * FROM tasks WHERE status='overdue' OR (status='incomplete') ORDER BY deadline_at DESC LIMIT 100")]
    heads = []
    for s in tasks.all_stats(period):
        cur = [tasks.view(t) for t in db.q(
            "SELECT * FROM tasks WHERE assignee_id=? AND status<>'cancelled' ORDER BY id DESC LIMIT 6", (s["user_id"],))]
        heads.append({**s, "recent": cur})
    feed = [tasks.view(t) for t in db.q("SELECT * FROM tasks WHERE status IN ('done','late') ORDER BY answered_at DESC LIMIT 30")]
    waiting = [tasks.view(t) for t in db.q("SELECT * FROM tasks WHERE status='open' ORDER BY deadline_at LIMIT 100")]
    tot = {k: sum(h[k] for h in heads) for k in ("given", "done", "late", "incomplete", "overdue", "open", "failed", "finished", "in_progress", "closed")}
    tot["pct_done"] = round(100 * tot["finished"] / tot["closed"]) if tot["closed"] else 0
    # oxirgi 14 kun: kuniga nechta berildi / bajarildi / bajarilmadi
    from datetime import timedelta
    day0 = clock.local_now().replace(hour=0, minute=0, second=0, microsecond=0)
    trend = []
    for i in range(13, -1, -1):
        d = day0 - timedelta(days=i)
        a, b = clock.to_utc_str(d), clock.to_utc_str(d + timedelta(days=1))
        trend.append({
            "day": d.strftime("%d.%m"), "weekday": d.weekday(),
            "given": db.one("SELECT COUNT(*) n FROM tasks WHERE created_at>=? AND created_at<? AND status<>'cancelled'", (a, b))["n"],
            "finished": db.one("SELECT COUNT(*) n FROM tasks WHERE answered_at>=? AND answered_at<? AND status IN ('done','late')", (a, b))["n"],
            "failed": db.one("SELECT COUNT(*) n FROM tasks WHERE deadline_at>=? AND deadline_at<? AND status='overdue'", (a, b))["n"]})
    asking = [t for t in (tasks.view(x) for x in db.q(
        "SELECT * FROM tasks WHERE status IN ('open','incomplete','overdue') AND id IN (SELECT task_id FROM task_notes) ORDER BY id DESC LIMIT 50"))
        if t["asking"]]
    return {"heads": heads, "alerts": alerts, "feed": feed, "waiting": waiting, "total": tot, "trend": trend, "asking": asking,
            "period": clock.period_range(period)[2]}


@api("boss", "admin", "head")
def profile(c):
    uid = int(c["path"]["id"])
    u = c["user"]
    if u["role"] == "head" and uid != u["id"]:
        raise ApiError("Ruxsat yo'q", 403)
    h = db.one("SELECT * FROM users WHERE id=?", (uid,))
    if not h:
        raise ApiError("Topilmadi", 404)
    period = c["query"].get("period", "month")
    months = []
    n = clock.local_now()
    y, m = n.year, n.month
    for _ in range(6):
        key = f"{y}-{m:02d}"
        months.append({"month": key, **tasks.stats_for(uid, key)})
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return {"user": auth.public(h), "stats": tasks.stats_for(uid, period), "months": months[::-1],
            "tasks": tasks.list_tasks(assignee_id=uid, period=period, limit=300)}


@api()
def poll(c):
    u = c["user"]
    out = {"last_message_id": (db.one("SELECT MAX(id) m FROM messages WHERE user_id=? AND archived=0", (u["id"],)) or {}).get("m") or 0}
    if u["role"] != "admin":
        gs = group.my_groups(u)
        out["group_member"] = u["role"] == "boss" or bool(gs)
        out["group_last_id"] = group.last_id_for(u)
        out["groups_unread"] = sum(g["unread"] for g in gs)
        # AI chatidagi o'qilmagan xabarlar: vazifa natijasi, rahbar xabari, savol, hisobot, javob
        seen = db.seen_get(u["id"], "chat")
        if seen is None:
            seen = out["last_message_id"]; db.seen_set(u["id"], "chat", seen)
        out["chat_unread"] = db.one("SELECT COUNT(*) n FROM messages WHERE user_id=? AND archived=0 AND role='assistant' AND id>?", (u["id"], seen))["n"]
    if u["role"] == "head":
        out["open"] = db.one("SELECT COUNT(*) n FROM tasks WHERE assignee_id=? AND status IN ('open','overdue','incomplete')", (u["id"],))["n"]
    else:
        out["alerts"] = db.one("SELECT COUNT(*) n FROM tasks WHERE status IN ('overdue','incomplete')")["n"]
    return out


# ---------------- integratsiyalar ----------------
@api("boss", "head", "admin")
def sources_get(c):
    return {"sources": [sources.public(s) for s in sources.visible(c["user"])],
            "departments": sorted({h["department"] for h in tasks.heads() if h["department"]})}


@api("boss", "head", "admin")
def sources_post(c):
    u, d = c["user"], c["data"]
    # manba shaxsiy: faqat ulagan odam ko'radi; "department" faqat yorliq
    dept = u["department"] if u["role"] == "head" else ("Rahbariyat" if u["role"] == "boss" else "Administrator")
    kind = str(d.get("kind", ""))
    name = str(d.get("name", "")).strip()
    cfg = {}
    if kind == "gsheet":
        cfg = {"url": str(d.get("url", "")).strip()}
        if "docs.google.com/spreadsheets" not in cfg["url"]:
            raise ApiError("Google Sheets havolasini kiriting")
    elif kind == "api":
        cfg = {"url": str(d.get("url", "")).strip(), "header_name": str(d.get("header_name", "")).strip(),
               "header_value": str(d.get("header_value", "")).strip()}
        if not cfg["url"].startswith(("http://", "https://")):
            raise ApiError("API manzili http(s):// bilan boshlanishi kerak")
    elif kind == "erp":
        base = erp.norm_base(str(d.get("base_url", "")))
        lg, pw = str(d.get("login", "")).strip(), str(d.get("password", ""))
        take_all = bool(d.get("all"))
        paths = [str(x) for x in (d.get("paths") or [])]
        if not lg or not pw or not (paths or take_all):
            raise ApiError("ERP login, parol va kamida bitta ro'yxat tanlang")
        spec = erp.load_spec(base)
        recipe = erp.login_recipe(spec, base)
        erp.login(base, recipe, lg, pw)                     # noto'g'ri parol bo'lsa shu yerda to'xtaydi
        eps = [e for e in erp.endpoints(spec) if take_all or e["path"] in set(paths)]
        if not eps:
            raise ApiError("Tanlangan ro'yxatlar ERP API'da topilmadi")
        cfg = {"base_url": base, "login": lg, "password": vault.enc(pw), "recipe": recipe, "endpoints": eps}
        name = name or "ERP"
    elif kind == "file":
        if not c["uploads"]:
            raise ApiError("Fayl tanlang")
        f = _save_upload(u, *c["uploads"][0])
        cfg = {"file_id": f["id"]}
        name = name or f["name"]
    else:
        raise ApiError("Manba turi noto'g'ri")
    if db.one("SELECT COUNT(*) n FROM sources WHERE owner_id=?", (u["id"],))["n"] >= 30:
        raise ApiError("30 tadan ko'p manba ulab bo'lmaydi")
    sid = db.run("INSERT INTO sources(department,owner_id,kind,name,config,created_at) VALUES(?,?,?,?,?,?)",
                 (dept, u["id"], kind, name or kind, json.dumps(cfg), db.now()))
    if kind == "erp" and not config.MOCK_LLM:
        # ko'p ro'yxatli ERP bir necha daqiqa olishi mumkin — fonda yuklanadi, sahifa holatni o'zi yangilab turadi
        db.run("UPDATE sources SET status='syncing' WHERE id=?", (sid,))
        threading.Thread(target=sources.sync, args=(sid,), daemon=True).start()
        return {"source": sources.public(db.one("SELECT * FROM sources WHERE id=?", (sid,)))}
    return {"source": sources.public(sources.sync(sid))}


@api("boss", "head", "admin")
def erp_discover(c):
    """ERP manzili + login + parolni tekshiradi va ulasa bo'ladigan ro'yxatlarni qaytaradi (hech narsa saqlanmaydi)."""
    d = c["data"]
    base = erp.norm_base(str(d.get("base_url", "")))
    lg, pw = str(d.get("login", "")).strip(), str(d.get("password", ""))
    if not lg or not pw:
        raise ApiError("Login va parolni kiriting")
    spec = erp.load_spec(base)
    erp.login(base, erp.login_recipe(spec, base), lg, pw)
    eps = erp.endpoints(spec)
    return {"base_url": base, "title": (spec.get("info") or {}).get("title", ""),
            "endpoints": [{"path": e["path"], "label": e["label"], "tag": e["tag"]} for e in eps]}


def _own_source(c):
    s = db.one("SELECT * FROM sources WHERE id=?", (int(c["path"]["id"]),))
    if not s or (c["user"]["role"] != "admin" and s["owner_id"] != c["user"]["id"]):
        raise ApiError("Topilmadi", 404)
    return s


@api("boss", "head", "admin")
def source_sync(c):
    src = _own_source(c)
    if src["kind"] == "erp" and not config.MOCK_LLM:
        if src["id"] not in sources._running:
            db.run("UPDATE sources SET status='syncing' WHERE id=?", (src["id"],))
            threading.Thread(target=sources.sync, args=(src["id"],), daemon=True).start()
        return {"source": sources.public(db.one("SELECT * FROM sources WHERE id=?", (src["id"],)))}
    return {"source": sources.public(sources.sync(src["id"]))}


@api("boss", "head", "admin")
def source_delete(c):
    sources.delete(_own_source(c)["id"])
    return {"ok": True}


@api("boss", "head")
def facts_get(c):
    return {"facts": [{"id": f["id"], "text": f["text"], "scope": f["scope"], "department": f["department"]}
                      for f in memory.facts_for(c["user"], 300)]}


@api("boss", "head")
def fact_delete(c):
    return {"ok": memory.forget_fact(c["user"], int(c["path"]["id"]))}


# ---------------- fon ishlari ----------------
def _sync_sources():
    for s in db.q("SELECT id, kind, config, last_sync, status FROM sources WHERE kind IN ('gsheet','api','erp')"):
        try:
            if s["kind"] == "erp":
                if s["id"] in sources._running:
                    continue
                n = len((db.jload(s["config"], {}) or {}).get("endpoints", []))
                # «yuklanmoqda»da qolib ketgan manba (server qayta ishga tushgan) — shu yerda davom ettiriladi
                if s["status"] != "syncing" and n > 30 and sources._age(s["last_sync"]) < 600:
                    continue
            sources.sync(s["id"])
        except Exception as e:
            print("[manba] xato:", s["id"], repr(e)[:200])


_sync_thread = None


def _background():
    global _sync_thread
    last_sync = 0.0
    while True:
        try:
            tasks.mark_overdue()
            reports.tick()
            every = max(int(db.setting("source_sync_minutes", "15") or 15), 1) * 60
            if time.time() - last_sync > every:
                last_sync = time.time()
                if not (_sync_thread and _sync_thread.is_alive()):      # manbalar alohida oqimda: uzoq yuklanish muddat nazoratini to'xtatmaydi
                    _sync_thread = threading.Thread(target=_sync_sources, daemon=True)
                    _sync_thread.start()
        except Exception as e:
            print("[fon] xato:", repr(e)[:200])
        time.sleep(30)


async def health(request):
    return JSONResponse({"ok": True, "service": "task-manager-api"})


@contextlib.asynccontextmanager
def _unanswered():
    """Server qayta ishga tushganda javobi uzilib qolgan savollar: egasiga xabar beriladi (aks holda chat jim qolib ketadi)."""
    for u in db.q("SELECT id FROM users WHERE role IN ('boss','head')"):
        m = db.one("SELECT role, created_at FROM messages WHERE user_id=? AND archived=0 ORDER BY id DESC LIMIT 1", (u["id"],))
        if m and m["role"] == "user" and sources._age(m["created_at"]) < 6 * 3600:
            tasks.notify(u["id"], "⚠️ Tizim yangilanayotgan paytda oxirgi xabaringizga javob uzilib qoldi. Iltimos, uni qayta yuboring.", kind="error")


async def lifespan(app):
    db.init()
    auth.ensure_admin()
    sources.migrate_private()
    _fix_keys()
    try:
        _unanswered()
    except Exception as e:
        print("[start] javobsiz xabarlar:", repr(e)[:200])
    memory.start_worker()
    threading.Thread(target=_background, daemon=True).start()
    yield


routes = [
    Route("/api/login", login, methods=["POST"]),
    Route("/api/me", me, methods=["GET"]), Route("/api/me", me_update, methods=["PUT"]),
    Route("/api/logout", logout, methods=["POST"]),
    Route("/api/users", users_list, methods=["GET"]), Route("/api/users", users_create, methods=["POST"]),
    Route("/api/users/{id:int}", users_update, methods=["PUT"]),
    Route("/api/departments", departments_get, methods=["GET"]), Route("/api/departments", departments_post, methods=["POST"]),
    Route("/api/departments/delete", departments_delete, methods=["POST"]),
    Route("/api/settings", settings_get, methods=["GET"]), Route("/api/settings", settings_put, methods=["PUT"]),
    Route("/api/memory/reindex", memory_reindex, methods=["POST"]),
    Route("/api/upload", upload, methods=["POST"]), Route("/api/files/{id:int}", file_get),
    Route("/api/transcribe", transcribe, methods=["POST"]),
    Route("/api/chat", chat_get, methods=["GET"]), Route("/api/chat", chat_post, methods=["POST"]),
    Route("/api/chat/clear", chat_clear, methods=["POST"]),
    Route("/api/report/daily", report_daily, methods=["POST"]),
    Route("/api/groups", groups_list, methods=["GET"]), Route("/api/groups", groups_create, methods=["POST"]),
    Route("/api/groups/{id:int}", group_get, methods=["GET"]), Route("/api/groups/{id:int}", group_post, methods=["POST"]),
    Route("/api/groups/{id:int}", group_update, methods=["PUT"]), Route("/api/groups/{id:int}", group_delete, methods=["DELETE"]),
    Route("/api/groups/{id:int}/members", group_members, methods=["PUT"]),
    Route("/api/admin/memory", admin_memory), Route("/api/admin/facts/{id:int}", admin_fact_delete, methods=["DELETE"]),
    Route("/api/tasks", tasks_get, methods=["GET"]), Route("/api/tasks", tasks_post, methods=["POST"]),
    Route("/api/tasks/{id:int}/answer", task_answer, methods=["POST"]),
    Route("/api/tasks/{id:int}/draft", task_draft, methods=["POST"]),
    Route("/api/tasks/{id:int}/decision", task_decision, methods=["POST"]),
    Route("/api/dashboard", dashboard), Route("/api/profile/{id:int}", profile), Route("/api/poll", poll),
    Route("/api/sources", sources_get, methods=["GET"]), Route("/api/sources", sources_post, methods=["POST"]),
    Route("/api/sources/erp/discover", erp_discover, methods=["POST"]),
    Route("/api/sources/{id:int}/sync", source_sync, methods=["POST"]),
    Route("/api/sources/{id:int}", source_delete, methods=["DELETE"]),
    Route("/api/facts", facts_get), Route("/api/facts/{id:int}", fact_delete, methods=["DELETE"]),
    Route("/", health), Route("/api/health", health),
]

_cors = [Middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])]
try:   # FastAPI o'rnatilgan bo'lsa — FastAPI ilovasi (FastAPI Starlette ustiga qurilgan, yo'nalishlar bir xil)
    from fastapi import FastAPI
    app = FastAPI(title="Task Manager AI", routes=routes, lifespan=lifespan, middleware=_cors,
                  docs_url=None, redoc_url=None, openapi_url=None)
except ImportError:
    app = Starlette(routes=routes, lifespan=lifespan, middleware=_cors)
