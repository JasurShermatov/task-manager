"""AI «miya»: har foydalanuvchining chati. Rahbar chatida vazifani ajratib bo'lim boshlig'iga yuboradi,
ma'lumotdan (integratsiyalar, vazifalar, xotira, internet) javob beradi."""
import json

import threading

from . import clock, config, db, llm, memory, sources, tasks


def _tools(user: dict):
    t = []
    if user["role"] == "boss":
        t.append({
            "name": "create_task",
            "description": "Bo'lim boshlig'iga vazifa/topshiriq/savol yuboradi. Rahbar kimgadir (ismi yoki bo'limi bilan) "
                           "ish buyurganda yoki undan nimadir so'raganda chaqiriladi.",
            "input_schema": {"type": "object", "properties": {
                "assignee_id": {"type": "integer", "description": "Bo'lim boshlig'i id'si (ro'yxatdan)"},
                "title": {"type": "string", "description": "Qisqa sarlavha (10 so'zgacha)"},
                "description": {"type": "string", "description": "Rahbar so'zlari bilan to'liq topshiriq"},
                "deadline_hours": {"type": "number", "description": "Muddat ish soatlarida (qisqa aniq savol uchun)"},
                "deadline_at": {"type": "string", "description": "Aniq muddat, mahalliy vaqt 'YYYY-MM-DD HH:MM' (rahbar aytgan bo'lsa)"},
                "until_end_of_day": {"type": "boolean", "description": "true — bugungi ish kuni oxirigacha"}},
                "required": ["assignee_id", "title", "description"]}})
        t.append({
            "name": "send_message",
            "description": "Bo'lim boshlig'iga ODDIY XABAR yetkazadi — bu vazifa EMAS: muddat yo'q, bajarilish foiziga kirmaydi. "
                           "Salom, rahmat, tabrik, eslatma, ma'lumot («majlis 15:00 da») yoki xodimning savoliga javob uchun. "
                           "Xabar ochiq vazifa bo'yicha savolga javob bo'lsa — task_id ni ko'rsat.",
            "input_schema": {"type": "object", "properties": {
                "recipient_id": {"type": "integer", "description": "Bo'lim boshlig'i id'si (ro'yxatdan)"},
                "text": {"type": "string", "description": "Rahbar so'zlari bilan xabar"},
                "task_id": {"type": "integer", "description": "Xabar shu vazifa bo'yicha aniqlashtirish/javob bo'lsa"}},
                "required": ["recipient_id", "text"]}})
        t.append({
            "name": "set_report_time",
            "description": "Kunlik hisobot rahbarga har kuni keladigan vaqtni o'zgartiradi (rahbar so'rasa).",
            "input_schema": {"type": "object", "properties": {
                "time": {"type": "string", "description": "Mahalliy vaqt HH:MM, masalan 21:30"}}, "required": ["time"]}})
    if user["role"] == "head":
        t.append({
            "name": "message_boss",
            "description": "Rahbarga xabar yoki savol yuboradi. Ochiq vazifa tushunarsiz bo'lsa va foydalanuvchi aniqlashtirmoqchi bo'lsa — "
                           "task_id bilan (vazifa «jarayonda» qoladi, javob sifatida baholanmaydi). Vazifaga bog'liq bo'lmagan javob/xabar — task_id'siz.",
            "input_schema": {"type": "object", "properties": {
                "text": {"type": "string", "description": "Foydalanuvchi so'zlari bilan xabar yoki savol"},
                "task_id": {"type": "integer", "description": "Savol shu ochiq vazifa bo'yicha bo'lsa"}},
                "required": ["text"]}})
        t.append({
            "name": "submit_answer",
            "description": "Bo'lim boshlig'ining javobini (shu xabardagi fayllari bilan) rahbar bergan vazifaga topshiradi. "
                           "Javob AI tomonidan tekshiriladi va natija rahbarga boradi.",
            "input_schema": {"type": "object", "properties": {
                "task_id": {"type": "integer", "description": "Ochiq vazifa id'si (ro'yxatdan)"},
                "text": {"type": "string", "description": "Foydalanuvchining javobi — o'z so'zlari bilan, to'liq"}},
                "required": ["task_id", "text"]}})
    t += [
        {"name": "show_chart",
         "description": "Javob ostida GRAFIK ko'rsatadi. Raqamlarni taqqoslash, taqsimot yoki vaqt bo'yicha o'zgarishni tushuntirganda ishlat "
                        "(ayniqsa rahbar «grafikda», «ko'rgazmali», «hisobot» desa). Faqat tool'lardan olingan HAQIQIY raqamlar bilan — "
                        "o'ylab topilgan yoki taxminiy raqam bilan grafik chizma. Bitta javobda 3 tagacha grafik. Grafikdagi asosiy xulosani matnda ham ayt.",
         "input_schema": {"type": "object", "properties": {
             "title": {"type": "string", "description": "Grafik nimani ko'rsatishi (qisqa)"},
             "type": {"type": "string", "enum": ["bar", "line"], "description": "bar — toifalarni taqqoslash; line — vaqt bo'yicha o'zgarish"},
             "labels": {"type": "array", "items": {"type": "string"}, "description": "X o'qi belgilari (toifalar yoki sanalar), 24 tagacha"},
             "series": {"type": "array", "description": "1–4 ta qator", "items": {"type": "object", "properties": {
                 "name": {"type": "string"}, "values": {"type": "array", "items": {"type": "number"}}}, "required": ["name", "values"]}},
             "unit": {"type": "string", "description": "O'lchov birligi: ta, so'm, mln so'm, %, m² …"},
             "source": {"type": "string", "description": "Raqamlar qaysi manbadan olingani"}},
             "required": ["title", "type", "labels", "series"]}},
        {"name": "task_stats",
         "description": "Vazifalar statistikasi uch guruhda: finished (bajarildi), in_progress (jarayonda), failed (bajarilmadi). "
                        "pct_done — natijasi ma'lum vazifalardan (bajarildi + bajarilmadi) hisoblanadi; jarayondagilar foizni tushirmaydi. "
                        "Bo'lim boshlig'i faqat o'zinikini oladi.",
         "input_schema": {"type": "object", "properties": {
             "period": {"type": "string", "description": "today | week | month | all | YYYY-MM"},
             "department": {"type": "string"}, "user_id": {"type": "integer"}}}},
        {"name": "list_tasks",
         "description": "Vazifalar ro'yxati (matni, holati, javobi, AI bahosi bilan).",
         "input_schema": {"type": "object", "properties": {
             "status": {"type": "string", "description": "open | overdue | incomplete | done | late | failed (bajarilmadi) | in_progress (jarayonda) | finished (bajarildi)"},
             "assignee_id": {"type": "integer"}, "department": {"type": "string"},
             "period": {"type": "string"}, "limit": {"type": "integer"}}}},
        {"name": "search_memory",
         "description": "Xotiradan qidiradi: ulangan hujjat/jadval bo'laklari, oldingi suhbatlar, vazifalar va javoblar, "
                        "eslab qolingan faktlar. Matnli ma'lumot va «avval nima degandik» savollari uchun.",
         "input_schema": {"type": "object", "properties": {
             "query": {"type": "string"},
             "kinds": {"type": "array", "items": {"type": "string", "enum": ["doc", "msg", "task", "fact"]}}},
             "required": ["query"]}},
        {"name": "describe_data",
         "description": "Ulangan manbalardagi jadvallar: nomi, ustunlari, namunaviy qatorlar. sql_query'dan OLDIN chaqir. "
                        "Jadvallar ko'p bo'lsa avval katalog (nom va qatorlar soni) qaytadi — keyin keraklilarini tables=[...] bilan so'ra.",
         "input_schema": {"type": "object", "properties": {
             "tables": {"type": "array", "items": {"type": "string"}, "description": "Tafsiloti kerak jadval nomlari (15 tagacha)"},
             "query": {"type": "string", "description": "Katalogni toraytirish uchun kalit so'z (masalan: sotuv, to'lov, lead)"},
             "department": {"type": "string", "description": "Faqat shu bo'lim ulagan manbalar (rahbar uchun), masalan: Marketing, Moliya, Yuridik"}}}},
        {"name": "sql_query",
         "description": "Ulangan jadvallar ustida faqat-o'qish SQLite SELECT. Har qanday son, yig'indi, sanash, "
                        "taqqoslash SHU orqali hisoblanadi — hech qachon boshdan hisoblama.",
         "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]}},
        {"name": "remember",
         "description": "Kelajakdagi suhbatlar uchun muhim, barqaror faktni uzoq xotiraga yozadi "
                        "(kompaniya tuzilmasi, qaror, afzallik, atama). Vaqtinchalik narsalarni yozma.",
         "input_schema": {"type": "object", "properties": {
             "text": {"type": "string"},
             "scope": {"type": "string", "enum": ["user", "department", "company"]}}, "required": ["text"]}},
    ]
    if db.setting("web_search", "1") == "1":
        if llm.provider() == "openai":
            t.append({"name": "web_search",
                      "description": "Internetdan qidiradi va manbalari bilan qisqa xulosa qaytaradi: bozor, raqobatchilar, qonunchilik, "
                                     "narxlar, yangiliklar, jahon va O'zbekiston tajribasi. Ichki ma'lumot uchun emas.",
                      "input_schema": {"type": "object", "properties": {
                          "query": {"type": "string", "description": "Aniq qidiruv so'rovi (kerak bo'lsa yil va mamlakat bilan)"}},
                          "required": ["query"]}})
        else:
            t.append({"type": "web_search_20250305", "name": "web_search", "max_uses": 5})
    return t


def _clean_chart(inp: dict):
    """Model yuborgan grafikni tekshiradi va tartibga keltiradi. Yaroqsiz bo'lsa — None."""
    labels = [str(x)[:40] for x in (inp.get("labels") or [])][:24]
    series = []
    for s in (inp.get("series") or [])[:4]:
        vals = []
        for v in (s or {}).get("values") or []:
            try:
                vals.append(float(v))
            except (TypeError, ValueError):
                vals.append(0.0)
        vals = (vals + [0.0] * len(labels))[:len(labels)]
        if labels and any(vals):
            series.append({"name": str((s or {}).get("name", ""))[:40] or "Qiymat", "values": vals})
    if not labels or not series:
        return None
    return {"title": str(inp.get("title", ""))[:120], "type": "line" if inp.get("type") == "line" and len(labels) > 1 else "bar",
            "labels": labels, "series": series, "unit": str(inp.get("unit", ""))[:20], "source": str(inp.get("source", ""))[:160]}


def _execute(user: dict, created: list, file_ids=None, charts: list = None):
    def run(name, inp):
        if name == "show_chart":
            ch = _clean_chart(inp or {})
            if ch is None:
                return {"error": "Grafik uchun labels va kamida bitta raqamli series kerak"}
            if charts is None or len(charts) >= 3:
                return {"error": "Bitta javobda 3 tadan ko'p grafik bo'lmaydi"}
            charts.append(ch)
            return {"ok": True, "note": "grafik javob ostida ko'rsatiladi; matnda uni qayta jadval qilib yozma, faqat xulosani ayt"}
        if name == "create_task":
            if user["role"] != "boss":
                return {"error": "Faqat rahbar vazifa bera oladi"}
            try:
                t = tasks.create(user, int(inp["assignee_id"]), inp.get("title", ""), inp.get("description", ""),
                                 deadline_hours=inp.get("deadline_hours"), deadline_at=inp.get("deadline_at"),
                                 until_end_of_day=bool(inp.get("until_end_of_day")))
            except Exception as e:
                return {"error": str(e)}
            created.append(t)
            return {"ok": True, "task_id": t["id"], "assignee": t["assignee"], "department": t["department"],
                    "deadline": t["deadline"]}
        if name == "send_message":
            if user["role"] != "boss":
                return {"error": "Faqat rahbar xabar yuboradi"}
            try:
                if inp.get("task_id"):
                    t = tasks.get(int(inp["task_id"]))
                    if t and t["assignee_id"] == int(inp["recipient_id"]):
                        v = tasks.reply(user, t["id"], inp.get("text", ""))
                        return {"ok": True, "to": v["assignee"], "task": v["title"], "deadline": v["deadline"], "note": "vazifa bo'yicha javob yetkazildi"}
                return tasks.message(user, int(inp["recipient_id"]), inp.get("text", ""))
            except Exception as e:
                return {"error": str(e)}
        if name == "set_report_time":
            if user["role"] != "boss":
                return {"error": "Faqat rahbar o'zgartiradi"}
            import re
            m = re.match(r"^\s*(\d{1,2})[:.](\d{2})\s*$", str(inp.get("time", "")))
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                return {"error": "Vaqt HH:MM ko'rinishida bo'lishi kerak"}
            v = f"{int(m.group(1)):02d}:{m.group(2)}"
            db.set_setting("daily_report_time", v)
            return {"ok": True, "time": v}
        if name == "message_boss":
            if user["role"] != "head":
                return {"error": "Faqat bo'lim boshlig'i uchun"}
            try:
                if inp.get("task_id"):
                    v = tasks.ask(user, int(inp["task_id"]), inp.get("text", ""))
                    return {"ok": True, "task": v["title"], "note": "savol rahbarga yuborildi; javobgacha muddat nazorati to'xtab turadi"}
                return tasks.message_boss(user, inp.get("text", ""))
            except Exception as e:
                return {"error": str(e)}
        if name == "submit_answer":
            if user["role"] != "head":
                return {"error": "Faqat bo'lim boshlig'i javob topshiradi"}
            try:
                t = tasks.answer(user, int(inp["task_id"]), inp.get("text", ""), file_ids or [])
            except Exception as e:
                return {"error": str(e)}
            created.append(t)
            if t.get("asking"):
                return {"ok": True, "status": t["label"], "note": "bu javob emas, aniqlashtiruvchi savol deb topildi — rahbarga yuborildi, vazifa jarayonda qoldi"}
            return {"ok": True, "status": t["label"], "complete": t["status"] != "incomplete", "ai_comment": t["ai_comment"]}
        if name == "task_stats":
            if user["role"] == "head":
                return {"stats": [{"name": user["name"], "department": user["department"],
                                   **tasks.stats_for(user["id"], inp.get("period") or "month")}]}
            return {"stats": tasks.all_stats(inp.get("period") or "month", inp.get("department"), inp.get("user_id"))}
        if name == "list_tasks":
            aid = user["id"] if user["role"] == "head" else inp.get("assignee_id")
            dep = None if user["role"] == "head" else inp.get("department")
            rows = tasks.list_tasks(aid, dep, inp.get("status"), inp.get("period"), min(int(inp.get("limit") or 30), 100))
            keep = ("id", "title", "description", "assignee", "department", "label", "created", "deadline", "answered",
                    "answer_text", "ai_comment")
            return {"tasks": [{k: r[k] for k in keep} for r in rows]}
        if name == "search_memory":
            rows = memory.search(user, inp.get("query", ""), k=12, kinds=inp.get("kinds"))
            return {"results": [{"tur": r["kind"], "sarlavha": r["title"], "bolim": r["department"],
                                 "sana": clock.fmt_local(r["created_at"]), "matn": r["text"][:1500]} for r in rows]}
        if name == "web_search":
            return llm.openai_web_search(inp.get("query", ""), user_id=user["id"])
        if name == "describe_data":
            sources.refresh_stale(user)     # Sheets/API manbalari eskirgan bo'lsa shu yerda yangilanadi
            return sources.describe_data(user, inp.get("tables"), inp.get("query") or "",
                                         (inp.get("department") or "") if user["role"] == "boss" else "")
        if name == "sql_query":
            sources.refresh_for_sql(user, inp.get("sql", ""))   # ERP jadvallari so'rov oldidan yangilanadi
            return sources.sql_query(user, inp.get("sql", ""))
        if name == "remember":
            fid = memory.remember(user, inp.get("text", ""), inp.get("scope") or "user")
            return {"ok": bool(fid)}
        return {"error": f"Noma'lum tool: {name}"}
    return run


def _system(user: dict, query: str) -> str:
    company = db.setting("company_name", "Kompaniya")
    now = clock.local_now()
    days = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
    p = [f"Sen «{company}» kompaniyasining ichki AI yordamchisisan — boshqaruv «miyasi».",
         f"Hozir: {now.strftime('%Y-%m-%d %H:%M')} ({days[now.weekday()]}), vaqt mintaqasi Asia/Tashkent. "
         f"Ish vaqti {db.setting('work_start')}–{db.setting('work_end')}.",
         f"Suhbatdoshing: {user['name']}" + (f", {user['department']} bo'limi boshlig'i" if user["role"] == "head" else " — kompaniya rahbari (boss)") + "."]
    if user["role"] == "boss":
        hs = tasks.heads()
        p.append("BO'LIM BOSHLIQLARI (vazifa faqat shularga beriladi):\n" + "\n".join(
            f"- id={h['id']}: {h['name']} ({h['department']})" for h in hs) if hs else "Bo'lim boshliqlari hali qo'shilmagan.")
        p.append(f"""VAZIFA BERISH QOIDASI:
0. Avval FARQLA: VAZIFA — natija kutiladigan ish yoki savol (hisobot, raqam, hujjat, biror ishni bajarish). ODDIY XABAR — natija kutilmaydigan gap: salom, rahmat, tabrik, maqtov, eslatma, e'lon («ertaga 10:00 da majlis»), xodimning savoliga javob. Oddiy xabar uchun send_message chaqir — create_task EMAS (aks holda bajarilish foizi buziladi). Ikkilansang: «bajarildi» deb belgilanadigan aniq natija bormi? Yo'q bo'lsa — xabar.
1. Rahbar bo'lim boshlig'iga ismi, familiyasi yoki bo'limi bilan murojaat qilib ish buyursa, nimadir so'rasa yoki topshiriq bersa — bu VAZIFA: darhol create_task chaqir. Tasdiq so'rab o'tirma.
2. Kimga ekani aniq bo'lmasa (ism ro'yxatda yo'q yoki ikki kishiga mos) — taxmin qilma, qisqa qilib so'ra.
3. Bir necha kishiga aytilsa — har biriga alohida create_task. «Hammaga» desa — hamma bo'lim boshliqlariga.
4. description — rahbarning o'z so'zlari, hech narsa qo'shmay va qisqartirmay.
5. Muddat: rahbar aytgan bo'lsa shuni qo'y (deadline_at yoki deadline_hours). Aytmagan bo'lsa: qisqa aniq savol (raqam, holat, ha/yo'q) — deadline_hours={db.setting('short_deadline_hours')}; kattaroq ish — until_end_of_day=true.
6. Vazifa yuborilgach bir gap bilan tasdiqla: kimga, nima, muddat qachon.
7. Rahbar hech kimning ismini aytmay savol bersa — bu senga savol: o'zing ma'lumotdan javob ber.
8. Bo'lim boshlig'i vazifa bo'yicha aniqlashtiruvchi savol bergan bo'lsa (chatda «❓ … aniqlashtirmoqda») va rahbar javob yozsa — send_message(recipient_id, text, task_id) bilan yetkaz. Yangi vazifa ochma.
9. Rahbar vazifa noto'g'ri ochilganini aytsa (aslida oddiy xabar edi) — «Nazorat» bo'limida o'sha vazifani «Bekor qilish» mumkinligini ayt: bekor qilingan vazifa foizga kirmaydi.
VAZIFA HOLATLARI (uch guruh): 🟢 bajarildi; 🟡 jarayonda (muddat o'tmagan — javob kutilmoqda, javob to'liq emas yoki xodim aniqlashtirmoqda); 🔴 bajarilmadi (muddat o'tdi). Bajarilish foizi faqat natijasi ma'lum vazifalardan (yashil va qizil) hisoblanadi.
Kunlik hisobot har kuni {db.setting('daily_report_time') or '22:00'} da keladi; rahbar vaqtini o'zgartirishni so'rasa — set_report_time.""")
        deps = sorted({h["department"] for h in hs if h["department"]})
        p.append("BO'LIMLAR MA'LUMOTI: har bo'lim boshlig'i o'z manbalarini (ERP, jadvallar, fayllar) o'zi ulaydi. Sen ularning hammasidan o'qiy olasan. "
                 "Bo'limlar: " + (", ".join(deps) or "—") + """.
- Savol bir bo'limga tegishli bo'lsa (yuridik, moliya, kadrlar, marketing, qurilish…) — avval describe_data(department='…') bilan AYNAN o'sha bo'lim manbalarini ko'r, keyin sql_query / search_memory.
- Umumiy (kompaniya miqyosidagi) savolda — hamma bo'limlar manbalarini ko'rib chiq: describe_data() manbalar xulosasini beradi, query bilan toraytir.
- Bo'lim hech narsa ulamagan yoki so'ralgan ma'lumot unda yo'q bo'lsa — muloyim qilib ayt: «<Bo'lim> bo'limi bu haqida hali ma'lumot joylashtirmagan ekan» va taklif qil: «Xohlasangiz, <bo'lim boshlig'i ismi>ga shuni tayyorlab berishni vazifa qilib yuboraman». Rahbar rozi bo'lsa — create_task.
- Qaysi raqam qaysi bo'lim manbasidan olinganini ayt.""")
        extra = (db.setting("boss_instructions") or "").strip()
        if extra:
            p.append("RAHBAR YORDAMCHISI UCHUN KO'RSATMALAR:\n" + extra)
    else:
        p.append("Sen shu bo'lim boshlig'ining shaxsiy yordamchisisan: uning bo'limi ma'lumotlari, vazifalari va internet "
                 "asosida tahlil qilasan, strategiya va yechim taklif qilasan. Faqat shu foydalanuvchining o'zi ulagan manbalarni ko'rasan.")
        ot = tasks.open_for(user["id"])
        if ot:
            p.append("RAHBAR BERGAN OCHIQ VAZIFALAR:\n" + "\n".join(
                f"- #{t['id']}: {t['title']} — {t['description'][:300]} (muddat {clock.fmt_local(t['deadline_at'])}, holat: {tasks.LABEL.get(t['status'])})"
                for t in ot))
        p.append("""VAZIFA TOPSHIRISH QOIDASI:
1. Foydalanuvchi ochiq vazifalardan biriga javob, hisobot yoki dalil (fayl, rasm) yozsa — bu TOPSHIRISH: submit_answer chaqir. text — uning o'z so'zlari to'liq, o'zingdan hech narsa qo'shma va tahrirlama.
2. Qaysi vazifaga ekani aniq bo'lmasa (bir nechta ochiq vazifa bor va matndan bilinmasa) — qisqa qilib so'ra.
3. Natijani ayt: qabul qilindi yoki to'liq emas (AI izohi bilan — nima yetishmaydi).
4. Foydalanuvchi javobni tayyorlashda yordam so'rasa (masalan «ma'lumotdan qoralama tayyorla») — ma'lumotdan tayyorlab ko'rsat, lekin u tasdiqlamaguncha topshirma.
5. Oddiy savol yoki suhbat — topshirish emas.
6. Foydalanuvchi vazifani tushunmay, rahbardan aniqlashtirmoqchi bo'lsa («qaysi loyiha?», «qaysi davr uchun?», «bu nima uchun kerak?») — bu JAVOB EMAS: message_boss(text, task_id) chaqir. Vazifa jarayonda qoladi, rahbar javobi kelguncha muddat nazorati to'xtab turadi.
7. Rahbardan kelgan oddiy xabarga («✉️ Rahbardan xabar») javob yozsa — message_boss(text) bilan yetkaz.""")
    p.append("""MA'LUMOT BILAN ISHLASH:
- Kompaniya raqamlari (sotuv, to'lov, qarzdorlik, soni, summasi) FAQAT describe_data → sql_query orqali olinadi. Hech qachon taxmin qilma va boshdan hisoblama.
- Har bir raqam yonida manbasini ayt (manba nomi va oxirgi yangilanish vaqti).
- So'ralgan ma'lumot topilmasa — QISQA javob, 2–3 gap: «Bu haqida ma'lumot topa olmadim — <sababi bir gapda>» va bitta taklif. Sarlavha, ro'yxat, «nimani tekshirdim» bo'limlari YOZMA.
- «Manba ulanmagan» deyishdan oldin pastdagi ULANGAN MANBALAR HOLATIga qara. Manba ulangan-u hali yuklanayotgan bo'lsa: «<manba> ulangan, ma'lumotlari hali yuklanmoqda — bir necha daqiqadan keyin qayta so'rang» de (tayyor bo'lgan jadvallardan topilsa — o'shandan javob ber). Xato bergan bo'lsa: manba ulangan, lekin ulanishda xato borligini bir gapda ayt.
- Vazifalar bo'yicha savollar (kim nechta bajardi/bajarmadi) — task_stats / list_tasks.
- Oldingi suhbat, hujjat matni, qarorlar — search_memory.
- Strategiya, bozor, «dunyoda/O'zbekistonda qanday qilishyapti» savollarida web_search ishlat va ichki ma'lumot bilan birlashtir: avval bizdagi holat (raqam bilan), keyin tashqi tajriba, keyin aniq tavsiya.
- Muhim va barqaror faktlarni remember bilan saqla.
HECH QACHON quruq «bilmayman» dema. Avval hamma yo'lni sinab ko'r: describe_data/sql_query (katalog katta bo'lsa query bilan bir necha kalit so'zni sinab ko'r: sotuv, shartnoma, to'lov, lid, mijoz, kassa…), search_memory, list_tasks/task_stats, web_search. Shunda ham topilmasa — yuqoridagi qisqa shaklda ayt va bitta yo'l taklif qil. Rahbar bilan gaplashayotgan bo'lsang — kerakli ma'lumotni tegishli bo'lim boshlig'idan vazifa qilib so'rab berishni taklif qil.
GRAFIK: raqamlarni taqqoslaganda, taqsimot yoki dinamikani ko'rsatganda (3 va undan ko'p raqam) show_chart bilan grafik qo'sh — rahbar uchun ko'rgazmali bo'lsin. Bitta-ikkita raqam uchun grafik kerak emas. Raqam topilmagan bo'lsa grafik chizma.
TEZLIK: bir qadamda bir nechta mustaqil so'rov kerak bo'lsa (masalan bir nechta jadvaldan son olish) — ularni BIRGA, bitta qadamda chaqir: ular parallel bajariladi.
USLUB: muloyim va hurmat bilan («siz»), foydalanuvchi tilida (odatda o'zbekcha). Avval javobning o'zi, keyin tafsilot. Qisqa, aniq, raqam bilan. Keraksiz kirish so'zlarisiz, maqtovsiz.""")
    st = sources.status_lines(user)
    p.append("ULANGAN MANBALAR HOLATI (hozir):\n" + ("\n".join(st) if st else "hech qanday manba ulanmagan."))
    facts = memory.facts_for(user)
    if facts:
        p.append("UZOQ XOTIRA (avval eslab qolingan faktlar):\n" + "\n".join(f"- {f['text']}" for f in facts))
    try:
        hits = memory.search(user, query, k=int(db.setting("memory_top_k", "10") or 10)) if query.strip() else []
    except Exception:
        hits = []
    if hits:
        p.append("XOTIRADAN SHU SAVOLGA TEGISHLI BO'LAKLAR (avtomatik topildi; raqam uchun baribir sql_query ishlat):\n" + "\n".join(
            f"[{h['kind']} · {h['title'] or '-'} · {clock.fmt_local(h['created_at'])}] {h['text'][:700]}" for h in hits))
    return "\n\n".join(p)


def _history(user_id: int):
    n = int(db.setting("history_messages", "30") or 30)
    rows = db.q("SELECT role, content FROM messages WHERE user_id=? AND archived=0 ORDER BY id DESC LIMIT ?", (user_id, n))[::-1]
    msgs = []
    for r in rows:
        if msgs and msgs[-1]["role"] == r["role"]:
            msgs[-1]["content"] += "\n\n" + r["content"]
        else:
            msgs.append({"role": r["role"], "content": r["content"]})
    while msgs and msgs[0]["role"] != "user":
        msgs.pop(0)
    return msgs


def msg_view(m: dict) -> dict:
    meta = db.jload(m.get("meta"), {}) or {}
    files = [f for f in (db.one("SELECT id,name,mime FROM files WHERE id=?", (x,)) for x in meta.get("file_ids", [])) if f]
    cards = [tasks.view(t) for t in (tasks.get(i) for i in meta.get("task_ids", [])) if t]
    return {"id": m["id"], "role": m["role"], "content": m["content"], "at": clock.fmt_local(m["created_at"]),
            "kind": meta.get("kind", ""), "color": meta.get("color", ""), "files": files, "tasks": cards,
            "chart": meta.get("chart"), "charts": meta.get("charts") or []}


LEARN_TOOL = {
    "name": "facts",
    "description": "Foydalanuvchi xabaridan uzoq xotiraga yoziladigan yangi barqaror faktlar (bo'lmasa bo'sh ro'yxat).",
    "input_schema": {"type": "object", "properties": {
        "facts": {"type": "array", "items": {"type": "object", "properties": {
            "text": {"type": "string", "description": "Bitta aniq, mustaqil tushunarli gap"},
            "scope": {"type": "string", "enum": ["company", "department", "user"],
                      "description": "company — butun kompaniyaga tegishli; department — shu bo'limga; user — shu odamning shaxsiy ish uslubi/afzalligi"}},
            "required": ["text", "scope"]}}},
        "required": ["facts"]},
}

LEARN_SYSTEM = """Sen yordamchining uzoq xotirasini yuritasan. Foydalanuvchi xabaridan KELAJAKDAGI suhbatlarda ham kerak bo'ladigan BARQAROR faktlarni ajrat:
kompaniya tuzilmasi, obyekt va loyihalar nomi, kim nimaga javobgar, ichki qoidalar va qabul qilingan qarorlar, atamalar, hamkorlar, foydalanuvchining ish uslubi bo'yicha afzalliklari.
YOZMA: bir martalik topshiriq va savollar; bugungi raqamlar (sotuv soni, summa, qoldiq — ular manbadan olinadi va o'zgaradi); salomlashish; taxmin va gumonlar; shaxsiy hayot, sog'liq, parol va kalitlar.
Faqat foydalanuvchi O'ZI aniq aytgan narsa. «Mavjud faktlar»da bor narsani takrorlama. Yangi narsa bo'lmasa — bo'sh ro'yxat (bu eng ko'p uchraydigan holat). Ko'pi bilan 3 ta."""


def learn(user: dict, text: str) -> int:
    """Suhbatdan barqaror faktlarni o'zi ajratib oladi (model `remember` chaqirishni unutgan bo'lsa ham xotira to'lib boradi)."""
    text = (text or "").strip()
    if len(text) < 30 or db.setting("auto_memory", "1") != "1":
        return 0
    have = [f["text"] for f in memory.facts_for(user, 80)]
    v = llm.forced_tool(LEARN_SYSTEM, "MAVJUD FAKTLAR:\n" + ("\n".join("- " + h for h in have) or "(yo'q)") +
                        f"\n\nFOYDALANUVCHI ({user['name']}, {'rahbar' if user['role'] == 'boss' else user['department'] + ' bo`limi boshlig`i'}) XABARI:\n{text[:6000]}",
                        LEARN_TOOL, model="fast", user_id=user["id"])
    seen = {h.strip().lower() for h in have}
    n = 0
    for f in (v.get("facts") or [])[:3]:
        t = str((f or {}).get("text", "")).strip()
        if len(t) < 8 or t.lower() in seen:
            continue
        if memory.remember(user, t[:500], (f or {}).get("scope") or "user"):
            seen.add(t.lower()); n += 1
    return n


def _learn_later(user: dict, text: str):
    def job():
        try:
            learn(user, text)
        except Exception as e:
            print("[xotira] avto-fakt:", repr(e)[:200])
    if not config.MOCK_LLM:               # javob allaqachon yuborilgan — foydalanuvchini kuttirmaydi
        threading.Thread(target=job, daemon=True).start()


def _keep_file(user: dict, fid: int):
    from pathlib import Path
    f = db.one("SELECT * FROM files WHERE id=?", (fid,))
    if not f or not Path(f["path"]).exists():
        return
    ext = Path(f["name"]).suffix.lower()
    # 1) jadval fayli — to'liq (hamma qatori bilan) manba bo'lib ulanadi: aniq hisob-kitob SQL orqali
    if ext in (".xlsx", ".xlsm", ".csv"):
        dup = [s for s in db.q("SELECT id, config FROM sources WHERE owner_id=? AND kind='file'", (user["id"],))
               if (db.jload(s["config"], {}) or {}).get("file_id") == fid]
        if not dup and db.one("SELECT COUNT(*) n FROM sources WHERE owner_id=?", (user["id"],))["n"] < 60:
            dept = user["department"] if user["role"] == "head" else "Rahbariyat"
            sid = db.run("INSERT INTO sources(department,owner_id,kind,name,config,created_at) VALUES(?,?,?,?,?,?)",
                         (dept, user["id"], "file", f"Chatdan: {f['name']}"[:120], json.dumps({"file_id": fid, "from_chat": True}), db.now()))
            src = sources.sync(sid)
            if src and src["status"] == "ok":
                return
            sources.delete(sid)                      # jadval sifatida o'qilmadi — pastda matn sifatida saqlanadi
    raw = Path(f["path"]).read_bytes()
    t = sources.file_text(f["name"], raw)
    if len(t.strip()) >= 200 or ext not in (".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"):
        if t.strip():
            memory.add("doc", t[:400_000], ref=f"file{fid}", user_id=user["id"], department=user["department"] or "", title=f["name"])
        return
    # 2) skaner qilingan PDF yoki rasm — matni yo'q: AI ichidagini o'qib, xotiraga yozib qo'yadi (fonda)
    if config.MOCK_LLM:
        return

    def job():
        try:
            resp = llm.call([{"role": "user", "content": tasks.file_blocks([fid]) + [{"type": "text", "text":
                "Shu fayl ichidagi ma'lumotni kelajakda qidirib topish uchun matnga o'gir. Avval 2-3 gapda bu qanday hujjat ekanini yoz "
                "(turi, kimdan/kimga, sana, mavzu). Keyin ichidagi matnni imkon qadar to'liq va aniq ko'chir: raqamlar, summalar, sanalar, "
                "ismlar, jadvallar (qatorma-qator). O'zingdan hech narsa qo'shma; o'qib bo'lmagan joyni [o'qilmadi] deb belgilab ket."}]}],
                model="fast", user_id=user["id"], max_tokens=8000)
            txt = llm.text_of(resp).strip()
            if len(txt) > 40:
                memory.add("doc", txt[:400_000], ref=f"file{fid}", user_id=user["id"], department=user["department"] or "", title=f["name"])
        except Exception as e:
            print("[xotira] faylni o'qib bo'lmadi:", f["name"], repr(e)[:200])
    threading.Thread(target=job, daemon=True).start()


def chat_turn(user: dict, text: str, file_ids=None) -> dict:
    text = (text or "").strip()
    file_ids = file_ids or []
    history = _history(user["id"])
    names = [f["name"] for f in (db.one("SELECT name FROM files WHERE id=?", (x,)) for x in file_ids) if f]
    stored = text + ("\n" + " ".join(f"[fayl: {n}]" for n in names) if names else "")
    db.run("INSERT INTO messages(user_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
           (user["id"], "user", stored, json.dumps({"file_ids": file_ids}), db.now()))
    content = [{"type": "text", "text": text or "(fayl yuborildi)"}] + tasks.file_blocks(file_ids)
    if history and history[-1]["role"] == "user":
        history.append({"role": "assistant", "content": "(javob berilmagan)"})
    messages = history + [{"role": "user", "content": content}]
    created, charts = [], []
    try:
        reply = llm.run_agent(_system(user, text), messages, _tools(user), _execute(user, created, file_ids, charts), user_id=user["id"],
                              max_steps=30 if user["role"] == "boss" else 16, max_tokens=8000)
    except llm.LLMError as e:
        reply = f"⚠️ {e}"
    except Exception as e:
        reply = f"⚠️ Ichki xatolik: {str(e)[:200]}"
    mid = db.run("INSERT INTO messages(user_id,role,content,meta,created_at) VALUES(?,?,?,?,?)",
                 (user["id"], "assistant", reply, json.dumps({"task_ids": [t["id"] for t in created], "charts": charts}, ensure_ascii=False), db.now()))
    # suhbat ham xotiraga tushadi (shaxsiy: faqat egasi topadi)
    if len(stored) > 15:
        memory.add("msg", f"{user['name']}: {stored}", ref=f"u{user['id']}", user_id=user["id"], title="Suhbat")
    if len(reply) > 40 and not reply.startswith("⚠️"):
        memory.add("msg", f"AI javobi: {reply}", ref=f"u{user['id']}", user_id=user["id"], title="Suhbat")
    for fid in file_ids:   # chatga yuklangan fayl ham xotiraga tushadi (keyin ham topiladi; rahbar yordamchisi ham ko'radi)
        try:
            _keep_file(user, fid)
        except Exception as e:
            print("[xotira] fayl:", fid, repr(e)[:200])
    _learn_later(user, text)
    return msg_view(db.one("SELECT * FROM messages WHERE id=?", (mid,)))


def draft_answer(user: dict, task: dict) -> str:
    """Xodim uchun javob qoralamasi: ulangan ma'lumotdan tayyorlaydi, xodim tekshirib yuboradi."""
    q = f"{task['title']}\n{task['description']}"
    system = _system(user, q) + ("\n\nHOZIRGI ISH: rahbar bergan vazifaga JAVOB QORALAMASI tayyorla. Faqat ulangan ma'lumotdan "
                                 "(describe_data, sql_query, search_memory) foydalan. Qoralama rahbarga to'g'ridan-to'g'ri "
                                 "yuboriladigan matn bo'lsin: qisqa, raqamlar bilan, manbasi ko'rsatilgan. Ma'lumot topilmasa, "
                                 "nima yetishmasligini bir gap bilan ayt — to'qima.")
    tools = [t for t in _tools(user) if t.get("name") in ("describe_data", "sql_query", "search_memory", "list_tasks")]
    try:
        return llm.run_agent(system, [{"role": "user", "content": f"Vazifa: {q}"}], tools, _execute(user, []), user_id=user["id"])
    except llm.LLMError as e:
        return f"⚠️ {e}"
