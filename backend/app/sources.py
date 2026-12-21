"""Integratsiyalar: Google Sheets (havola), API (JSON), fayl (xlsx/csv/pdf/docx/txt).

Har bir manba ikki joyga tushadi:
  1) sources.db ichida jadval(lar) — AI aniq raqamlarni SQL bilan hisoblaydi (taxmin qilmaydi);
  2) xotira indeksi (bo'laklar) — matn bo'yicha qidiruv uchun.
"""
import csv
import hashlib
import io
import time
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
        memory.add("doc", "\n".join(lines), ref=f"src{src['id']}", department=src["department"], title=title, split=False)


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
def sync(sid: int):
    src = db.one("SELECT * FROM sources WHERE id=?", (sid,))
    if not src:
        return None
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
        elif src["kind"] == "erp":
            base, user, pw = cfg["base_url"], cfg["login"], vault.dec(cfg.get("password", ""))
            token = erp.login(base, cfg["recipe"], user, pw)
            for ep in cfg.get("endpoints", []):
                try:
                    try:
                        recs, raw = erp.fetch_all(base, token, ep, _find_records)
                    except PermissionError:      # token eskirdi — qayta kiramiz
                        token = erp.login(base, cfg["recipe"], user, pw)
                        recs, raw = erp.fetch_all(base, token, ep, _find_records)
                    if recs is None and isinstance(raw, dict):
                        recs = [raw]             # ro'yxat emas, bitta umumiy ko'rsatkichlar obyekti
                    if not recs:
                        continue
                    flat = [_flat(x) for x in recs if isinstance(x, dict)]
                    cols = []
                    for x in flat:
                        for k in x:
                            if k not in cols:
                                cols.append(k)
                    if cols:
                        sheets.append((ep["label"], [cols] + [[x.get(c, "") for c in cols] for x in flat]))
                except Exception as e:
                    warnings.append(f"{ep['label']}: {str(e)[:120]}")
            if not sheets and warnings:
                raise ValueError("; ".join(warnings)[:480])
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
                memory.add("doc", t[:400_000], ref=f"src{sid}", department=src["department"], title=title)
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
    if user["role"] in ("boss", "admin"):
        return db.q("SELECT * FROM sources ORDER BY department, id")
    return db.q("SELECT * FROM sources WHERE department=? ORDER BY id", (user["department"],))


def public(src: dict) -> dict:
    cfg = db.jload(src["config"], {})
    safe = {k: v for k, v in cfg.items() if k not in ("header_value", "password", "recipe", "endpoints")}
    if cfg.get("header_value"):
        safe["header_value"] = "••••"
    if src["kind"] == "erp":
        safe["endpoints"] = [e["label"] for e in cfg.get("endpoints", [])]
    return {**{k: src[k] for k in ("id", "department", "kind", "name", "status", "error", "rows", "last_sync", "created_at")},
            "config": safe, "tables": db.jload(src["tables"], [])}


# ---------- AI uchun: jadvallar ro'yxati va faqat-o'qish SQL ----------
def allowed_tables(user: dict):
    out = {}
    for s in visible(user):
        if s["status"] != "ok":
            continue
        for t in db.jload(s["tables"], []):
            out[t["table"]] = {**t, "source": s["name"], "department": s["department"], "last_sync": s["last_sync"]}
    return out


def describe_data(user: dict):
    tabs = allowed_tables(user)
    if not tabs:
        return {"tables": [], "note": "Ulangan jadvalli manba yo'q."}
    c = data_conn()
    out = []
    try:
        for name, t in tabs.items():
            try:
                sample = c.execute(f'SELECT * FROM "{name}" LIMIT 3').fetchall()
            except Exception:
                sample = []
            out.append({"table": name, "manba": t["source"], "varaq": t["label"], "bolim": t["department"],
                        "qatorlar": t["rows"], "ustunlar": t["columns"], "namuna": [list(r) for r in sample],
                        "oxirgi_yangilanish": t["last_sync"]})
    finally:
        c.close()
    return {"tables": out}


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
    for s in visible(user):
        if s["kind"] not in ("erp", "api", "gsheet") or time.time() - start > budget:
            continue
        try:
            age = (db.parse(db.now()) - db.parse(s["last_sync"])).total_seconds() if s["last_sync"] else 1e9
        except Exception:
            age = 1e9
        if age > max_age:
            sync(s["id"])
