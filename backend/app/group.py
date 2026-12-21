"""Umumiy guruh chati: rahbar + u qo'shgan bo'lim boshliqlari. Odamlar o'zaro yozishadi;
AI faqat ikki ishni qiladi: rahbar xabaridan vazifani ajratadi, bo'lim boshlig'i xabarini uning ochiq vazifasiga javob sifatida qabul qiladi."""
import json
import threading

from . import agent, clock, config, db, llm, tasks


def member_ids():
    return {r["user_id"] for r in db.q("SELECT user_id FROM group_members")}


def is_member(user: dict) -> bool:
    return user["role"] == "boss" or user["id"] in member_ids()


def members():
    out = db.q("SELECT id,name,department,role FROM users WHERE role='boss' AND active=1 ORDER BY id")
    out += db.q("SELECT u.id,u.name,u.department,u.role FROM group_members g JOIN users u ON u.id=g.user_id "
                "WHERE u.active=1 AND u.role='head' ORDER BY u.department, u.name")
    return out


def set_members(ids):
    valid = {h["id"] for h in tasks.heads()}
    db.run("DELETE FROM group_members")
    for i in {int(x) for x in ids} & valid:
        db.run("INSERT INTO group_members(user_id,added_at) VALUES(?,?)", (i, db.now()))
    return members()


def view(m: dict, me: dict) -> dict:
    meta = db.jload(m["meta"], {}) or {}
    u = db.one("SELECT name,department,role FROM users WHERE id=?", (m["user_id"],)) if m["user_id"] else None
    files = [f for f in (db.one("SELECT id,name,mime FROM files WHERE id=?", (x,)) for x in meta.get("file_ids", [])) if f]
    cards = [tasks.view(t) for t in (tasks.get(i) for i in meta.get("task_ids", [])) if t]
    return {"id": m["id"], "user_id": m["user_id"], "name": u["name"] if u else "AI",
            "department": (u["department"] if u else "") or "", "role": (u["role"] if u else "ai"),
            "content": m["content"], "at": clock.fmt_local(m["created_at"]), "mine": bool(u) and m["user_id"] == me["id"],
            "files": files, "tasks": cards}


def state(me: dict) -> dict:
    mem = is_member(me)
    msgs = []
    if mem:
        msgs = [view(m, me) for m in db.q("SELECT * FROM group_messages ORDER BY id DESC LIMIT 200")[::-1]]
    return {"member": mem, "can_manage": me["role"] == "boss", "members": members() if mem else [],
            "candidates": tasks.heads() if me["role"] == "boss" else [], "messages": msgs}


def last_id() -> int:
    return (db.one("SELECT MAX(id) m FROM group_messages") or {}).get("m") or 0


def _ai_say(text: str, task_ids=None):
    db.run("INSERT INTO group_messages(user_id,content,meta,created_at) VALUES(?,?,?,?)",
           (None, text, json.dumps({"task_ids": task_ids or []}), db.now()))


MATCH_TOOL = {
    "name": "match",
    "description": "Guruhdagi xabar xodimning ochiq vazifalaridan biriga javobmi — aniqlaydi.",
    "input_schema": {"type": "object", "properties": {
        "is_answer": {"type": "boolean", "description": "true — xabar ochiq vazifalardan biriga javob/hisobot/dalil"},
        "task_id": {"type": "integer", "description": "Qaysi vazifaga (id). Javob bo'lmasa 0."}},
        "required": ["is_answer", "task_id"]},
}


def _ai_boss(boss: dict, text: str):
    """Rahbar xabari biror bo'lim boshlig'iga topshiriq bo'lsa — vazifa yaratadi."""
    hs = tasks.heads()
    if not hs or len(text.strip()) < 8:
        return
    ids = member_ids()
    system = ("Rahbar umumiy guruhga xabar yozdi. BO'LIM BOSHLIQLARI:\n" + "\n".join(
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
                      model=db.setting("llm_fast_model"), user_id=boss["id"], max_steps=6, max_tokens=1024)
    except Exception as e:
        print("[guruh] vazifa ajratish xatosi:", repr(e)[:200])
        return
    for t in created:
        _ai_say(f"📌 **{t['assignee']}** ga vazifa berildi — muddat {t['deadline']}.", [t["id"]])


def _ai_head(user: dict, text: str, file_ids):
    """Bo'lim boshlig'i xabari uning ochiq vazifasiga javob bo'lsa — topshiriq sifatida qabul qiladi va tekshiradi."""
    ot = tasks.open_for(user["id"])
    if not ot or (len(text.strip()) < 3 and not file_ids):
        return
    system = ("Bo'lim boshlig'i umumiy guruhga xabar yozdi. Uning ochiq vazifalari ro'yxati beriladi. Xabar shu vazifalardan biriga "
              "JAVOB, HISOBOT yoki DALIL bo'lsa is_answer=true va task_id'ni ko'rsat. Oddiy gap, savol, «xo'p», «qilyapman» kabi "
              "mazmunsiz xabar — is_answer=false. Qaysi vazifaga ekani aniq bo'lmasa — is_answer=false.")
    content = ("OCHIQ VAZIFALAR:\n" + "\n".join(f"#{t['id']}: {t['title']} — {t['description'][:300]}" for t in ot) +
               f"\n\nBIRIKTIRILGAN FAYLLAR: {len(file_ids or [])} ta\n\nXABAR: {text}")
    try:
        v = llm.forced_tool(system, content, MATCH_TOOL, model=db.setting("llm_fast_model"), user_id=user["id"])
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
        _ai_say(f"🟡 **{user['name']}** — «{t['title']}» javobi **to'liq emas**: {t['ai_comment']}", [t["id"]])
    else:
        _ai_say(f"🟢 **{user['name']}** — «{t['title']}» vazifasi qabul qilindi" + (" (muddatdan kech)." if t["status"] == "late" else "."), [t["id"]])


def post(user: dict, text: str, file_ids=None) -> dict:
    if not is_member(user):
        raise ValueError("Siz guruh a'zosi emassiz")
    text, file_ids = (text or "").strip(), file_ids or []
    if not text and not file_ids:
        raise ValueError("Xabar bo'sh")
    mid = db.run("INSERT INTO group_messages(user_id,content,meta,created_at) VALUES(?,?,?,?)",
                 (user["id"], text, json.dumps({"file_ids": file_ids}), db.now()))
    job = (lambda: _ai_boss(user, text)) if user["role"] == "boss" else (lambda: _ai_head(user, text, file_ids))
    if config.MOCK_LLM:
        job()
    else:   # AI qismi fonda: xabar darhol ko'rinadi, AI qatori bir necha soniyada qo'shiladi
        threading.Thread(target=job, daemon=True).start()
    return view(db.one("SELECT * FROM group_messages WHERE id=?", (mid,)), user)
