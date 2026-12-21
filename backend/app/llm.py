"""Claude API (Messages) mijoz + tool-use sikli. MOCK_LLM=1 bo'lsa tarmoqsiz soxta javob (test uchun)."""
import json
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


def call(messages, system="", tools=None, model=None, max_tokens=4096, tool_choice=None, user_id=None):
    model = model or db.setting("llm_model")
    if config.MOCK_LLM:
        return _mock(messages, system, tools or [], tool_choice)
    key = db.setting("anthropic_api_key")
    if not key:
        raise LLMError("Claude API kaliti kiritilmagan. Admin → Sozlamalar bo'limida kiriting.")
    body = {"model": model, "max_tokens": max_tokens, "messages": messages}
    if system:
        body["system"] = system
    if tools:
        body["tools"] = tools
    if tool_choice:
        body["tool_choice"] = tool_choice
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
            _record(user_id, model, data.get("usage", {}))
            return data
        try:
            msg = r.json().get("error", {}).get("message", r.text[:300])
        except Exception:
            msg = r.text[:300]
        last = f"Claude API xatosi ({r.status_code}): {msg}"
        if r.status_code in (429, 500, 502, 503, 529):
            time.sleep(3 * (attempt + 1)); continue
        break
    raise LLMError(last or "Claude API javob bermadi")


def text_of(resp) -> str:
    return "\n".join(b.get("text", "") for b in resp.get("content", []) if b.get("type") == "text").strip()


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
            results = []
            for b in content:
                if b.get("type") != "tool_use":
                    continue
                try:
                    out = execute(b["name"], b.get("input") or {})
                except Exception as e:
                    out = {"error": str(e)[:300]}
                results.append({"type": "tool_result", "tool_use_id": b["id"],
                                "content": json.dumps(out, ensure_ascii=False, default=str)[:60_000]})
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
