"""Guruhlar: rahbar guruh yaratadi va unga bo'lim boshliqlarini qo'shadi. Odamlar o'zaro yozishadi;
AI faqat ikki ishni qiladi: rahbar xabaridan vazifani ajratadi, bo'lim boshlig'i xabarini uning ochiq vazifasiga javob sifatida qabul qiladi.
Administrator guruhlarda ko'rinmaydi va qatnashmaydi."""
import json
import threading
import time

from . import agent, clock, config, db, llm, tasks


def get(gid: int):
    return db.one("SELECT * FROM groups WHERE id=?", (gid,))


def member_ids(gid: int):
    return {r["user_id"] for r in db.q("SELECT user_id FROM group_users WHERE group_id=?", (gid,))}


def is_member(user: dict, gid: int) -> bool:
    return user["role"] == "boss" or user["id"] in member_ids(gid)


def members(gid: int):
    out = db.q("SELECT id,name,department,role FROM users WHERE role='boss' AND active=1 ORDER BY id")
    out += db.q("SELECT u.id,u.name,u.department,u.role FROM group_users g JOIN users u ON u.id=g.user_id "
                "WHERE g.group_id=? AND u.active=1 AND u.role='head' ORDER BY u.department, u.name", (gid,))
    return out


def create(boss: dict, name: str) -> dict:
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Guruh nomini kiriting")
    gid = db.run("INSERT INTO groups(name,created_by,created_at) VALUES(?,?,?)", (name, boss["id"], db.now()))
    return summary(get(gid), boss)


def rename(gid: int, name: str):
    name = (name or "").strip()[:80]
    if not name:
        raise ValueError("Guruh nomini kiriting")
    db.run("UPDATE groups SET name=? WHERE id=?", (name, gid))


def delete(gid: int):
    db.run("DELETE FROM group_msgs WHERE group_id=?", (gid,))
    db.run("DELETE FROM group_users WHERE group_id=?", (gid,))
    db.run("DELETE FROM groups WHERE id=?", (gid,))


def set_members(gid: int, ids):
    valid = {h["id"] for h in tasks.heads()}
    db.run("DELETE FROM group_users WHERE group_id=?", (gid,))
    for i in {int(x) for x in ids} & valid:
        db.run("INSERT INTO group_users(group_id,user_id,added_at) VALUES(?,?,?)", (gid, i, db.now()))
    return members(gid)


def summary(g: dict, me: dict) -> dict:
    last = db.one("SELECT m.*, u.name uname FROM group_msgs m LEFT JOIN users u ON u.id=m.user_id "
                  "WHERE m.group_id=? ORDER BY m.id DESC LIMIT 1", (g["id"],))
    return {"id": g["id"], "name": g["name"], "members_count": len(members(g["id"])),
            "unread": unread(me, g["id"]),
            "last_id": last["id"] if last else 0,
            "last_name": ("Siz" if last and last["user_id"] == me["id"] else (last["uname"] or "AI")) if last else "",
            "last_text": (last["content"] or "Fayl yuborildi").replace("**", "")[:160] if last else "",
            "last_at": clock.fmt_local(last["created_at"]) if last else ""}


def unread(me: dict, gid: int) -> int:
    """Shu guruhda men hali ko'rmagan, boshqalar (yoki AI) yozgan xabarlar soni."""
    seen = db.seen_get(me["id"], f"g{gid}")
    if seen is None:                       # birinchi marta: eski xabarlar «yangi» bo'lib chiqmasin
        seen = (db.one("SELECT MAX(id) m FROM group_msgs WHERE group_id=?", (gid,)) or {}).get("m") or 0
        db.seen_set(me["id"], f"g{gid}", seen)
    return db.one("SELECT COUNT(*) n FROM group_msgs WHERE group_id=? AND id>? AND (user_id IS NULL OR user_id<>?)", (gid, seen, me["id"]))["n"]


def mark_read(me: dict, gid: int):
    db.seen_set(me["id"], f"g{gid}", (db.one("SELECT MAX(id) m FROM group_msgs WHERE group_id=?", (gid,)) or {}).get("m") or 0)


def my_groups(me: dict):
    if me["role"] == "boss":
        rows = db.q("SELECT * FROM groups ORDER BY id")
    else:
        rows = db.q("SELECT g.* FROM groups g JOIN group_users m ON m.group_id=g.id WHERE m.user_id=? ORDER BY g.id", (me["id"],))
    return [summary(g, me) for g in rows]


def view(m: dict, me: dict) -> dict:
    meta = db.jload(m["meta"], {}) or {}
    u = db.one("SELECT name,department,role FROM users WHERE id=?", (m["user_id"],)) if m["user_id"] else None
    files = [f for f in (db.one("SELECT id,name,mime FROM files WHERE id=?", (x,)) for x in meta.get("file_ids", [])) if f]
    cards = [tasks.view(t) for t in (tasks.get(i) for i in meta.get("task_ids", [])) if t]
    return {"id": m["id"], "user_id": m["user_id"], "name": u["name"] if u else "AI",
            "department": (u["department"] if u else "") or "", "role": (u["role"] if u else "ai"),
            "content": m["content"], "at": clock.fmt_local(m["created_at"]), "mine": bool(u) and m["user_id"] == me["id"],
            "files": files, "tasks": cards}


_ai_busy = {}   # guruh id -> AI ishlay boshlagan vaqt


def ai_busy(gid: int) -> bool:
    t = _ai_busy.get(gid)
    return bool(t) and time.time() - t < 300


def state(me: dict, gid: int) -> dict:
    g = get(gid)
    if not g:
        raise ValueError("Guruh topilmadi")
    mem = is_member(me, gid)
    msgs = []
    if mem:
        msgs = [view(m, me) for m in db.q("SELECT * FROM group_msgs WHERE group_id=? ORDER BY id DESC LIMIT 200", (gid,))[::-1]]
        mark_read(me, gid)                 # guruh ochilgan — o'qildi
    return {"group": {"id": g["id"], "name": g["name"]} if mem else None, "member": mem, "can_manage": me["role"] == "boss",
            "members": members(gid) if mem else [], "candidates": tasks.heads() if me["role"] == "boss" else [], "messages": msgs,
            "ai_busy": mem and ai_busy(gid)}


def last_id_for(me: dict) -> int:
    if me["role"] == "boss":
        r = db.one("SELECT MAX(id) m FROM group_msgs")
    else:
        r = db.one("SELECT MAX(m.id) m FROM group_msgs m JOIN group_users g ON g.group_id=m.group_id WHERE g.user_id=?", (me["id"],))
    return (r or {}).get("m") or 0


def _ai_say(gid: int, text: str, task_ids=None):
    db.run("INSERT INTO group_msgs(group_id,user_id,content,meta,created_at) VALUES(?,?,?,?,?)",
           (gid, None, text, json.dumps({"task_ids": task_ids or []}), db.now()))


MATCH_TOOL = {
    "name": "match",
    "description": "Guruhdagi xabar xodimning ochiq vazifalaridan biriga javobmi — aniqlaydi.",
    "input_schema": {"type": "object", "properties": {
        "is_answer": {"type": "boolean", "description": "true — xabar ochiq vazifalardan biriga javob/hisobot/dalil"},
        "task_id": {"type": "integer", "description": "Qaysi vazifaga (id). Javob bo'lmasa 0."}},
        "required": ["is_answer", "task_id"]},
}


def _ai_boss(gid: int, boss: dict, text: str):
    """Rahbar xabari biror bo'lim boshlig'iga topshiriq bo'lsa — vazifa yaratadi."""
    hs = tasks.heads()
    if not hs or len(text.strip()) < 8:
        return
    ids = member_ids(gid)
    system = ("Rahbar guruhga xabar yozdi. BO'LIM BOSHLIQLARI:\n" + "\n".join(
        f"- id={h['id']}: {h['name']} ({h['department']})" + (" [guruhda]" if h["id"] in ids else "") for h in hs) +
        f"\n\nHozir: {clock.local_now().strftime('%Y-%m-%d %H:%M')}. Agar xabar biror bo'lim boshlig'iga (ismi, familiyasi yoki bo'limi bilan) "
        "topshiriq, ish yoki savol bo'lsa — create_task chaqir (bir necha kishiga bo'lsa har biriga alohida; «hammaga» desa [guruhda] "
        "belgili hamma kishiga). description — rahbarning o'z so'zlari. Muddat: rahbar aytgan bo'lsa o'sha; aytmagan bo'lsa qisqa "
        f"aniq savol uchun deadline_hours={db.setting('short_deadline_hours')}, kattaroq ish uchun until_end_of_day=true. "
        "Agar xabar hech kimga topshiriq bo'lmasa (salom, umumiy gap, e'lon) — hech qanday tool chaqirma, faqat YOQ deb yoz.")
    tool = [t for t in agent._tools(boss) if t.get("name") == "create_task"]
    created = []
    try:
        llm.run_agent(system, [{"role": "user", "content": text}], tool, agent._execute(boss, created),
                      model="fast", user_id=boss["id"], max_steps=6, max_tokens=1024)
    except Exception as e:
        print("[guruh] vazifa ajratish xatosi:", repr(e)[:200])
        return
    for t in created:
        _ai_say(gid, f"📌 **{t['assignee']}** ga vazifa berildi — muddat {t['deadline']}.", [t["id"]])


def _ai_head(gid: int, user: dict, text: str, file_ids):
    """Bo'lim boshlig'i xabari uning ochiq vazifasiga javob bo'lsa — topshiriq sifatida qabul qiladi va tekshiradi."""
    ot = tasks.open_for(user["id"])
    if not ot or (len(text.strip()) < 3 and not file_ids):
        return
    system = ("Bo'lim boshlig'i guruhga xabar yozdi. Uning ochiq vazifalari ro'yxati beriladi. Xabar shu vazifalardan biriga "
              "JAVOB, HISOBOT yoki DALIL bo'lsa is_answer=true va task_id'ni ko'rsat. Oddiy gap, savol, «xo'p», «qilyapman» kabi "
              "mazmunsiz xabar — is_answer=false. Qaysi vazifaga ekani aniq bo'lmasa — is_answer=false.")
    content = ("OCHIQ VAZIFALAR:\n" + "\n".join(f"#{t['id']}: {t['title']} — {t['description'][:300]}" for t in ot) +
               f"\n\nBIRIKTIRILGAN FAYLLAR: {len(file_ids or [])} ta\n\nXABAR: {text}")
    try:
        v = llm.forced_tool(system, content, MATCH_TOOL, model="fast", user_id=user["id"])
    except Exception as e:
        print("[guruh] javob aniqlash xatosi:", repr(e)[:200])
        return
    tid = int(v.get("task_id") or 0)
    if not v.get("is_answer") or tid not in {t["id"] for t in ot}:
        return
    try:
        t = tasks.answer(user, tid, text, file_ids)
    except Exception as e:
        print("[guruh] javob topshirish xatosi:", repr(e)[:200])
        return
    if t["status"] == "incomplete":
        _ai_say(gid, f"🟡 **{user['name']}** — «{t['title']}» javobi **to'liq emas**: {t['ai_comment']}", [t["id"]])
    else:
        _ai_say(gid, f"🟢 **{user['name']}** — «{t['title']}» vazifasi qabul qilindi" + (" (muddatdan kech)." if t["status"] == "late" else "."), [t["id"]])


def post(user: dict, gid: int, text: str, file_ids=None) -> dict:
    if not get(gid):
        raise ValueError("Guruh topilmadi")
    if not is_member(user, gid):
        raise ValueError("Siz guruh a'zosi emassiz")
    text, file_ids = (text or "").strip(), file_ids or []
    if not text and not file_ids:
        raise ValueError("Xabar bo'sh")
    mid = db.run("INSERT INTO group_msgs(group_id,user_id,content,meta,created_at) VALUES(?,?,?,?,?)",
                 (gid, user["id"], text, json.dumps({"file_ids": file_ids}), db.now()))
    inner = (lambda: _ai_boss(gid, user, text)) if user["role"] == "boss" else (lambda: _ai_head(gid, user, text, file_ids))

    def job():
        _ai_busy[gid] = time.time()          # guruhda «AI ko'rib chiqmoqda…» ko'rinib turadi
        try:
            inner()
        finally:
            _ai_busy.pop(gid, None)
    if config.MOCK_LLM:
        job()
    else:   # AI qismi fonda: xabar darhol ko'rinadi, AI qatori bir necha soniyada qo'shiladi
        _ai_busy[gid] = time.time()
        threading.Thread(target=job, daemon=True).start()
    return view(db.one("SELECT * FROM group_msgs WHERE id=?", (mid,)), user)
