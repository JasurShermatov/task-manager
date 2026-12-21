"""Vazifa konveyeri: yaratish -> javob -> AI tekshiruvi -> rahbar oynasi; muddat nazorati; statistika."""
import base64
import json
from pathlib import Path

from . import clock, db, llm, memory, sources

COLOR = {"open": "wait", "overdue": "red", "incomplete": "yellow", "done": "green", "late": "green", "cancelled": "muted"}
LABEL = {"open": "Kutilmoqda", "overdue": "Javob bermadi", "incomplete": "To'liq emas", "done": "Bajarildi",
         "late": "Kechikib bajarildi", "cancelled": "Bekor qilingan"}


def event(task_id, user_id, ev, detail=""):
    db.run("INSERT INTO task_events(task_id,user_id,event,detail,created_at) VALUES(?,?,?,?,?)",
           (task_id, user_id, ev, detail, db.now()))


def notify(user_id: int, text: str, task_id=None, color="", kind="notify"):
    """Rahbar (yoki xodim) chatiga tizim xabari."""
    return db.run("INSERT INTO messages(user_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
                  (user_id, "assistant", text, json.dumps({"kind": kind, "task_id": task_id, "color": color}), db.now()))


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
    return {**{k: t[k] for k in ("id", "title", "description", "status", "answer_text", "ai_complete", "ai_comment",
                                  "boss_comment", "assignee_id", "creator_id")},
            "assignee": a["name"], "department": a["department"], "creator": c["name"],
            "color": COLOR.get(t["status"], "wait"), "label": LABEL.get(t["status"], t["status"]),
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
        v = llm.forced_tool(VERDICT_SYSTEM, content, VERDICT_TOOL, model=db.setting("llm_fast_model"), user_id=user_id)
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
    rows = db.q("SELECT * FROM tasks WHERE status='open' AND deadline_at < ?", (db.now(),))
    n = 0
    for t in rows:
        cur = db.conn().execute("UPDATE tasks SET status='overdue', notified='overdue' WHERE id=? AND status='open'", (t["id"],))
        if cur.rowcount != 1:
            continue
        n += 1
        a = db.one("SELECT name, department FROM users WHERE id=?", (t["assignee_id"],)) or {"name": "?", "department": ""}
        event(t["id"], None, "overdue")
        notify(t["creator_id"], f"🔴 **{a['name']}** ({a['department']}) «{t['title']}» vazifasini **bajarmadi** — "
               f"muddat {clock.fmt_local(t['deadline_at'])} da tugadi, javob yo'q.", t["id"], "red")
        notify(t["assignee_id"], f"🔴 «{t['title']}» vazifasining muddati o'tdi. Rahbarga xabar berildi.", t["id"], "red")
    return n


def stats_for(user_id: int, period: str = "month") -> dict:
    a, b, label = clock.period_range(period)
    rows = db.q("SELECT status, COUNT(*) n FROM tasks WHERE assignee_id=? AND created_at>=? AND created_at<? "
                "AND status<>'cancelled' GROUP BY status", (user_id, a, b))
    c = {r["status"]: r["n"] for r in rows}
    given = sum(c.values())
    done, late = c.get("done", 0), c.get("late", 0)
    failed = c.get("overdue", 0) + c.get("incomplete", 0)
    return {"period": label, "given": given, "done": done, "late": late, "incomplete": c.get("incomplete", 0),
            "overdue": c.get("overdue", 0), "open": c.get("open", 0), "failed": failed,
            "pct_done": round(100 * (done + late) / given) if given else 0,
            "pct_on_time": round(100 * done / given) if given else 0}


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
            sql += " AND t.status IN ('overdue','incomplete')"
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
