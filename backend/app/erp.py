"""ERP ulanishi (login + parol bilan): ERP'ning OpenAPI tavsifini o'qiydi, o'zi login qiladi (token eskirsa qayta kiradi),
tanlangan GET ro'yxatlarini sahifalab to'liq tortadi. Faqat GET — ERP'da hech narsa o'zgartirmaydi."""
from urllib.parse import urlparse

import requests

SPEC_PATHS = ["/openapi.json", "/api/openapi.json", "/api/v1/openapi.json"]
ID_KEYS = ["login", "username", "phone", "email", "identifier", "user"]
PW_KEYS = ["password", "pass", "pwd"]
TENANT_KEYS = ["subdomain", "tenant", "tenant_slug", "slug", "company", "domain"]
TOKEN_KEYS = ["access_token", "accessToken", "access", "token"]
SIZE_KEYS = ["size", "page_size", "per_page", "limit", "pageSize"]
OFFSET_KEYS = ["offset", "skip"]
MAX_ROWS = 100_000
UA = {"User-Agent": "txtvazifa-erp-connector/1.0", "Accept": "application/json"}


def norm_base(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        url = "https://" + url
    p = urlparse(url)
    if not p.netloc:
        raise ValueError("ERP manzili noto'g'ri (masalan: https://erp.kompaniya.uz)")
    return f"{p.scheme}://{p.netloc}"


def load_spec(base: str) -> dict:
    last = ""
    for path in SPEC_PATHS:
        try:
            r = requests.get(base + path, headers=UA, timeout=90)
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, dict) and isinstance(data.get("paths"), dict):
                    return data
            last = f"{path}: {r.status_code}"
        except Exception as e:
            last = f"{path}: {str(e)[:120]}"
    raise ValueError(f"ERP API tavsifi (openapi.json) topilmadi — {last}")


def _resolve(spec: dict, node, depth=0):
    if not isinstance(node, dict) or depth > 8:
        return node or {}
    if "$ref" in node:
        cur = spec
        for part in node["$ref"].lstrip("#/").split("/"):
            cur = cur.get(part, {}) if isinstance(cur, dict) else {}
        return _resolve(spec, cur, depth + 1)
    for k in ("allOf", "anyOf", "oneOf"):
        if k in node and node[k]:
            merged = {"properties": {}, "required": []}
            for sub in node[k]:
                s = _resolve(spec, sub, depth + 1)
                merged["properties"].update(s.get("properties", {}) or {})
                merged["required"] += s.get("required", []) or []
            if merged["properties"]:
                return merged
    return node


def login_recipe(spec: dict, base: str) -> dict:
    """Login manzili va maydon nomlarini OpenAPI'dan aniqlaydi."""
    cands = []
    for path, item in spec["paths"].items():
        post = isinstance(item, dict) and item.get("post")
        low = path.lower()
        if not post or "login" not in low or "{" in path:
            continue
        score = (0 if low.endswith("/auth/login") else 1) + (5 if "/admin" in low else 0) + (3 if any(x in low for x in ("code", "sms", "otp", "2fa", "phone")) else 0)
        cands.append((score, len(path), path, post))
    if not cands:
        raise ValueError("ERP API'da login manzili topilmadi")
    cands.sort()
    _, _, path, post = cands[0]
    content = ((post.get("requestBody") or {}).get("content") or {})
    ctype = "form" if "application/x-www-form-urlencoded" in content and "application/json" not in content else "json"
    schema = _resolve(spec, (next(iter(content.values()), {}) or {}).get("schema", {}))
    props = list((schema.get("properties") or {}).keys())
    required = schema.get("required") or []
    id_key = next((k for k in ID_KEYS if k in props), "username" if ctype == "form" else "login")
    pw_key = next((k for k in PW_KEYS if k in props), "password")
    extra = {}
    host = urlparse(base).netloc.split(":")[0]
    for k in props:
        if k in TENANT_KEYS and k in required:
            extra[k] = host.split(".")[0]
    return {"path": path, "ctype": ctype, "id_key": id_key, "pw_key": pw_key, "extra": extra}


def _find_key(obj, keys, depth=0):
    if isinstance(obj, dict) and depth < 5:
        for k in keys:
            if isinstance(obj.get(k), str) and obj[k]:
                return obj[k]
        for v in obj.values():
            r = _find_key(v, keys, depth + 1)
            if r:
                return r
    return None


def _detail(r) -> str:
    try:
        d = r.json()
        msg = d.get("detail") or d.get("message") or d.get("error") or d
        return str(msg)[:200]
    except Exception:
        return r.text[:200]


def login(base: str, recipe: dict, user: str, password: str) -> str:
    body = {recipe["id_key"]: user, recipe["pw_key"]: password, **(recipe.get("extra") or {})}
    try:
        if recipe["ctype"] == "form":
            r = requests.post(base + recipe["path"], data=body, headers=UA, timeout=40)
        else:
            r = requests.post(base + recipe["path"], json=body, headers=UA, timeout=40)
    except requests.RequestException as e:
        raise ValueError(f"ERP'ga ulanib bo'lmadi: {str(e)[:150]}")
    if r.status_code >= 400:
        raise ValueError(f"ERP login xatosi ({r.status_code}): {_detail(r)}")
    try:
        data = r.json()
    except Exception:
        raise ValueError("ERP login javobi JSON emas")
    token = _find_key(data, TOKEN_KEYS)
    if not token:
        keys = ", ".join(list(data.keys())[:8]) if isinstance(data, dict) else type(data).__name__
        raise ValueError("ERP parol bilan token bermadi — bu foydalanuvchida SMS/2FA tasdiq yoqilgan bo'lishi mumkin "
                         f"(javob maydonlari: {keys}). Integratsiya uchun faqat parol bilan kiradigan foydalanuvchi kerak.")
    return token


def endpoints(spec: dict):
    """Ulasa bo'ladigan ro'yxatlar: yo'l parametrisiz, majburiy so'rov parametrisiz GET'lar."""
    out = []
    for path, item in spec["paths"].items():
        if not isinstance(item, dict) or "{" in path:
            continue
        get = item.get("get")
        low = path.lower()
        if not get or any(x in low for x in ("/auth/", "/admin/", "openapi", "/health", "/docs", "/export", "/download")):
            continue
        params = {}
        for p in (item.get("parameters") or []) + (get.get("parameters") or []):
            p = _resolve(spec, p)
            if p.get("in") == "query" and p.get("name"):
                params[p["name"]] = p
        if any(p.get("required") for p in params.values()):
            continue
        size = next((k for k in SIZE_KEYS if k in params), None)
        size_max = 100
        if size:
            sch = _resolve(spec, params[size].get("schema", {}))
            for cand in [sch] + [_resolve(spec, x) for x in (sch.get("anyOf") or [])]:
                if isinstance(cand.get("maximum"), (int, float)):
                    size_max = int(cand["maximum"])
            size_max = max(10, min(size_max, 500))
        out.append({"path": path, "label": (get.get("summary") or path).strip()[:90], "tag": ((get.get("tags") or [""])[0] or "")[:40],
                    "page": "page" if "page" in params else None, "size": size, "size_max": size_max,
                    "offset": next((k for k in OFFSET_KEYS if k in params), None)})
    out.sort(key=lambda e: (e["tag"].lower(), e["path"]))
    return out


def fetch_all(base: str, token: str, ep: dict, find_records):
    """-> (records | None, raw). Sahifalab hammasini oladi. 401 bo'lsa PermissionError (chaqiruvchi qayta login qiladi)."""
    headers = {**UA, "Authorization": "Bearer " + token}
    size, page, offset = ep.get("size"), ep.get("page"), ep.get("offset")
    n = ep.get("size_max") or 100
    rows, raw_first = [], None
    for i in range(400):
        params = {}
        if size:
            params[size] = n
        if page:
            params[page] = i + 1
        elif offset:
            params[offset] = i * n
        r = requests.get(base + ep["path"], headers=headers, params=params, timeout=60)
        if r.status_code == 401:
            raise PermissionError("401")
        if r.status_code == 403:
            raise ValueError("ruxsat yo'q (403) — bu foydalanuvchi roli shu bo'limni ko'ra olmaydi")
        if r.status_code >= 400:
            raise ValueError(f"{r.status_code}: {_detail(r)}")
        data = r.json()
        if raw_first is None:
            raw_first = data
        batch = find_records(data)
        if batch is None:
            return (None if i == 0 else rows), raw_first
        rows += batch
        if not size or not (page or offset) or len(batch) < n or len(rows) >= MAX_ROWS:
            break
    return rows, raw_first
