"""Integratsiyalar: Google Sheets (havola), API (JSON), fayl (xlsx/csv/pdf/docx/txt).

Har bir manba ikki joyga tushadi:
  1) sources.db ichida jadval(lar) — AI aniq raqamlarni SQL bilan hisoblaydi (taxmin qilmaydi);
  2) xotira indeksi (bo'laklar) — matn bo'yicha qidiruv uchun.
"""
import csv
import hashlib
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import json
import re
import sqlite3
import zipfile
from pathlib import Path

import requests

from . import config, db, erp, memory, vault

MAX_ROWS_INDEX = 3000   # RAG uchun bo'laklanadigan qatorlar chegarasi (SQL hammasini ko'radi)


def data_conn():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DATA_DB_PATH, timeout=30)
    c.execute("PRAGMA journal_mode=WAL")
    return c


def _ident(s: str, used: set) -> str:
    s = re.sub(r"[^\w]+", "_", str(s or "").strip().lower(), flags=re.UNICODE).strip("_") or "ustun"
    if s[0].isdigit():
        s = "c_" + s
    base, i = s[:40], 2
    s = base
    while s in used:
        s = f"{base}_{i}"; i += 1
    used.add(s)
    return s


def _num(v):
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    if s == "":
        return None
    t = s.replace("\u00a0", "").replace(" ", "")
    if re.fullmatch(r"-?\d+", t):
        return int(t)
    if re.fullmatch(r"-?\d+[.,]\d+", t):
        return float(t.replace(",", "."))
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", t):
        return float(t.replace(",", ""))
    return s


def _clean_rows(rows):
    rows = [[("" if v is None else v) for v in r] for r in rows]
    rows = [r for r in rows if any(str(v).strip() for v in r)]
    if not rows:
        return [], []
    width = max(len(r) for r in rows)
    # sarlavha: birinchi yetarlicha to'ldirilgan qator
    hi = 0
    for i, r in enumerate(rows[:10]):
        if sum(1 for v in r if str(v).strip()) >= max(2, width // 2):
            hi = i; break
    used = set()
    header = [_ident(v if str(v).strip() else f"ustun_{j + 1}", used) for j, v in enumerate(rows[hi] + [""] * (width - len(rows[hi])))]
    body = [(r + [""] * (width - len(r)))[:width] for r in rows[hi + 1:]]
    return header, body


def _store_table(sid: int, idx: int, label: str, header, body):
    name = f"src{sid}_{idx}"
    c = data_conn()
    try:
        c.execute(f'DROP TABLE IF EXISTS "{name}"')
        c.execute(f'CREATE TABLE "{name}" (%s)' % ", ".join(f'"{h}"' for h in header))
        c.executemany(f'INSERT INTO "{name}" VALUES (%s)' % ",".join("?" * len(header)),
                      [[_num(v) for v in r] for r in body])
        c.commit()
    finally:
        c.close()
    return {"table": name, "label": label, "columns": header, "rows": len(body)}


def _index_table(src, label, header, body):
    title = f"{src['name']} — {label}" if label else src["name"]
    step = 15
    for i in range(0, min(len(body), MAX_ROWS_INDEX), step):
        lines = []
        for r in body[i:i + step]:
            lines.append(" | ".join(f"{h}: {v}" for h, v in zip(header, r) if str(v).strip()))
        memory.add("doc", "\n".join(lines), ref=f"src{src['id']}", user_id=src["owner_id"], title=title, split=False)


def _drop_tables(sid: int, tables):
    c = data_conn()
    try:
        for t in tables or []:
            c.execute(f'DROP TABLE IF EXISTS "{t["table"]}"')
        c.commit()
    finally:
        c.close()


# ---------- o'qish: turli formatlar ----------
def xlsx_sheets(raw: bytes):
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        out.append((ws.title, rows))
    return out


def csv_rows(raw: bytes):
    text = raw.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except Exception:
        dialect = csv.excel
    return [r for r in csv.reader(io.StringIO(text), dialect)]


def file_text(name: str, raw: bytes) -> str:
    """Matnli ko'rinish (chatga biriktirilgan fayl yoki hujjat manbasi uchun)."""
    ext = Path(name).suffix.lower()
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)
        if ext == ".docx":
            xml = zipfile.ZipFile(io.BytesIO(raw)).read("word/document.xml").decode("utf-8", "replace")
            xml = re.sub(r"</w:p>", "\n", xml)
            return re.sub(r"<[^>]+>", "", xml)
        if ext in (".xlsx", ".xlsm"):
            parts = []
            for title, rows in xlsx_sheets(raw):
                h, b = _clean_rows(rows)
                parts.append(f"## {title}\n" + " | ".join(h) + "\n" + "\n".join(" | ".join(str(v) for v in r) for r in b[:400]))
            return "\n\n".join(parts)
        if ext == ".csv":
            h, b = _clean_rows(csv_rows(raw))
            return " | ".join(h) + "\n" + "\n".join(" | ".join(str(v) for v in r) for r in b[:400])
        if ext in (".txt", ".md", ".json", ".log", ".xml", ".html", ".py", ".sql", ".yml", ".yaml"):
            return raw.decode("utf-8", errors="replace")
    except Exception as e:
        return f"[faylni o'qib bo'lmadi: {e}]"
    return ""


def _gsheet_id(url: str):
    m = re.search(r"/spreadsheets/d/([\w-]+)", url or "")
    return m.group(1) if m else None


def _find_records(obj, depth=0):
    """JSON ichidan [ {..}, {..} ] ro'yxatini topadi."""
    if isinstance(obj, list) and obj and all(isinstance(x, dict) for x in obj[:20]):
        return obj
    if isinstance(obj, dict) and depth < 4:
        best = None
        for v in obj.values():
            r = _find_records(v, depth + 1)
            if r and (best is None or len(r) > len(best)):
                best = r
        return best
    return None


def _flat(d, prefix=""):
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flat(v, key + "_"))
        elif isinstance(v, list):
            out[key] = json.dumps(v, ensure_ascii=False)[:500]
        else:
            out[key] = v
    return out


# ---------- sinxronlash ----------
ERP_WORKERS = 6
_erp_lock = threading.Lock()
_running = set()          # hozir to'liq yuklanayotgan ERP manbalari (id)
_run_lock = threading.Lock()
_only_locks = {}          # manba id -> so'rov oldidagi yangilash uchun qulf


def _age(ts) -> float:
    try:
        return (db.parse(db.now()) - db.parse(ts)).total_seconds() if ts else 1e9
    except Exception:
        return 1e9


def _sync_erp(src: dict, only=None):
    """ERP manbasi: har ro'yxat alohida jadval. only — faqat shu jadvallarni yangilash (AI so'rov paytida)."""
    sid = src["id"]
    with _run_lock:
        if sid in _running:              # to'liq yuklanish ketyapti — ustiga yozmaymiz
            return src
        if only is None:
            _running.add(sid)
    try:
        if only is not None:
            # so'rov oldidagi yangilash: bir manba uchun navbat bilan (parallel SQL so'rovlar bir-birining yozuvini bosib ketmasin)
            with _only_locks.setdefault(sid, threading.Lock()):
                return _sync_erp_run(db.one("SELECT * FROM sources WHERE id=?", (sid,)) or src, only)
        return _sync_erp_run(src, only)
    finally:
        if only is None:
            _running.discard(sid)


def _sync_erp_run(src: dict, only=None):
    sid = src["id"]
    cfg = db.jload(src["config"], {})
    old = {t.get("path"): t for t in db.jload(src["tables"], []) if t.get("path")}
    eps = cfg.get("endpoints", [])
    try:
        base = cfg["base_url"]
        box = [erp.login(base, cfg["recipe"], cfg["login"], vault.dec(cfg.get("password", "")))]
    except Exception as e:               # ERP'ga kirib bo'lmadi — holat «xato» bo'ladi, «yuklanmoqda»da qotib qolmaydi
        if only is None:
            db.run("UPDATE sources SET status='error', error=?, last_sync=? WHERE id=?", ("ERP'ga kirib bo'lmadi: " + str(e)[:400], db.now(), sid))
        return db.one("SELECT * FROM sources WHERE id=?", (sid,))
    stamp = db.now()
    first = only is None and (src["status"] == "syncing" or not old)   # birinchi yuklanish: tayyor bo'lgan jadvallar darhol ko'rinadi
    if first:
        db.run("UPDATE sources SET status='syncing', error=? WHERE id=?", (f"Yuklanmoqda: 0/{len(eps)} ro'yxat", sid))

    def one(item):
        idx, ep = item
        prev = old.get(ep["path"])
        if only is not None and (not prev or prev["table"] not in only):
            return prev, None
        try:
            try:
                recs, raw = erp.fetch_all(base, box[0], ep, _find_records)
            except PermissionError:          # token eskirdi — qayta kiramiz
                with _erp_lock:
                    box[0] = erp.login(base, cfg["recipe"], cfg["login"], vault.dec(cfg.get("password", "")))
                recs, raw = erp.fetch_all(base, box[0], ep, _find_records)
            if recs is None and isinstance(raw, dict):
                recs = [raw]                 # ro'yxat emas — bitta umumiy ko'rsatkichlar obyekti
            flat = [_flat(x) for x in (recs or []) if isinstance(x, dict)]
            cols = []
            for x in flat:
                for k in x:
                    if k not in cols:
                        cols.append(k)
            if not flat or not cols:
                if prev:
                    _drop_tables(sid, [prev])
                return None, None
            rows = [cols] + [[x.get(c, "") for c in cols] for x in flat]
            digest = hashlib.sha1(json.dumps(rows, ensure_ascii=False, default=str).encode()).hexdigest()
            if prev and prev.get("digest") == digest:
                return {**prev, "synced": stamp}, None
            header, body = _clean_rows(rows)
            if not header or not body:
                return None, None
            t = _store_table(sid, idx + 1, ep["label"], header, body)
            t.update(digest=digest, synced=stamp, path=ep["path"], tag=ep.get("tag", ""))
            return t, None
        except Exception as e:
            return prev, f"{ep['label']}: {str(e)[:100]}"

    try:
        results, flushed = [], time.time()
        with ThreadPoolExecutor(ERP_WORKERS) as ex:
            for res in ex.map(one, list(enumerate(eps))):
                results.append(res)
                if first and len(results) < len(eps) and time.time() - flushed > 8:
                    flushed = time.time()
                    part = [t for t, _ in results if t]
                    db.run("UPDATE sources SET status='syncing', error=?, tables=?, rows=? WHERE id=?",
                           (f"Yuklanmoqda: {len(results)}/{len(eps)} ro'yxat", json.dumps(part, ensure_ascii=False), sum(t["rows"] for t in part), sid))
        tables = [t for t, _ in results if t]
        warns = [w for _, w in results if w]
        if not tables:
            raise ValueError("; ".join(warns)[:480] or "ERP'dan ma'lumot kelmadi")
        note = (f"{len(warns)} ta ro'yxat o'qilmadi (masalan: " + "; ".join(warns[:3])[:380] + ")") if warns else ""
        # xotiraga faqat katalog tushadi (qaysi jadvalda nima bor) — qatorlar SQL orqali o'qiladi
        cat = hashlib.sha1(json.dumps([(t["table"], t["label"], t["columns"]) for t in tables], ensure_ascii=False).encode()).hexdigest()
        if db.setting(f"src_hash_{sid}") != cat:
            memory.delete_ref("doc", f"src{sid}")
            for t in tables:
                memory.add("doc", f"ERP jadvali «{t['label']}» ({t.get('tag', '')}) — SQL jadval nomi {t['table']}. Ustunlar: " + ", ".join(t["columns"][:60]),
                           ref=f"src{sid}", user_id=src["owner_id"], title=f"{src['name']} — {t['label']}", split=False)
            db.set_setting(f"src_hash_{sid}", cat)
        fields = "status='ok', error=?, tables=?, rows=?" + ("" if only is not None else ", last_sync=?")
        args = [note, json.dumps(tables, ensure_ascii=False), sum(t["rows"] for t in tables)] + ([] if only is not None else [stamp])
        db.run(f"UPDATE sources SET {fields} WHERE id=?", args + [sid])
    except Exception as e:
        if only is None:
            db.run("UPDATE sources SET status='error', error=?, last_sync=? WHERE id=?", (str(e)[:500], db.now(), sid))
    return db.one("SELECT * FROM sources WHERE id=?", (sid,))


def sync(sid: int):
    src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
    if not src:
        return None
    if src["kind"] == "erp":
        return _sync_erp(src)
    cfg = db.jload(src["config"], {})
    old_tables = db.jload(src["tables"], [])
    try:
        tables, texts, warnings = [], [], []   # texts: [(sarlavha, matn)]
        sheets = []              # [(nom, qatorlar)]
        if src["kind"] == "gsheet":
            gid = _gsheet_id(cfg.get("url", ""))
            if not gid:
                raise ValueError("Google Sheets havolasi noto'g'ri")
            r = requests.get(f"https://docs.google.com/spreadsheets/d/{gid}/export?format=xlsx", timeout=60)
            if r.status_code != 200 or r.content[:2] != b"PK":
                raise ValueError("Jadvalni o'qib bo'lmadi. Ulashish: «Havolasi bor har kim — Ko'ruvchi» qilib qo'ying.")
            sheets = xlsx_sheets(r.content)
        elif src["kind"] == "api":
            headers = {}
            if cfg.get("header_name") and cfg.get("header_value"):
                headers[cfg["header_name"]] = cfg["header_value"]
            r = requests.get(cfg.get("url", ""), headers=headers, timeout=60)
            r.raise_for_status()
            try:
                data = r.json()
            except Exception:
                data = None
            recs = _find_records(data) if data is not None else None
            if recs:
                flat = [_flat(x) for x in recs]
                cols = []
                for x in flat:
                    for k in x:
                        if k not in cols:
                            cols.append(k)
                sheets = [("api", [cols] + [[x.get(c, "") for c in cols] for x in flat])]
            else:
                texts.append((src["name"], json.dumps(data, ensure_ascii=False, indent=1) if data is not None else r.text))
        elif src["kind"] == "file":
            f = db.one("SELECT * FROM files WHERE id=?", (cfg.get("file_id"),))
            if not f:
                raise ValueError("Fayl topilmadi")
            raw = Path(f["path"]).read_bytes()
            ext = Path(f["name"]).suffix.lower()
            if ext in (".xlsx", ".xlsm"):
                sheets = xlsx_sheets(raw)
            elif ext == ".csv":
                sheets = [("csv", csv_rows(raw))]
            else:
                t = file_text(f["name"], raw)
                if not t.strip():
                    raise ValueError("Bu fayl turidan matn olib bo'lmadi (xlsx, csv, pdf, docx, txt yuklang)")
                texts.append((f["name"], t))
        else:
            raise ValueError("Noma'lum manba turi")

        # O'zgarmagan bo'lsa hech narsa qayta yozilmaydi (tez-tez sinxronlashda baza va embedding xarajatini tejaydi)
        digest = hashlib.sha1(json.dumps([sheets, texts], ensure_ascii=False, default=str, sort_keys=True).encode()).hexdigest()
        note = "; ".join(warnings)[:480]
        if src["status"] == "ok" and old_tables and db.setting(f"src_hash_{sid}") == digest:
            db.run("UPDATE sources SET error=?, last_sync=? WHERE id=?", (note, db.now(), sid))
            return db.one("SELECT * FROM sources WHERE id=?", (sid,))
        # Xotira (RAG) indeksi: fayl — har safar; jonli manbalar — ko'pi bilan soatiga bir marta (raqamlar baribir SQL orqali olinadi)
        last_idx = float(db.setting(f"src_indexed_{sid}", "0") or 0)
        reindex = src["kind"] == "file" or time.time() - last_idx > 3600
        _drop_tables(sid, old_tables)
        if reindex:
            memory.delete_ref("doc", f"src{sid}")
        total = 0
        for i, (label, rows) in enumerate(sheets):
            header, body = _clean_rows(rows)
            if not header or not body:
                continue
            tables.append(_store_table(sid, i + 1, label, header, body))
            if reindex:
                _index_table(src, label, header, body)
            total += len(body)
        if reindex:
            for title, t in texts:
                memory.add("doc", t[:400_000], ref=f"src{sid}", user_id=src["owner_id"], title=title)
            db.set_setting(f"src_indexed_{sid}", str(time.time()))
        if not tables and not texts:
            raise ValueError("Manbada ma'lumot topilmadi (bo'sh)")
        db.set_setting(f"src_hash_{sid}", digest)
        db.run("UPDATE sources SET status='ok', error=?, tables=?, rows=?, last_sync=? WHERE id=?",
               (note, json.dumps(tables, ensure_ascii=False), total, db.now(), sid))
    except Exception as e:
        db.run("UPDATE sources SET status='error', error=?, last_sync=? WHERE id=?", (str(e)[:500], db.now(), sid))
    return db.one("SELECT * FROM sources WHERE id=?", (sid,))


def delete(sid: int):
    src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
    if not src:
        return
    _drop_tables(sid, db.jload(src["tables"], []))
    memory.delete_ref("doc", f"src{sid}")
    db.run("DELETE FROM sources WHERE id=?", (sid,))


def visible(user: dict):
    """Manba faqat uni ulagan odamga (va uning AI yordamchisiga) ko'rinadi. Administrator ro'yxatni boshqaruv uchun ko'radi."""
    if user["role"] == "admin":
        return db.q("SELECT * FROM sources ORDER BY department, id")
    return db.q("SELECT * FROM sources WHERE owner_id=? ORDER BY id", (user["id"],))


def readable(user: dict):
    """AI qaysi manbalardan O'QIY oladi: xodim — faqat o'zi ulaganidan; rahbar — hamma bo'limlar ulaganidan
    (rahbar ularni ro'yxatda ko'rmaydi va boshqara olmaydi, lekin yordamchisi ma'lumotni olib keladi)."""
    if user["role"] in ("boss", "admin"):
        return db.q("SELECT * FROM sources ORDER BY department, id")
    return db.q("SELECT * FROM sources WHERE owner_id=? ORDER BY id", (user["id"],))


def migrate_private():
    """Eski (bo'lim bo'yicha ko'rinadigan) xotira bo'laklarini egasiga shaxsiy qiladi."""
    for s in db.q("SELECT id, owner_id FROM sources"):
        db.run("UPDATE chunks SET user_id=?, department='' WHERE kind='doc' AND ref=? AND user_id IS NULL", (s["owner_id"], f"src{s['id']}"))


def public(src: dict) -> dict:
    cfg = db.jload(src["config"], {})
    safe = {k: v for k, v in cfg.items() if k not in ("header_value", "password", "recipe", "endpoints")}
    if cfg.get("header_value"):
        safe["header_value"] = "••••"
    if src["kind"] == "erp":
        safe["endpoints"] = [e["label"] for e in cfg.get("endpoints", [])]
    owner = db.one("SELECT name FROM users WHERE id=?", (src["owner_id"],)) or {}
    return {"owner": owner.get("name", ""),
            **{k: src[k] for k in ("id", "department", "kind", "name", "status", "error", "rows", "last_sync", "created_at")},
            "config": safe, "tables": db.jload(src["tables"], [])}


def status_lines(user: dict):
    """AI ko'rsatmasiga: qaysi manbalar ulangan va holati qanday (ulangan-u, lekin hali yuklanayotgan yoki xato bergan manba «yo'q» deb aytilmasin)."""
    owners = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users")}
    kinds = {"erp": "ERP", "gsheet": "Google Sheets", "api": "API", "file": "fayl"}
    out = []
    for s in readable(user):
        n = len(db.jload(s["tables"], []))
        if s["status"] == "syncing":
            st = f"HALI YUKLANMOQDA ({s['error'] or 'boshlandi'}); hozircha {n} ta jadval tayyor"
        elif s["status"] == "error":
            st = "XATO: " + (s["error"] or "noma'lum")[:200]
        else:
            st = f"tayyor, {n} ta jadval, {s['rows'] or 0} qator, oxirgi yangilanish {clock_fmt(s['last_sync'])}"
        out.append(f"- «{s['name']}» ({kinds.get(s['kind'], s['kind'])}; {s['department'] or 'bo`limsiz'}; ulagan: {owners.get(s['owner_id'], '—')}) — {st}")
    return out


# ---------- AI uchun: jadvallar ro'yxati va faqat-o'qish SQL ----------
def allowed_tables(user: dict):
    out = {}
    owners = {u["id"]: u["name"] for u in db.q("SELECT id, name FROM users")}
    for s in readable(user):
        if s["status"] not in ("ok", "syncing"):
            continue
        for t in db.jload(s["tables"], []):
            out[t["table"]] = {**t, "source": s["name"], "source_id": s["id"], "kind": s["kind"], "department": s["department"],
                               "owner": owners.get(s["owner_id"], ""), "last_sync": t.get("synced") or s["last_sync"]}
    return out


def describe_data(user: dict, tables=None, query: str = "", department: str = ""):
    """Jadvallar haqida. Kam bo'lsa — to'liq (ustun + namuna). Ko'p bo'lsa — katalog yoki manbalar xulosasi; keyin toraytiriladi."""
    tabs = allowed_tables(user)
    if not tabs:
        st = status_lines(user)
        return {"tables": [], "note": ("Hozircha o'qiladigan jadval yo'q. Manbalar holati:\n" + "\n".join(st)) if st else "Hech qanday manba ulanmagan."}
    dep = (department or "").strip().lower()
    if dep:
        tabs = {n: t for n, t in tabs.items() if dep in (t["department"] or "").lower()}
        if not tabs:
            return {"tables": [], "note": f"«{department}» bo'limi hech qanday manba ulamagan."}
    q = (query or "").strip().lower()
    if q:
        tabs = {n: t for n, t in tabs.items() if q in f"{n} {t['label']} {t.get('tag', '')} {t.get('path', '')} {' '.join(t['columns'])}".lower()}
        if not tabs:
            return {"tables": [], "note": f"«{query}» bo'yicha jadval topilmadi. Boshqa kalit so'z bilan urinib ko'ring yoki katalogni so'rang."}
    want = [str(x) for x in (tables or []) if str(x) in tabs][:15]
    if not want and len(tabs) > 150:
        groups = {}
        for t in tabs.values():
            g = groups.setdefault(t["source_id"], {"manba": t["source"], "bolim": t["department"], "ulagan": t["owner"], "jadvallar": 0, "qatorlar": 0, "guruhlar": set()})
            g["jadvallar"] += 1; g["qatorlar"] += t["rows"]
            if t.get("tag"):
                g["guruhlar"].add(t["tag"])
        return {"sources": [{**g, "guruhlar": sorted(g["guruhlar"])[:40]} for g in groups.values()],
                "note": f"Jami {len(tabs)} ta jadval — juda ko'p. describe_data(department='bo'lim nomi') yoki describe_data(query='kalit so'z') "
                        "bilan toraytiring (masalan: sotuv, to'lov, qarz, lead, xodim, shartnoma)."}
    if not want and len(tabs) > 25:
        return {"catalog": [{"table": n, "nom": t["label"], "guruh": t.get("tag", ""), "bolim": t["department"], "qatorlar": t["rows"]}
                            for n, t in tabs.items()],
                "note": f"{len(tabs)} ta jadval bor. Ustunlar va namunaviy qatorlar uchun keraklilarini describe_data(tables=[...]) bilan so'rang "
                        "(bir martada 15 tagacha), yoki query/department bilan toraytiring."}
    names = want or list(tabs)
    c = data_conn()
    out = []
    try:
        for name in names:
            t = tabs[name]
            try:
                sample = c.execute(f'SELECT * FROM "{name}" LIMIT 3').fetchall()
            except Exception:
                sample = []
            out.append({"table": name, "manba": t["source"], "varaq": t["label"], "bolim": t["department"], "ulagan": t["owner"],
                        "qatorlar": t["rows"], "ustunlar": t["columns"], "namuna": [list(r) for r in sample],
                        "oxirgi_yangilanish": clock_fmt(t["last_sync"])})
    finally:
        c.close()
    return {"tables": out}


def clock_fmt(ts):
    from . import clock
    return clock.fmt_local(ts) if ts else ""


def refresh_for_sql(user: dict, sql: str, max_age: int = 60):
    """SQL so'rovda ishlatilayotgan ERP jadvallari eskirgan bo'lsa — aynan o'shalarni so'rov oldidan yangilaydi."""
    need = {}
    for name, t in allowed_tables(user).items():
        if t.get("kind") == "erp" and name in (sql or "") and _age(t.get("synced")) > max_age:
            need.setdefault(t["source_id"], set()).add(name)
    for sid, names in need.items():
        src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
        if src:
            _sync_erp(src, only=names)


def sql_query(user: dict, sql: str, limit: int = 200):
    """Faqat SELECT, faqat shu foydalanuvchiga ruxsat etilgan jadvallar (SQLite authorizer bilan majburlanadi)."""
    tabs = allowed_tables(user)
    sql = (sql or "").strip().rstrip(";")
    if not re.match(r"(?is)^\s*(select|with)\b", sql):
        return {"error": "Faqat SELECT so'rovi mumkin."}
    c = sqlite3.connect(f"file:{config.DATA_DB_PATH}?mode=ro", uri=True, timeout=15)

    def auth(action, a1, a2, dbname, trig):
        if action == sqlite3.SQLITE_SELECT or action == sqlite3.SQLITE_FUNCTION:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ:
            return sqlite3.SQLITE_OK if a1 in tabs else sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_DENY

    try:
        c.set_authorizer(auth)
        cur = c.execute(sql)
        cols = [d[0] for d in cur.description or []]
        rows = cur.fetchmany(limit + 1)
        more = len(rows) > limit
        return {"columns": cols, "rows": [list(r) for r in rows[:limit]], "truncated": more,
                "sources": sorted({tabs[t]["source"] for t in tabs if t in sql})}
    except Exception as e:
        return {"error": str(e)[:300], "hint": "describe_data bilan jadval va ustun nomlarini tekshiring."}
    finally:
        c.close()


def refresh_stale(user: dict, max_age: int = 90, budget: float = 25.0):
    """AI savol berayotgan paytda jonli manbalarni (ERP, API, Sheets) yangilab oladi — javobdagi raqam shu daqiqaniki bo'lsin."""
    start = time.time()
    for s in readable(user):
        if s["kind"] not in ("api", "gsheet") or time.time() - start > budget:
            continue
        try:
            age = (db.parse(db.now()) - db.parse(s["last_sync"])).total_seconds() if s["last_sync"] else 1e9
        except Exception:
            age = 1e9
        if age > max_age:
            sync(s["id"])
