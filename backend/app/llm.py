"""Claude API (Messages) mijoz + tool-use sikli. MOCK_LLM=1 bo'lsa tarmoqsiz soxta javob (test uchun)."""
import json
from concurrent.futures import ThreadPoolExecutor
import re
import time

import requests

from . import clock, config, db

API_URL = "https://api.anthropic.com/v1/messages"


class LLMError(Exception):
    pass


def _record(user_id, model, usage):
    try:
        day = clock.local_now().strftime("%Y-%m-%d")
        r = db.one("SELECT id FROM usage WHERE user_id IS ? AND day=? AND model=?", (user_id, day, model))
        i, o = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        if r:
            db.run("UPDATE usage SET input_tokens=input_tokens+?, output_tokens=output_tokens+?, calls=calls+1 WHERE id=?",
                   (i, o, r["id"]))
        else:
            db.run("INSERT INTO usage(user_id,day,model,input_tokens,output_tokens) VALUES(?,?,?,?,?)",
                   (user_id, day, model, i, o))
    except Exception:
        pass


def provider() -> str:
    """Miya qaysi provayderda: anthropic (Claude) yoki openai (GPT)."""
    p = db.setting("llm_provider", "auto")
    if p in ("anthropic", "openai"):
        return p
    # avtomatik: standart — OpenAI; faqat Claude kaliti kiritilgan bo'lsa (OpenAI kaliti yo'q) — Claude
    return "anthropic" if db.setting("anthropic_api_key") and not db.setting("openai_api_key") else "openai"


def resolve_model(model=None) -> str:
    """model: None (asosiy) | 'fast' (tekshiruv, tez ishlar) | aniq model nomi."""
    if model and model != "fast":
        return model
    if provider() == "openai":
        return db.setting("openai_fast_model" if model == "fast" else "openai_llm_model")
    return db.setting("llm_fast_model" if model == "fast" else "llm_model")


def call(messages, system="", tools=None, model=None, max_tokens=4096, tool_choice=None, user_id=None):
    if config.MOCK_LLM:
        return _mock(messages, system, tools or [], tool_choice)
    model = resolve_model(model)
    if provider() == "openai":
        return _call_openai(messages, system, tools, model, max_tokens, tool_choice, user_id)
    key = "".join(ch for ch in db.setting("anthropic_api_key") if 33 <= ord(ch) < 127)
    if not key:
        raise LLMError("Claude API kaliti kiritilmagan. Admin → Sozlamalar bo'limida kiriting.")
    body = {"model": model, "max_tokens": max_tokens, "messages": messages}
    if system:
        body["system"] = system
    if tools:
        body["tools"] = tools
    if tool_choice:
        body["tool_choice"] = tool_choice
    plain = dict(body)
    cached = _with_cache(body) if db.setting("prompt_cache", "1") == "1" else None
    if cached:
        body = cached
    last = None
    for attempt in range(3):
        try:
            r = requests.post(API_URL, timeout=300, json=body, headers={
                "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        except requests.RequestException as e:
            last = f"Tarmoq xatosi: {e}"
            time.sleep(2 * (attempt + 1)); continue
        if r.status_code == 200:
            data = r.json()
            us = dict(data.get("usage", {}) or {})
            us["input_tokens"] = int(us.get("input_tokens", 0)) + int(us.get("cache_creation_input_tokens") or 0) + int(us.get("cache_read_input_tokens") or 0)
            _record(user_id, model, us)
            return data
        if r.status_code == 400 and body is not plain and "cache" in r.text.lower():
            body = plain                       # kesh belgisi qabul qilinmadi — oddiy so'rov bilan davom etamiz
            db.set_setting("prompt_cache", "0")
            print("[llm] prompt keshi o'chirildi:", r.text[:200])
            continue
        try:
            msg = r.json().get("error", {}).get("message", r.text[:300])
        except Exception:
            msg = r.text[:300]
        last = f"Claude API xatosi ({r.status_code}): {msg}"
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(3 * (attempt + 1)); continue
        break
    raise LLMError(last or "Claude API javob bermadi")


def _with_cache(body: dict):
    """Ko'p qadamli javobda har qadam butun ko'rsatma va suhbatni qayta yuboradi. Kesh belgilari bilan takroriy qism
    qayta ishlanmaydi — javob tezroq va arzonroq. Hech narsa belgilanmasa None."""
    try:
        out = dict(body)
        mark = {"type": "ephemeral"}
        if isinstance(out.get("system"), str) and len(out["system"]) > 3000:
            out["system"] = [{"type": "text", "text": out["system"], "cache_control": mark}]
        msgs = list(out.get("messages") or [])
        if len(msgs) >= 3:                      # suhbatning shu paytgacha bo'lgan qismi
            last = dict(msgs[-1])
            c = last.get("content")
            blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [dict(b) for b in (c or [])]
            if blocks and blocks[-1].get("type") in ("text", "tool_result", "image", "document"):
                blocks[-1]["cache_control"] = mark
                last["content"] = blocks
                msgs[-1] = last
                out["messages"] = msgs
        return out if (out.get("system") is not body.get("system") or out.get("messages") is not body.get("messages")) else None
    except Exception:
        return None


# ---------------- OpenAI (Chat Completions) ----------------
# Ichkarida hamma joyda Anthropic ko'rinishidagi xabarlar ishlatiladi; shu yerda OpenAI ko'rinishiga o'giriladi va javob qaytarib o'giriladi.
OPENAI_URL = "https://api.openai.com/v1/chat/completions"


def _pdf_text(b64: str) -> str:
    try:
        import base64, io
        from pypdf import PdfReader
        return "\n\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(base64.b64decode(b64))).pages)[:60_000]
    except Exception:
        return ""


def _to_openai(messages, system):
    out = [{"role": "system", "content": system}] if system else []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c}); continue
        if m["role"] == "assistant":
            text = "\n".join(b.get("text", "") for b in c if b.get("type") == "text").strip()
            calls = [{"id": b["id"], "type": "function",
                      "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}}
                     for b in c if b.get("type") == "tool_use"]
            msg = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            if text or calls:
                out.append(msg)
            continue
        parts = []
        for b in c:
            t = b.get("type")
            if t == "tool_result":
                rc = b.get("content")
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"],
                            "content": rc if isinstance(rc, str) else json.dumps(rc, ensure_ascii=False, default=str)})
            elif t == "text":
                parts.append({"type": "text", "text": b.get("text", "")})
            elif t == "image":
                src = b.get("source", {})
                parts.append({"type": "image_url", "image_url": {"url": f"data:{src.get('media_type')};base64,{src.get('data')}"}})
            elif t == "document":
                txt = _pdf_text(b.get("source", {}).get("data", ""))
                parts.append({"type": "text", "text": "[PDF matni]\n" + txt if txt else "[PDF matnini o'qib bo'lmadi]"})
        if parts:
            out.append({"role": "user", "content": parts})
    return out


def _call_openai(messages, system, tools, model, max_tokens, tool_choice, user_id):
    key = "".join(ch for ch in db.setting("openai_api_key") if 33 <= ord(ch) < 127)
    if not key:
        raise LLMError("OpenAI API kaliti kiritilmagan. Admin → Sozlamalar bo'limida kiriting.")
    # fikrlaydigan modellarda bu chegara ichki mulohazani ham o'z ichiga oladi — shuning uchun kengroq
    body = {"model": model, "messages": _to_openai(messages, system), "max_completion_tokens": max(int(max_tokens), 16000)}
    fns = [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                             "parameters": t.get("input_schema") or {"type": "object", "properties": {}}}}
           for t in (tools or []) if t.get("input_schema") is not None]     # server tool'lar (web qidiruv) bu yo'lda yo'q
    if fns:
        body["tools"] = fns
        if tool_choice and tool_choice.get("name"):
            body["tool_choice"] = {"type": "function", "function": {"name": tool_choice["name"]}}
    last = None
    for attempt in range(3):
        try:
            r = requests.post(OPENAI_URL, timeout=600, json=body, headers={"Authorization": "Bearer " + key})
        except requests.RequestException as e:
            last = f"Tarmoq xatosi: {e}"
            time.sleep(2 * (attempt + 1)); continue
        if r.status_code == 200:
            data = r.json()
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            content = []
            if msg.get("content"):
                content.append({"type": "text", "text": msg["content"]})
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                content.append({"type": "tool_use", "id": tc.get("id"), "name": fn.get("name"), "input": args})
            u = data.get("usage") or {}
            usage = {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)}
            _record(user_id, model, usage)
            return {"content": content, "usage": usage,
                    "stop_reason": "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"}
        try:
            msg = r.json().get("error", {}).get("message", r.text[:300])
        except Exception:
            msg = r.text[:300]
        last = f"OpenAI API xatosi ({r.status_code}): {msg}"
        if r.status_code in (429, 500, 502, 503):
            time.sleep(3 * (attempt + 1)); continue
        break
    raise LLMError(last or "OpenAI API javob bermadi")


def text_of(resp) -> str:
    return "\n".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()


PARALLEL_SAFE = {"sql_query", "describe_data", "search_memory", "task_stats", "list_tasks", "web_search"}


def run_agent(system, messages, tools, execute, model=None, user_id=None, max_steps=12, max_tokens=4096):
    """Tool-use sikli. execute(name, input) -> JSON'ga aylanadigan natija. -> yakuniy matn."""
    messages = list(messages)
    texts = []
    for _ in range(max_steps):
        resp = call(messages, system=system, tools=tools, model=model, user_id=user_id, max_tokens=max_tokens)
        content = resp.get("content", [])
        stop = resp.get("stop_reason")
        t = text_of(resp)
        if stop == "pause_turn":          # server tool (web qidiruv) davom etmoqda
            messages.append({"role": "assistant", "content": content})
            continue
        if stop == "tool_use":
            messages.append({"role": "assistant", "content": content})
            uses = [b for b in content if b.get("type") == "tool_use"]

            def one(b):
                try:
                    return execute(b["name"], b.get("input") or {})
                except Exception as e:
                    return {"error": str(e)[:300]}
            # faqat o'qiydigan tool'lar bir vaqtda ishlaydi (tezroq); yozadiganlari (vazifa, xabar, xotira) — navbat bilan
            if len(uses) > 1 and all(b["name"] in PARALLEL_SAFE for b in uses):
                with ThreadPoolExecutor(min(len(uses), 6)) as ex:
                    outs = list(ex.map(one, uses))
            else:
                outs = [one(b) for b in uses]
            results = [{"type": "tool_result", "tool_use_id": b["id"],
                        "content": json.dumps(out, ensure_ascii=False, default=str)[:60_000]} for b, out in zip(uses, outs)]
            messages.append({"role": "user", "content": results})
            continue
        if t:
            texts.append(t)
        break
    return "\n\n".join(texts).strip() or "Javob tayyorlab bo'lmadi, qayta urinib ko'ring."


def forced_tool(system, user_content, tool, model=None, user_id=None):
    """Bitta tool'ni majburan chaqirtirib, tuzilgan (JSON) javob oladi."""
    resp = call([{"role": "user", "content": user_content}], system=system, tools=[tool],
                tool_choice={"type": "tool", "name": tool["name"]}, model=model, user_id=user_id, max_tokens=1024)
    for b in resp.get("content", []):
        if b.get("type") == "tool_use":
            return b.get("input") or {}
    raise LLMError("Tuzilgan javob kelmadi")


def openai_web_search(query: str, user_id=None) -> dict:
    """Internet qidiruv: OpenAI Responses API'ning web_search tool'i orqali. -> {answer, sources}"""
    query = (query or "").strip()
    if not query:
        return {"error": "Qidiruv so'rovi bo'sh"}
    if config.MOCK_LLM:
        return {"answer": f"[SINOV] «{query}» bo'yicha natija.", "sources": []}
    key = db.setting("openai_api_key")
    if not key:
        return {"error": "OpenAI kaliti kiritilmagan"}
    model = resolve_model("fast")
    try:
        r = requests.post("https://api.openai.com/v1/responses", timeout=240, headers={"Authorization": "Bearer " + key},
                          json={"model": model, "tools": [{"type": "web_search"}],
                                "input": "Internetdan qidirib, quyidagi so'rovga aniq faktlar, raqamlar va sanalar bilan javob ber. "
                                         "Faqat ishonchli manbalarga tayan, taxmin qo'shma.\n\nSo'rov: " + query})
    except requests.RequestException as e:
        return {"error": f"Qidiruvda tarmoq xatosi: {str(e)[:150]}"}
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", r.text[:200])
        except Exception:
            msg = r.text[:200]
        return {"error": f"Qidiruv ishlamadi ({r.status_code}): {msg}"}
    data = r.json()
    text, srcs, seen = [], [], set()
    for item in data.get("output") or []:
        if item.get("type") != "message":
            continue
        for c in item.get("content") or []:
            if c.get("type") == "output_text":
                text.append(c.get("text", ""))
                for a in c.get("annotations") or []:
                    if a.get("type") == "url_citation" and a.get("url") and a["url"] not in seen:
                        seen.add(a["url"]); srcs.append({"title": a.get("title", ""), "url": a["url"]})
    u = data.get("usage") or {}
    _record(user_id, model + " (web)", {"input_tokens": u.get("input_tokens", 0), "output_tokens": u.get("output_tokens", 0)})
    return {"answer": "\n".join(text).strip()[:12000] or "Natija topilmadi", "sources": srcs[:12]}


# ---------------- soxta model (faqat test/demo, MOCK_LLM=1) ----------------
def _last_user(messages):
    m = messages[-1]
    c = m["content"]
    if isinstance(c, str):
        return c, False
    txt = " ".join(b.get("text", "") for b in c if b.get("type") == "text")
    return txt, any(b.get("type") == "tool_result" for b in c)


def _mock(messages, system, tools, tool_choice):
    text, is_result = _last_user(messages)
    names = {t.get("name") for t in tools}
    if tool_choice and tool_choice.get("name") == "verdict":
        ans = text.split("JAVOB:", 1)[-1].strip()
        ok = len(ans) >= 15 and "bilmayman" not in ans.lower()
        return {"content": [{"type": "tool_use", "id": "m1", "name": "verdict", "input": {
            "complete": ok, "comment": "Javob vazifaga mos va aniq." if ok else "Javob juda qisqa yoki savolga to'liq javob bermaydi."}}],
            "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
    if tool_choice and tool_choice.get("name") == "match":
        m = re.search(r"#(\d+)", text)
        msg = text.split("XABAR:", 1)[-1].strip()
        return {"content": [{"type": "tool_use", "id": "m4", "name": "match", "input": {
            "is_answer": bool(m) and len(msg) >= 15, "task_id": int(m.group(1)) if m else 0}}],
            "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
    if is_result:
        return {"content": [{"type": "text", "text": "Bajarildi."}], "stop_reason": "end_turn",
                "usage": {"input_tokens": 10, "output_tokens": 5}}
    if "submit_answer" in names and text.lower().lstrip().startswith("javob"):
        m = re.search(r"- #(\d+):", system)
        if m:
            return {"content": [{"type": "tool_use", "id": "m5", "name": "submit_answer", "input": {
                "task_id": int(m.group(1)), "text": text.split(":", 1)[-1].strip()}}],
                "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
    if "create_task" in names:
        for m in re.finditer(r"- id=(\d+): ([^\n(]+) \(", system):
            first = m.group(2).split()[0].lower()
            if text.lower().lstrip().startswith(first):
                body = text.split(",", 1)[-1].strip() if "," in text else text
                return {"content": [{"type": "tool_use", "id": "m2", "name": "create_task", "input": {
                    "assignee_id": int(m.group(1)), "title": body[:70], "description": body, "deadline_hours": 6}}],
                    "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
    if "task_stats" in names and "nechta" in text.lower():
        return {"content": [{"type": "tool_use", "id": "m3", "name": "task_stats", "input": {"period": "month"}}],
                "stop_reason": "tool_use", "usage": {"input_tokens": 10, "output_tokens": 5}}
    return {"content": [{"type": "text", "text": "[SINOV REJIMI] Savolingiz qabul qilindi: " + text[:200]}],
            "stop_reason": "end_turn", "usage": {"input_tokens": 10, "output_tokens": 5}}
