"""Kunlik hisobot: har kuni belgilangan vaqtda (standart 22:00) rahbar chatiga tushadi.
Raqamlar kod bilan hisoblanadi; AI faqat shu raqamlar ustiga qisqa xulosa yozadi (ishlamasa — xulosasiz ketadi)."""
import json

from . import clock, db, llm, tasks


def daily_data() -> dict:
    a, b, _ = clock.period_range("today")
    heads = []
    for h in tasks.heads():
        given = db.q("SELECT * FROM tasks WHERE assignee_id=? AND created_at>=? AND created_at<? AND status<>'cancelled' ORDER BY id", (h["id"], a, b))
        answered = db.q("SELECT * FROM tasks WHERE assignee_id=? AND answered_at>=? AND answered_at<? AND status<>'cancelled' ORDER BY id", (h["id"], a, b))
        debt = db.q("SELECT * FROM tasks WHERE assignee_id=? AND status IN ('overdue','incomplete') ORDER BY deadline_at", (h["id"],))
        waiting = db.q("SELECT * FROM tasks WHERE assignee_id=? AND status='open' ORDER BY deadline_at", (h["id"],))
        if not (given or answered or debt or waiting):
            continue
        heads.append({"name": h["name"], "department": h["department"], "given": given, "answered": answered,
                      "debt": debt, "waiting": waiting, "month": tasks.stats_for(h["id"], "month")})
    return {"date": clock.local_now().strftime("%d.%m.%Y"), "heads": heads}


def _md(d: dict) -> str:
    hs = d["heads"]
    tot_given = sum(len(h["given"]) for h in hs)
    tot_ans = sum(len(h["answered"]) for h in hs)
    tot_ok = sum(1 for h in hs for t in h["answered"] if t["status"] in ("done", "late"))
    tot_debt = sum(len(h["debt"]) for h in hs)
    tot_wait = sum(len(h["waiting"]) for h in hs)
    out = [f"## Kunlik hisobot — {d['date']}", "",
           f"Bugun **{tot_given}** ta vazifa berildi, **{tot_ans}** ta javob keldi (shundan {tot_ok} tasi qabul qilindi). "
           f"Hozir **{tot_debt}** ta vazifa bajarilmagan, **{tot_wait}** tasi muddatini kutmoqda."]
    if not hs:
        out.append("\nBugun vazifalar bo'yicha harakat bo'lmadi.")
        return "\n".join(out)
    out += ["", "| Bo'lim boshlig'i | Bo'lim | Bugun berildi | Javob keldi | Bajarilmagan | Kutilmoqda | Oy bo'yicha |",
            "|---|---|---|---|---|---|---|"]
    for h in hs:
        out.append(f"| {h['name']} | {h['department']} | {len(h['given'])} | {len(h['answered'])} | {len(h['debt'])} | "
                   f"{len(h['waiting'])} | {h['month']['pct_done']}% ({h['month']['given']} tadan) |")
    debt = [(h, t) for h in hs for t in h["debt"]]
    if debt:
        out += ["", "### Bajarilmagan vazifalar"]
        for h, t in debt:
            why = "javob bermadi" if t["status"] == "overdue" else f"to'liq emas — {t['ai_comment'] or ''}"
            out.append(f"- 🔴 **{h['name']}** ({h['department']}): «{t['title']}» — {why}; muddat {clock.fmt_local(t['deadline_at'])}"
                       if t["status"] == "overdue" else
                       f"- 🟡 **{h['name']}** ({h['department']}): «{t['title']}» — {why}")
    ans = [(h, t) for h in hs for t in h["answered"] if t["status"] in ("done", "late")]
    if ans:
        out += ["", "### Bugun kelgan javoblar"]
        for h, t in ans:
            txt = (t["answer_text"] or "").strip().replace("\n", " ")
            late = " (kechikib)" if t["status"] == "late" else ""
            out.append(f"- 🟢 **{h['name']}**: «{t['title']}»{late} — {txt[:220]}{'…' if len(txt) > 220 else ''}")
    wait = [(h, t) for h in hs for t in h["waiting"]]
    if wait:
        out += ["", "### Muddati kutilayotganlar"]
        for h, t in wait:
            out.append(f"- **{h['name']}**: «{t['title']}» — muddat {clock.fmt_local(t['deadline_at'])}")
    return "\n".join(out)


def build(boss: dict) -> str:
    d = daily_data()
    text = _md(d)
    if not d["heads"]:
        return text
    try:
        resp = llm.call([{"role": "user", "content": text}], model=db.setting("llm_fast_model"), user_id=boss["id"], max_tokens=600,
                        system="Sen rahbarning yordamchisisan. Quyidagi kunlik hisobot raqamlariga tayanib, rahbar uchun 3-5 gapli "
                               "XULOSA yoz (o'zbekcha, muloyim, aniq): kim yaxshi ishladi, kimda muammo bor, ertaga nimaga e'tibor "
                               "berish kerak. Yangi raqam o'ylab topma, faqat berilgan ma'lumotdan foydalan. Sarlavhasiz, oddiy matn.")
        summary = llm.text_of(resp)
        if summary and not summary.startswith("[SINOV"):
            text += "\n\n### Xulosa\n" + summary
    except Exception as e:
        print("[hisobot] xulosa yozilmadi:", repr(e)[:200])
    return text


def send(boss: dict) -> int:
    return tasks.notify(boss["id"], build(boss), kind="report")


def tick():
    """Fon siklidan chaqiriladi: belgilangan vaqt o'tgan va bugun hali yuborilmagan bo'lsa — yuboradi."""
    now = clock.local_now()
    today = now.strftime("%Y-%m-%d")
    if db.setting("last_report_day") == today:
        return
    try:
        hh, mm = (db.setting("daily_report_time") or "22:00").split(":")
        due = now.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    except Exception:
        due = now.replace(hour=22, minute=0, second=0, microsecond=0)
    if now < due:
        return
    db.set_setting("last_report_day", today)   # avval belgi — takror yuborilmasin
    for boss in db.q("SELECT * FROM users WHERE role='boss' AND active=1"):
        try:
            send(boss)
        except Exception as e:
            print("[hisobot] yuborilmadi:", repr(e)[:200])
