"""Xotira: bitta indeks (hujjat bo'laklari, suhbatlar, vazifalar, faktlar).

Qidiruv gibrid: vektor (kosinus) + to'liq matn (FTS5/BM25), natijalar RRF bilan birlashtiriladi.
Embedding provayderi: openai | ollama | hash (kalitsiz ishlaydigan zaxira, sifat pastroq).
Ruxsat qidiruv ichida tekshiriladi: bo'lim boshlig'i faqat o'z bo'limi va o'z suhbatini ko'radi.
"""
import hashlib
import re
import threading
import time

import numpy as np
import requests

from . import db

HASH_DIM = 768
_lock = threading.Lock()
_cache = {"model": None, "ids": None, "mat": None, "count": -1}
_wake = threading.Event()


# ---------- embedding provayderlari ----------
def provider() -> str:
    p = db.setting("embed_provider", "auto")
    if p == "auto":
        return "openai" if db.setting("openai_api_key") else "hash"
    return p


def model_name() -> str:
    p = provider()
    if p == "openai":
        return "openai:" + db.setting("openai_embed_model")
    if p == "ollama":
        return "ollama:" + db.setting("ollama_embed_model")
    return "hash:v1"


def _hash_embed(texts):
    out = np.zeros((len(texts), HASH_DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        t = " " + re.sub(r"\s+", " ", t.lower()) + " "
        words = re.findall(r"[\w'ʻ’]+", t)
        feats = words + [t[j:j + 3] for j in range(len(t) - 2)]
        for f in feats:
            h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "little")
            out[i, h % HASH_DIM] += 1.0 if (h >> 60) & 1 else -1.0
    return out


def embed(texts):
    """-> (np.ndarray [n, d] normallashtirilgan, model_name)."""
    p = provider()
    texts = [(t or " ")[:6000] for t in texts]
    if p == "openai":
        r = requests.post("https://api.openai.com/v1/embeddings", timeout=60,
                          headers={"Authorization": "Bearer " + db.setting("openai_api_key")},
                          json={"model": db.setting("openai_embed_model"), "input": texts, "dimensions": 1024})
        r.raise_for_status()
        arr = np.array([d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])], dtype=np.float32)
    elif p == "ollama":
        r = requests.post(db.setting("ollama_url").rstrip("/") + "/api/embed", timeout=120,
                          json={"model": db.setting("ollama_embed_model"), "input": texts})
        r.raise_for_status()
        arr = np.array(r.json()["embeddings"], dtype=np.float32)
    else:
        arr = _hash_embed(texts)
    norm = np.linalg.norm(arr, axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    return arr / norm, model_name()


# ---------- yozish ----------
def chunk_text(text: str, size: int = 1200, overlap: int = 150):
    text = (text or "").strip()
    if len(text) <= size:
        return [text] if text else []
    parts, buf = [], ""
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        while len(para) > size:
            if buf:
                parts.append(buf); buf = ""
            parts.append(para[:size]); para = para[size - overlap:]
        if len(buf) + len(para) + 2 > size and buf:
            parts.append(buf); buf = buf[-overlap:] + "\n" + para
        else:
            buf = (buf + "\n\n" + para).strip()
    if buf:
        parts.append(buf)
    return parts


def add(kind: str, text: str, *, ref: str = "", department: str = "", user_id=None, title: str = "", split=True):
    pieces = chunk_text(text) if split else [text.strip()]
    ids = []
    for p in pieces:
        if not p:
            continue
        cid = db.run("INSERT INTO chunks(kind,ref,department,user_id,title,text,created_at) VALUES(?,?,?,?,?,?,?)",
                     (kind, ref, department or "", user_id, title, p, db.now()))
        db.run("INSERT INTO chunks_fts(rowid,text,title) VALUES(?,?,?)", (cid, p, title))
        ids.append(cid)
    _wake.set()
    return ids


def delete_ref(kind: str, ref: str):
    rows = db.q("SELECT id FROM chunks WHERE kind=? AND ref=?", (kind, ref))
    for r in rows:
        db.run("DELETE FROM chunks_fts WHERE rowid=?", (r["id"],))
    db.run("DELETE FROM chunks WHERE kind=? AND ref=?", (kind, ref))
    with _lock:
        _cache["count"] = -1


def index_pending(limit_batches: int = 50) -> int:
    """Embedding'i yo'q (yoki boshqa model bilan qilingan) bo'laklarni indekslaydi."""
    done = 0
    m = model_name()
    for _ in range(limit_batches):
        rows = db.q("SELECT id, title, text FROM chunks WHERE emb IS NULL OR emb_model<>? LIMIT 64", (m,))
        if not rows:
            break
        arr, used = embed([(r["title"] + "\n" + r["text"]).strip() for r in rows])
        for r, v in zip(rows, arr):
            db.run("UPDATE chunks SET emb=?, emb_model=? WHERE id=?", (v.tobytes(), used, r["id"]))
        done += len(rows)
    if done:
        with _lock:
            _cache["count"] = -1
    return done


def worker():
    """Fon oqimi: yangi bo'laklarni indekslaydi."""
    while True:
        _wake.wait(timeout=20)
        _wake.clear()
        try:
            index_pending()
        except Exception as e:  # provayder ishlamasa FTS baribir ishlaydi
            print("[memory] indekslash xatosi:", repr(e)[:200])
            time.sleep(10)


def start_worker():
    threading.Thread(target=worker, daemon=True).start()


def reindex_all():
    db.run("UPDATE chunks SET emb=NULL, emb_model=''")
    with _lock:
        _cache["count"] = -1
    _wake.set()


def stats():
    m = model_name()
    return {
        "provider": provider(), "model": m,
        "chunks": db.one("SELECT COUNT(*) n FROM chunks")["n"],
        "indexed": db.one("SELECT COUNT(*) n FROM chunks WHERE emb IS NOT NULL AND emb_model=?", (m,))["n"],
        "by_kind": {r["kind"]: r["n"] for r in db.q("SELECT kind, COUNT(*) n FROM chunks GROUP BY kind")},
        "facts": db.one("SELECT COUNT(*) n FROM facts")["n"],
    }


# ---------- o'qish ----------
def _matrix():
    m = model_name()
    n = db.one("SELECT COUNT(*) n FROM chunks WHERE emb IS NOT NULL AND emb_model=?", (m,))["n"]
    with _lock:
        if _cache["model"] == m and _cache["count"] == n:
            return _cache["ids"], _cache["mat"]
    rows = db.conn().execute("SELECT id, emb FROM chunks WHERE emb IS NOT NULL AND emb_model=?", (m,)).fetchall()
    if rows:
        ids = np.array([r[0] for r in rows], dtype=np.int64)
        mat = np.vstack([np.frombuffer(r[1], dtype=np.float32) for r in rows])
    else:
        ids, mat = np.zeros(0, dtype=np.int64), np.zeros((0, 1), dtype=np.float32)
    with _lock:
        _cache.update(model=m, ids=ids, mat=mat, count=n)
    return ids, mat


def _scope_sql(user: dict):
    """Ruxsat: kim qaysi bo'lakni ko'ra oladi."""
    if user["role"] in ("boss", "admin"):
        # hamma bo'lim ma'lumoti; boshqalarning shaxsiy suhbati emas
        # + bo'limlar ulagan manbalar (ref 'src…'); boshqalarning shaxsiy suhbati va chatga yuklagan fayllari emas
        # hujjatlar (kind='doc'): kim yuklaganidan qat'i nazar — bo'limlar ulagan manbalar ham, chatga biriktirilgan fayllar ham.
        # Boshqalarning AI bilan shaxsiy yozishmasi (kind='msg') rahbarga ochilmaydi.
        return "(user_id IS NULL OR user_id=? OR kind='doc')", [user["id"]]
    return "((user_id=?) OR (user_id IS NULL AND (department=? OR department='')))", [user["id"], user["department"]]


def _fts_query(text: str) -> str:
    toks = [t for t in re.findall(r"\w+", text.lower()) if len(t) > 1][:24]
    return " OR ".join(f'"{t}"*' for t in toks)


_qcache = {}


def _query_vec(query: str):
    key = (model_name(), query.strip().lower()[:2000])
    hit = _qcache.get(key)
    if hit is None:
        hit, _ = embed([query])
        if len(_qcache) > 500:
            _qcache.clear()
        _qcache[key] = hit
    return hit


def search(user: dict, query: str, k: int = 10, kinds=None):
    scope, args = _scope_sql(user)
    kind_sql = ""
    if kinds:
        kind_sql = " AND kind IN (%s)" % ",".join("?" * len(kinds))
        args = args + list(kinds)
    allowed = {r["id"] for r in db.q(f"SELECT id FROM chunks WHERE {scope}{kind_sql}", args)}
    if not allowed:
        return []
    ranks = {}
    # 1) vektor
    try:
        ids, mat = _matrix()
        if len(ids):
            qv = _query_vec(query)
            if mat.shape[1] == qv.shape[1]:
                sims = mat @ qv[0]
                order = np.argsort(-sims)
                n = 0
                for i in order:
                    cid = int(ids[i])
                    if cid in allowed:
                        ranks.setdefault(cid, []).append(n); n += 1
                        if n >= 40:
                            break
    except Exception as e:
        print("[memory] vektor qidiruv xatosi:", repr(e)[:200])
    # 2) to'liq matn
    fq = _fts_query(query)
    if fq:
        try:
            rows = db.q("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY bm25(chunks_fts) LIMIT 200", (fq,))
            n = 0
            for r in rows:
                if r["rowid"] in allowed:
                    ranks.setdefault(r["rowid"], []).append(n); n += 1
                    if n >= 40:
                        break
        except Exception as e:
            print("[memory] FTS xatosi:", repr(e)[:200])
    scored = sorted(((sum(1.0 / (60 + r) for r in rs), cid) for cid, rs in ranks.items()), reverse=True)[:k]
    if not scored:
        return []
    got = {r["id"]: r for r in db.q(
        "SELECT id,kind,ref,department,title,text,created_at FROM chunks WHERE id IN (%s)" % ",".join(
            str(c) for _, c in scored))}
    return [dict(got[c], score=round(s, 4)) for s, c in scored if c in got]


# ---------- faktlar (uzoq xotira) ----------
def remember(user: dict, text: str, scope: str = "user"):
    text = text.strip()
    if not text:
        return None
    if scope == "company" and user["role"] not in ("boss", "admin"):
        scope = "department"
    if scope == "department" and not user["department"]:
        scope = "company" if user["role"] in ("boss", "admin") else "user"
    dept = user["department"] if scope == "department" else ""
    uid = user["id"] if scope == "user" else None
    fid = db.run("INSERT INTO facts(scope,department,user_id,text,created_by,created_at) VALUES(?,?,?,?,?,?)",
                 (scope, dept, uid, text, user["id"], db.now()))
    add("fact", text, ref=str(fid), department=dept, user_id=uid, title="Eslab qolingan fakt", split=False)
    return fid


def facts_for(user: dict, limit: int = 80):
    if user["role"] in ("boss", "admin"):
        rows = db.q("SELECT * FROM facts WHERE scope IN ('company','department') OR user_id=? ORDER BY id DESC LIMIT ?",
                    (user["id"], limit))
    else:
        rows = db.q("SELECT * FROM facts WHERE scope='company' OR (scope='department' AND department=?) "
                    "OR user_id=? ORDER BY id DESC LIMIT ?", (user["department"], user["id"], limit))
    return rows[::-1]


def forget_fact(user: dict, fact_id: int) -> bool:
    f = db.one("SELECT * FROM facts WHERE id=?", (fact_id,))
    if not f:
        return False
    if user["role"] not in ("boss", "admin") and f["created_by"] != user["id"]:
        return False
    db.run("DELETE FROM facts WHERE id=?", (fact_id,))
    delete_ref("fact", str(fact_id))
    return True
