"""Vazifa konveyeri: yaratish -> javob -> AI tekshiruvi -> rahbar oynasi; muddat nazorati; statistika."""
import base64
import json
from pathlib import Path

from . import clock, db, llm, memory, sources

# Uch guruh: yashil — bajarildi; sariq — jarayonda (muddat o'tmagan, javob kutilmoqda yoki to'liq emas); qizil — bajarilmadi.
COLOR = {"open": "yellow", "overdue": "red", "incomplete": "yellow", "done": "green", "late": "green", "cancelled": "muted"}
LABEL = {"open": "Jarayonda", "overdue": "Bajarilmadi", "incomplete": "To'liq emas", "done": "Bajarildi",
         "late": "Kechikib bajarildi", "cancelled": "Bekor qilingan"}


def event(task_id, user_id, ev, detail=""):
    db.run("INSERT INTO task_events(task_id,user_id,event,detail,created_at) VALUES(?,?,?,?,?)",
           (task_id, user_id, ev, detail, db.now()))


def notify(user_id: int, text: str, task_id=None, color="", kind="notify", extra=None):
    """Rahbar (yoki xodim) chatiga tizim xabari."""
    return db.run("INSERT INTO messages(user_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
                  (user_id, "assistant", text, json.dumps({"kind": kind, "task_id": task_id, "color": color, **(extra or {})}, ensure_ascii=False), db.now()))


def notes(task_id: int):
    """Vazifa bo'yicha yozishma: bo'lim boshlig'ining aniqlashtiruvchi savollari va rahbar javoblari."""
    names = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users")}
    return [{"id": n["id"], "role": n["role"], "name": names.get(n["user_id"], "?"), "text": n["text"], "at": clock.fmt_local(n["created_at"])}
            for n in db.q("SELECT * FROM task_notes WHERE task_id=? ORDER BY id", (task_id,))]


def awaiting_boss(task_id: int) -> bool:
    """Oxirgi yozuv bo'lim boshlig'ining savoli bo'lsa — rahbar javobi kutilmoqda (muddat nazorati to'xtab turadi)."""
    n = db.one("SELECT role FROM task_notes WHERE task_id=? ORDER BY id DESC LIMIT 1", (task_id,))
    return bool(n and n["role"] == "head")


def ask(user: dict, task_id: int, text: str) -> dict:
    """Bo'lim boshlig'i vazifani aniqlashtirish uchun rahbarga savol beradi. Bu javob emas: baholanmaydi, foizga ta'sir qilmaydi."""
    t = get(task_id)
    if not t or t["assignee_id"] != user["id"]:
        raise ValueError("Vazifa topilmadi")
    if t["status"] in ("cancelled", "done", "late"):
        raise ValueError("Bu vazifa yopilgan")
    text = (text or "").strip()
    if not text:
        raise ValueError("Savol bo'sh")
    db.run("INSERT INTO task_notes(task_id,user_id,role,text,created_at) VALUES(?,?,?,?,?)", (task_id, user["id"], "head", text, db.now()))
    event(task_id, user["id"], "question", text[:300])
    notify(t["creator_id"], f"❓ **{user['name']}** ({user['department']}) «{t['title']}» vazifasi bo'yicha aniqlashtirmoqda:\n\n> {text[:600]}\n\n"
           f"Javobingizni yozing (masalan: «{user['name'].split()[0]}ga ayt: …») — unga yetkazaman. Javobingizgacha muddat nazorati to'xtab turadi.",
           task_id, "yellow")
    return view(get(task_id))


def reply(boss: dict, task_id: int, text: str) -> dict:
    """Rahbarning vazifa bo'yicha savolga javobi / qo'shimcha izohi — bo'lim boshlig'iga boradi."""
    t = get(task_id)
    if not t:
        raise ValueError("Vazifa topilmadi")
    text = (text or "").strip()
    if not text:
        raise ValueError("Matn bo'sh")
    waited = awaiting_boss(task_id)
    db.run("INSERT INTO task_notes(task_id,user_id,role,text,created_at) VALUES(?,?,?,?,?)", (task_id, boss["id"], "boss", text, db.now()))
    event(task_id, boss["id"], "reply", text[:300])
    extra = ""
    if waited and t["status"] in ("open", "incomplete", "overdue"):
        # savol-javobga ketgan vaqt xodimdan olinmaydi: kamida 2 ish soati qoladi
        floor = clock.to_utc_str(clock.add_work_hours(clock.local_now(), 2))
        if t["deadline_at"] < floor:
            db.run("UPDATE tasks SET deadline_at=?, status=CASE WHEN status='overdue' THEN 'open' ELSE status END WHERE id=?", (floor, task_id))
            extra = f" Muddat {clock.fmt_local(floor)} gacha uzaytirildi."
    notify(t["assignee_id"], f"💬 Rahbar «{t['title']}» vazifasi bo'yicha javob berdi:\n\n> {text[:800]}{extra}", task_id, "yellow")
    return view(get(task_id))


def message(boss: dict, recipient_id: int, text: str) -> dict:
    """Oddiy xabar (salom, tabrik, ma'lumot): vazifa EMAS — muddat yo'q, statistikaga kirmaydi."""
    a = db.one("SELECT * FROM users WHERE id=? AND active=1 AND role='head'", (recipient_id,))
    if not a:
        raise ValueError("Bunday bo'lim boshlig'i topilmadi")
    text = (text or "").strip()
    if not text:
        raise ValueError("Xabar bo'sh")
    notify(recipient_id, f"✉️ **Rahbardan xabar:** {text}", kind="notify")
    return {"ok": True, "to": a["name"], "department": a["department"]}


def message_boss(user: dict, text: str) -> dict:
    """Bo'lim boshlig'idan rahbarga oddiy xabar (vazifaga bog'liq bo'lmagan javob yoki ma'lumot)."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Xabar bo'sh")
    bosses = db.q("SELECT id FROM users WHERE role='boss' AND active=1")
    for b in bosses:
        notify(b["id"], f"✉️ **{user['name']}** ({user['department']}): {text}", kind="notify")
    return {"ok": bool(bosses)}


def open_for(user_id: int):
    return db.q("SELECT * FROM tasks WHERE assignee_id=? AND status IN ('open','overdue','incomplete') ORDER BY deadline_at", (user_id,))


def view(t: dict) -> dict:
    a = db.one("SELECT name, department FROM users WHERE id=?", (t["assignee_id"],)) or {"name": "?", "department": ""}
    c = db.one("SELECT name FROM users WHERE id=?", (t["creator_id"],)) or {"name": "?"}
    files = []
    for fid in db.jload(t.get("file_ids"), []) or []:
        f = db.one("SELECT id,name,mime FROM files WHERE id=?", (fid,))
        if f:
            files.append(f)
    answers = []
    for an in db.q("SELECT * FROM task_answers WHERE task_id=? ORDER BY id", (t["id"],)):
        afs = [f for f in (db.one("SELECT id,name,mime FROM files WHERE id=?", (x,)) for x in db.jload(an["file_ids"], [])) if f]
        answers.append({"id": an["id"], "text": an["text"], "files": afs, "ai_complete": an["ai_complete"],
                        "ai_comment": an["ai_comment"], "at": clock.fmt_local(an["created_at"])})
    left = (db.parse(t["deadline_at"]) - db.parse(db.now())).total_seconds()
    ns = notes(t["id"])
    asking = bool(ns) and ns[-1]["role"] == "head" and t["status"] in ("open", "incomplete", "overdue")
    return {**{k: t[k] for k in ("id", "title", "description", "status", "answer_text", "ai_complete", "ai_comment",
                                  "boss_comment", "assignee_id", "creator_id")},
            "assignee": a["name"], "department": a["department"], "creator": c["name"],
            "notes": ns, "asking": asking,
            "color": "yellow" if asking else COLOR.get(t["status"], "yellow"),
            "label": "Rahbar javobi kutilmoqda" if asking else LABEL.get(t["status"], t["status"]),
            "created": clock.fmt_local(t["created_at"]), "deadline": clock.fmt_local(t["deadline_at"]),
            "answered": clock.fmt_local(t["answered_at"]) if t["answered_at"] else "",
            "seconds_left": int(left), "files": files, "answers": answers}


def get(task_id: int):
    return db.one("SELECT * FROM tasks WHERE id=?", (task_id,))


def create(creator: dict, assignee_id: int, title: str, description: str = "", deadline_hours=None,
           deadline_at: str = None, until_end_of_day: bool = False, file_ids=None) -> dict:
    a = db.one("SELECT * FROM users WHERE id=? AND active=1 AND role='head'", (assignee_id,))
    if not a:
        raise ValueError("Bunday bo'lim boshlig'i topilmadi (assignee_id noto'g'ri)")
    now_l = clock.local_now()
    dl = None
    if deadline_at:
        dl = clock.parse_local(deadline_at)
        if dl and dl <= now_l:
            dl = None
    if dl is None and deadline_hours and not until_end_of_day:
        dl = clock.add_work_hours(now_l, float(deadline_hours))
    if dl is None:
        dl = clock.end_of_work_day(now_l)
    tid = db.run("INSERT INTO tasks(title,description,creator_id,assignee_id,created_at,deadline_at,file_ids) VALUES(?,?,?,?,?,?,?)",
                 ((title or description or "Vazifa").strip()[:200], (description or "").strip(), creator["id"], assignee_id,
                  db.now(), clock.to_utc_str(dl), json.dumps(file_ids or [])))
    event(tid, creator["id"], "created")
    t = get(tid)
    memory.add("task", f"Vazifa #{tid}: {t['title']}\n{t['description']}\nKimga: {a['name']} ({a['department']}). "
               f"Berildi: {clock.fmt_local(t['created_at'])}. Muddat: {clock.fmt_local(t['deadline_at'])}.",
               ref=f"task{tid}", department=a["department"], title=f"Vazifa #{tid}", split=False)
    notify(assignee_id, f"Yangi vazifa: **{t['title']}** — muddat {clock.fmt_local(t['deadline_at'])}. «Vazifalarim» bo'limida javob bering.",
           tid, "wait")
    return view(t)


VERDICT_TOOL = {
    "name": "verdict",
    "description": "Xodim javobi vazifani to'liq bajaradimi — baho.",
    "input_schema": {"type": "object", "properties": {
        "complete": {"type": "boolean", "description": "true — javob vazifada so'ralgan narsani to'liq va aniq beradi"},
        "question": {"type": "boolean", "description": "true — bu javob EMAS: xodim vazifani tushunmay, rahbardan aniqlashtirish so'rayapti (savol beryapti)"},
        "comment": {"type": "string", "description": "1-2 gap, o'zbekcha: nima uchun to'liq yoki nima yetishmaydi"}},
        "required": ["complete", "comment"]},
}

VERDICT_SYSTEM = """Sen rahbar bergan vazifaga xodim yozgan javobni tekshiruvchisan.
Qoida:
- complete=true faqat javob vazifada so'ralgan narsaning HAMMASIGA aniq javob bersa (so'ralgan raqam, kesim, fayl, natija bor bo'lsa).
- Vazifa bir nechta narsani so'rasa (masalan «obyektlar kesimida»), hammasi bo'lishi shart; bittasi yetishmasa complete=false.
- «Qilyapman», «keyinroq», «bilmayman», mavzuga aloqasiz yoki umumiy gap — complete=false.
- Javobdagi raqamlarning to'g'riligini tekshira olmaysan — faqat so'ralgan narsa berilganini bahola.
- Haddan tashqari qattiq bo'lma: qisqa savolga qisqa aniq javob yetarli.
- Xodim javob o'rniga vazifaning o'zini so'rab aniqlashtirayotgan bo'lsa («qaysi loyiha?», «qaysi davr uchun?», «bu nima uchun kerak?») — question=true, complete=false.
comment o'zbek tilida, rahbar o'qiydigan qilib, 1-2 gap."""


def file_blocks(file_ids, max_text=30_000):
    """Fayllarni Claude uchun kontent bloklariga aylantiradi (rasm/PDF — to'g'ridan, qolgani — matn)."""
    blocks = []
    for fid in file_ids or []:
        f = db.one("SELECT * FROM files WHERE id=?", (fid,))
        if not f or not Path(f["path"]).exists():
            continue
        raw = Path(f["path"]).read_bytes()
        mime = (f["mime"] or "").lower()
        if mime in ("image/png", "image/jpeg", "image/gif", "image/webp") and len(raw) < 4_500_000:
            blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                       "data": base64.b64encode(raw).decode()}})
            blocks.append({"type": "text", "text": f"[rasm: {f['name']}]"})
        elif mime == "application/pdf" and len(raw) < 20_000_000:
            blocks.append({"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                          "data": base64.b64encode(raw).decode()}})
            blocks.append({"type": "text", "text": f"[PDF: {f['name']}]"})
        else:
            t = sources.file_text(f["name"], raw)
            blocks.append({"type": "text", "text": f"[fayl: {f['name']}]\n{t[:max_text]}" if t.strip()
                           else f"[fayl: {f['name']} — matnini o'qib bo'lmadi]"})
    return blocks


def evaluate(t: dict, text: str, file_ids, user_id=None):
    content = [{"type": "text", "text": f"VAZIFA: {t['title']}\n{t['description']}\n\nJAVOB: {text}"}]
    content += file_blocks(file_ids, max_text=8000)
    try:
        v = llm.forced_tool(VERDICT_SYSTEM, content, VERDICT_TOOL, model="fast", user_id=user_id)
        if v.get("question") and not v.get("complete"):
            return "question", str(v.get("comment", ""))[:500]
        return bool(v.get("complete")), str(v.get("comment", ""))[:500]
    except Exception as e:
        return None, f"AI tekshiruvi o'tmadi: {str(e)[:150]}"


def answer(user: dict, task_id: int, text: str, file_ids=None) -> dict:
    t = get(task_id)
    if not t or t["assignee_id"] != user["id"]:
        raise ValueError("Vazifa topilmadi")
    if t["status"] in ("cancelled", "done", "late"):
        raise ValueError("Bu vazifa yopilgan")
    text = (text or "").strip()
    if not text and not file_ids:
        raise ValueError("Javob bo'sh")
    ok, comment = evaluate(t, text, file_ids, user["id"])
    if ok == "question":                     # javob emas — aniqlashtiruvchi savol: rahbarga boradi, vazifa jarayonda qoladi
        return ask(user, task_id, text)
    now = db.now()
    on_time = now <= t["deadline_at"]
    if ok is False:
        status = "incomplete"
    else:   # True yoki tekshiruv o'tmagan (None) — javob bor deb olinadi
        status = "done" if on_time else "late"
    db.run("INSERT INTO task_answers(task_id,user_id,text,file_ids,ai_complete,ai_comment,created_at) VALUES(?,?,?,?,?,?,?)",
           (task_id, user["id"], text, json.dumps(file_ids or []), None if ok is None else int(ok), comment, now))
    db.run("UPDATE tasks SET status=?, answered_at=?, answer_text=?, ai_complete=?, ai_comment=? WHERE id=?",
           (status, now, text, None if ok is None else int(ok), comment, task_id))
    event(task_id, user["id"], "answered", status)
    memory.add("task", f"Vazifa #{task_id} «{t['title']}» ga {user['name']} ({user['department']}) javobi "
               f"({clock.fmt_local(now)}): {text}\nAI bahosi: {comment}",
               ref=f"task{task_id}", department=user["department"], title=f"Vazifa #{task_id} javobi", split=True)
    short = text if len(text) <= 400 else text[:400] + "…"
    if status == "incomplete":
        notify(t["creator_id"], f"🟡 **{user['name']}** ({user['department']}) «{t['title']}» vazifasiga javob berdi, lekin **to'liq emas**: {comment}\n\n> {short}",
               task_id, "yellow")
    else:
        late = " (muddatdan kech)" if status == "late" else ""
        notify(t["creator_id"], f"🟢 **{user['name']}** ({user['department']}) «{t['title']}» vazifasini bajardi{late}:\n\n> {short}",
               task_id, "green")
    return view(get(task_id))


def decision(boss: dict, task_id: int, action: str, comment: str = "") -> dict:
    t = get(task_id)
    if not t:
        raise ValueError("Vazifa topilmadi")
    if action == "accept":
        late = (t["answered_at"] or db.now()) > t["deadline_at"]
        db.run("UPDATE tasks SET status=?, boss_comment=?, answered_at=COALESCE(answered_at, ?) WHERE id=?",
               ("late" if late else "done", comment, db.now(), task_id))
    elif action == "return":
        db.run("UPDATE tasks SET status='incomplete', boss_comment=? WHERE id=?", (comment, task_id))
        notify(t["assignee_id"], f"↩️ «{t['title']}» vazifasi qaytarildi" + (f": {comment}" if comment else "") + ". Qayta javob bering.",
               task_id, "yellow")
    elif action == "cancel":
        db.run("UPDATE tasks SET status='cancelled', boss_comment=? WHERE id=?", (comment, task_id))
    else:
        raise ValueError("Noma'lum amal")
    event(task_id, boss["id"], action, comment)
    return view(get(task_id))


def mark_overdue() -> int:
    """Muddati o'tgan, javobsiz vazifalarni «javob bermadi» qiladi va rahbarga xabar beradi. Idempotent."""
    rows = db.q("SELECT * FROM tasks WHERE status IN ('open','incomplete') AND deadline_at < ?", (db.now(),))
    n = 0
    for t in rows:
        if awaiting_boss(t["id"]):           # xodim savol bergan, rahbar hali javob bermagan — qizilga o'tmaydi
            continue
        cur = db.conn().execute("UPDATE tasks SET status='overdue', notified='overdue' WHERE id=? AND status=?", (t["id"], t["status"]))
        if cur.rowcount != 1:
            continue
        n += 1
        a = db.one("SELECT name, department FROM users WHERE id=?", (t["assignee_id"],)) or {"name": "?", "department": ""}
        event(t["id"], None, "overdue")
        why = "javob yo'q" if t["status"] == "open" else "javob berilgan, lekin to'liq emas"
        notify(t["creator_id"], f"🔴 **{a['name']}** ({a['department']}) «{t['title']}» vazifasini **bajarmadi** — "
               f"muddat {clock.fmt_local(t['deadline_at'])} da tugadi, {why}.", t["id"], "red")
        notify(t["assignee_id"], f"🔴 «{t['title']}» vazifasining muddati o'tdi. Rahbarga xabar berildi.", t["id"], "red")
    return n


def stats_for(user_id: int, period: str = "month") -> dict:
    a, b, label = clock.period_range(period)
    rows = db.q("SELECT status, COUNT(*) n FROM tasks WHERE assignee_id=? AND created_at>=? AND created_at<? "
                "AND status<>'cancelled' GROUP BY status", (user_id, a, b))
    c = {r["status"]: r["n"] for r in rows}
    given = sum(c.values())
    done, late = c.get("done", 0), c.get("late", 0)
    failed = c.get("overdue", 0)                              # qizil: muddati o'tdi, bajarilmadi
    progress = c.get("open", 0) + c.get("incomplete", 0)      # sariq: jarayonda
    closed = done + late + failed                              # natijasi ma'lum vazifalar — foiz shulardan hisoblanadi
    return {"period": label, "given": given, "done": done, "late": late, "incomplete": c.get("incomplete", 0),
            "overdue": c.get("overdue", 0), "open": c.get("open", 0), "failed": failed,
            "finished": done + late, "in_progress": progress, "closed": closed,
            "pct_done": round(100 * (done + late) / closed) if closed else 0,
            "pct_on_time": round(100 * done / closed) if closed else 0}


def heads():
    return db.q("SELECT id,name,department,position FROM users WHERE role='head' AND active=1 ORDER BY department, name")


def all_stats(period: str = "month", department: str = None, user_id: int = None):
    out = []
    for h in heads():
        if department and department.lower() not in (h["department"] or "").lower():
            continue
        if user_id and h["id"] != user_id:
            continue
        out.append({"user_id": h["id"], "name": h["name"], "department": h["department"], **stats_for(h["id"], period)})
    return out


def list_tasks(assignee_id=None, department=None, status=None, period=None, limit=50):
    sql, args = "SELECT t.* FROM tasks t JOIN users u ON u.id=t.assignee_id WHERE 1=1", []
    if assignee_id:
        sql += " AND t.assignee_id=?"; args.append(assignee_id)
    if department:
        sql += " AND lower(u.department) LIKE ?"; args.append("%" + department.lower() + "%")
    if status:
        if status == "failed":
            sql += " AND t.status='overdue'"
        elif status == "in_progress":
            sql += " AND t.status IN ('open','incomplete')"
        elif status == "finished":
            sql += " AND t.status IN ('done','late')"
        else:
            sql += " AND t.status=?"; args.append(status)
    else:
        sql += " AND t.status<>'cancelled'"
    if period:
        a, b, _ = clock.period_range(period)
        sql += " AND t.created_at>=? AND t.created_at<?"; args += [a, b]
    sql += " ORDER BY t.id DESC LIMIT ?"; args.append(int(limit))
    return [view(t) for t in db.q(sql, args)]
