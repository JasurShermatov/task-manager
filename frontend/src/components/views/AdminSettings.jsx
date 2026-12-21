"use client";
import { useEffect, useRef, useState } from "react";
import { post, put } from "@/lib/api";
import { useApi, Spinner, Empty } from "@/components/ui";

const SECRETS = ["anthropic_api_key", "openai_api_key"];

/* Kalit maydoni: nima qo'yilganini ko'rish mumkin; brauzerning parol menejeri o'zi to'ldirib qo'ymaydi */
function KeyInput({ value, onChange, placeholder }) {
  const [show, setShow] = useState(false);
  return (
    <div className="row gap-s">
      <input className="input mono grow" type="text" value={value} onChange={onChange} placeholder={placeholder}
        style={show || !value ? undefined : { WebkitTextSecurity: "disc" }}
        autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} data-1p-ignore data-lpignore="true" data-form-type="other" />
      {value ? <button type="button" className="btn ghost sm nowrap" onClick={() => setShow((x) => !x)}>{show ? "Yashirish" : "Ko'rsatish"}</button> : null}
    </div>
  );
}
const DAYS = [["1", "Du"], ["2", "Se"], ["3", "Ch"], ["4", "Pa"], ["5", "Ju"], ["6", "Sh"], ["7", "Ya"]];
const KINDS = [["doc", "Hujjat / jadval"], ["msg", "Suhbat"], ["task", "Vazifa"], ["fact", "Fakt"]];
const PROVIDER = { openai: "OpenAI", ollama: "Ollama (lokal)", hash: "Zaxira (kalitsiz)", auto: "Avtomatik" };

function fromSettings(s) {
  const f = { ...s };
  for (const k of SECRETS) f[k] = ""; // kalit maydonlari bo'sh turadi, maska placeholder'da
  return f;
}
const num = (n) => Number(n || 0).toLocaleString("ru-RU");

function Field({ label, hint, children }) {
  return (
    <div className="field">
      <label className="label">{label}</label>
      {children}
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}

export default function AdminSettings({ user }) {
  const { data, error, loading, reload } = useApi("/api/settings", { interval: 5000 });
  const [form, setForm] = useState(null);
  const base = useRef(null);     // forma to'ldirilgan paytdagi server qiymatlari
  const refill = useRef(true);   // true — keyingi kelgan ma'lumotdan formani to'ldir
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ ok: "", err: "" });
  const [reindexing, setReindexing] = useState(false);

  // Formani faqat birinchi yuklanishda va saqlagandan keyin to'ldiramiz (5 soniyalik yangilanish yozganni o'chirmasin)
  useEffect(() => {
    if (data && data.settings && refill.current) {
      refill.current = false;
      base.current = fromSettings(data.settings);
      setForm(fromSettings(data.settings));
    }
  }, [data]);

  if (error && !data) return <div className="page"><div className="err">{error}</div></div>;
  if (loading || !form || !data) return <div className="page"><Empty><Spinner /></Empty></div>;

  const s = data.settings;
  const clearKey = async (k) => { try { await put("/api/settings", { [k]: "__clear__" }); refill.current = true; await reload(); } catch (e) { setMsg({ ok: "", err: e.message }); } };
  const prov = form.llm_provider === "openai" || form.llm_provider === "anthropic" ? form.llm_provider : (data.active_provider || "openai");
  const mem = data.memory || { chunks: 0, indexed: 0, by_kind: {}, provider: "", model: "", facts: 0 };
  const usage = data.usage || [];
  const set = (k) => (e) => { setMsg({ ok: "", err: "" }); setForm((p) => ({ ...p, [k]: e.target.value })); };
  const setBool = (k) => (e) => { setMsg({ ok: "", err: "" }); setForm((p) => ({ ...p, [k]: e.target.checked ? "1" : "0" })); };
  const days = new Set(String(form.work_days || "").split(",").map((x) => x.trim()).filter(Boolean));
  const toggleDay = (d) => {
    const n = new Set(days);
    n.has(d) ? n.delete(d) : n.add(d);
    setMsg({ ok: "", err: "" });
    setForm((p) => ({ ...p, work_days: [...n].sort().join(",") }));
  };

  const changed = {};
  for (const k of Object.keys(form)) {
    if (SECRETS.includes(k)) { if (form[k].trim()) changed[k] = form[k].trim(); }
    else if (String(form[k] ?? "") !== String(base.current[k] ?? "")) changed[k] = String(form[k] ?? "");
  }
  const dirty = Object.keys(changed).length > 0;

  async function save(e) {
    if (e) e.preventDefault();
    if (!dirty) return;
    if ("work_days" in changed && !changed.work_days) return setMsg({ ok: "", err: "Kamida bitta ish kunini tanlang" });
    if (form.work_start && form.work_end && form.work_end <= form.work_start) return setMsg({ ok: "", err: "Ish tugashi boshlanishidan keyin bo'lishi kerak" });
    setBusy(true); setMsg({ ok: "", err: "" });
    try {
      await put("/api/settings", changed);
      refill.current = true;
      await reload();
      setMsg({ ok: "Saqlandi", err: "" });
    } catch (e2) {
      setMsg({ ok: "", err: e2.message });
    } finally {
      setBusy(false);
    }
  }

  async function reindex() {
    setReindexing(true);
    try { await post("/api/memory/reindex"); await reload(); } catch (e2) { setMsg({ ok: "", err: e2.message }); }
    finally { setReindexing(false); }
  }

  const pct = mem.chunks ? Math.round((100 * mem.indexed) / mem.chunks) : 100;
  const providerName = PROVIDER[mem.provider] || mem.provider || "—";

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="h1">Sozlamalar</div>
          <div className="sub">API kalitlar, AI modeli, xotira va ish vaqti.</div>
        </div>
        <div className="row">
          {msg.ok && <span className="ok">{msg.ok}</span>}
          {msg.err && <span className="err">{msg.err}</span>}
          <button className="btn primary" onClick={save} disabled={busy || !dirty}>{busy ? "Saqlanmoqda…" : "Saqlash"}</button>
        </div>
      </div>

      <div className="adm-layout">
        <form className="col gap-l" onSubmit={save} autoComplete="off">
          <div className="card col">
            <div><div className="h2">Kompaniya</div><div className="sub small">Chap menyuda va AI ko'rsatmalarida ishlatiladi.</div></div>
            <Field label="Kompaniya nomi"><input className="input" value={form.company_name || ""} onChange={set("company_name")} /></Field>
          </div>

          <div className="card col">
            <div><div className="h2">AI miya</div><div className="sub small">Chat, vazifani ajratish, javobni tekshirish va tahlil shu model orqali ishlaydi.</div></div>
            <Field label="Provayder" hint={`Hozir ishlayapti: ${data.active_provider === "openai" ? "OpenAI" : "Claude"} · ${data.active_model || "—"}`}>
              <select className="select" value={prov} onChange={set("llm_provider")}>
                <option value="openai">OpenAI — GPT-6.3 Astra</option>
                <option value="anthropic">Claude (Anthropic)</option>
              </select>
            </Field>
            {prov === "openai" ? (
              <>
                {!s.openai_api_key && <div className="adm-warn">OpenAI API kaliti kiritilmagan — AI ishlamaydi.</div>}
                <Field label="OpenAI API kaliti" hint="Bitta kalit hammasiga: miya, ovozni matnga o'tkazish va xotira qidiruvi. platform.openai.com dan olinadi.">
                  <KeyInput value={form.openai_api_key} onChange={set("openai_api_key")} placeholder={s.openai_api_key || "kiritilmagan"} />
                  {s.openai_api_key && <div><button type="button" className="btn ghost sm" onClick={() => clearKey("openai_api_key")}>Kalitni o'chirish</button></div>}
                </Field>
                <div className="grid c2">
                  <Field label="Asosiy model" hint="Chat va tahlil uchun">
                    <input className="input mono" value={form.openai_llm_model || ""} onChange={set("openai_llm_model")} />
                  </Field>
                  <Field label="Tezkor model" hint="Javobni tekshirish uchun. Arzonroq model qo'ysangiz xarajat kamayadi.">
                    <input className="input mono" value={form.openai_fast_model || ""} onChange={set("openai_fast_model")} />
                  </Field>
                </div>
              </>
            ) : (
              <>
                {!s.anthropic_api_key && <div className="adm-warn">Claude API kaliti kiritilmagan — AI ishlamaydi.</div>}
                <Field label="Claude API kaliti" hint="console.anthropic.com dan olinadigan API kaliti (sk-ant-api… bilan boshlanadi). Claude obunasi tokeni bu yerda ishlamaydi.">
                  <KeyInput value={form.anthropic_api_key} onChange={set("anthropic_api_key")} placeholder={s.anthropic_api_key || "kiritilmagan"} />
                  {s.anthropic_api_key && <div><button type="button" className="btn ghost sm" onClick={() => clearKey("anthropic_api_key")}>Kalitni o'chirish</button></div>}
                </Field>
                <div className="grid c2">
                  <Field label="Asosiy model" hint="Masalan claude-opus-5-5">
                    <input className="input mono" value={form.llm_model || ""} onChange={set("llm_model")} />
                  </Field>
                  <Field label="Tezkor model" hint="Masalan claude-sonnet-5-5">
                    <input className="input mono" value={form.llm_fast_model || ""} onChange={set("llm_fast_model")} />
                  </Field>
                </div>
              </>
            )}
            <label className="adm-check">
              <input type="checkbox" checked={form.web_search === "1"} onChange={setBool("web_search")} />
              <span>Internetdan qidirishga ruxsat (bozor, tajriba, yangiliklar bo'yicha savollar uchun)</span>
            </label>
            <label className="adm-check">
              <input type="checkbox" checked={form.stt_fix !== "0"} onChange={setBool("stt_fix")} />
              <span>Ovozli xabarni AI tuzatadi: noto'g'ri eshitilgan so'zlar, ismlar va sheva kontekstga qarab to'g'rilanadi (ma'no o'zgarmaydi; 1–2 soniya qo'shadi).</span>
            </label>
            <label className="adm-check">
              <input type="checkbox" checked={form.auto_memory !== "0"} onChange={setBool("auto_memory")} />
              <span>Avtomatik xotira: suhbatda aytilgan barqaror faktlarni (tuzilma, obyektlar, kim nimaga javobgar, qarorlar) AI o'zi eslab qoladi. Ro'yxati «Xotira» bo'limida, o'chirish mumkin.</span>
            </label>
            <Field label="Rahbar yordamchisi uchun ko'rsatmalar" hint="AI rahbar bilan qanday gaplashishi va qanday ishlashi. Rahbarga qanday murojaat qilish, javob uslubi, nimaga e'tibor berish — shu yerda. Har suhbatda qo'llanadi.">
              <textarea className="textarea" rows={12} value={form.boss_instructions || ""} onChange={set("boss_instructions")} />
            </Field>
          </div>

          <div className="card col">
            <div><div className="h2">Ovoz va xotira</div><div className="sub small">Ovozli xabar va xotira qidiruvi (embedding) sozlamalari.</div></div>
            {prov === "openai" ? (
              <div className="hint">OpenAI kaliti yuqorida, «AI miya» bo'limida kiritiladi — ovoz va xotira ham shu kalit bilan ishlaydi.</div>
            ) : (
            <Field label="OpenAI API kaliti" hint="Ovozni matnga o'tkazish va xotira qidiruvi uchun. platform.openai.com dan olinadi.">
              <KeyInput value={form.openai_api_key} onChange={set("openai_api_key")} placeholder={s.openai_api_key || "kiritilmagan"} />
            </Field>
            )}
            <div className="grid c2">
              <Field label="Ovoz→matn modeli">
                <input className="input mono" value={form.stt_model || ""} onChange={set("stt_model")} />
              </Field>
              <Field label="Nutq tili" hint="Til aniq tanlansa, ovoz ancha to'g'ri taniladi.">
                <select className="select" value={form.stt_language || "uz"} onChange={set("stt_language")}>
                  <option value="uz">O'zbekcha</option>
                  <option value="ru">Ruscha</option>
                  <option value="auto">Avtomatik (aralash gapirilsa)</option>
                </select>
              </Field>
              <Field label="Xotira provayderi">
                <select className="select" value={form.embed_provider || "auto"} onChange={set("embed_provider")}>
                  <option value="auto">Avtomatik (OpenAI kaliti bo'lsa OpenAI, bo'lmasa zaxira)</option>
                  <option value="openai">OpenAI (eng sifatli)</option>
                  <option value="ollama">Ollama (lokal, bepul)</option>
                  <option value="hash">Zaxira (kalitsiz, sifat pastroq)</option>
                </select>
              </Field>
            </div>
            {form.embed_provider !== "ollama" && form.embed_provider !== "hash" && (
              <Field label="OpenAI embedding modeli">
                <input className="input mono" value={form.openai_embed_model || ""} onChange={set("openai_embed_model")} />
              </Field>
            )}
            {form.embed_provider === "ollama" && (
              <div className="grid c2">
                <Field label="Ollama manzili"><input className="input mono" value={form.ollama_url || ""} onChange={set("ollama_url")} /></Field>
                <Field label="Ollama embedding modeli"><input className="input mono" value={form.ollama_embed_model || ""} onChange={set("ollama_embed_model")} /></Field>
              </div>
            )}
            <div className="grid c2">
              <Field label="Xotiradan bo'laklar soni" hint="Har savolda xotiradan nechta bo'lak olinadi">
                <input className="input num" type="number" min="1" max="40" value={form.memory_top_k || ""} onChange={set("memory_top_k")} />
              </Field>
              <Field label="Suhbat tarixi" hint="Suhbatdan nechta oxirgi xabar yuboriladi">
                <input className="input num" type="number" min="2" max="200" value={form.history_messages || ""} onChange={set("history_messages")} />
              </Field>
            </div>
          </div>

          <div className="card col">
            <div><div className="h2">Ish vaqti va muddat</div><div className="sub small">Muddat faqat ish vaqtida sanaladi.</div></div>
            <div className="grid c2">
              <Field label="Ish boshlanishi"><input className="input num" type="time" value={form.work_start || ""} onChange={set("work_start")} /></Field>
              <Field label="Ish tugashi"><input className="input num" type="time" value={form.work_end || ""} onChange={set("work_end")} /></Field>
            </div>
            <div className="field">
              <label className="label">Ish kunlari</label>
              <div className="adm-days">
                {DAYS.map(([v, l]) => (
                  <label key={v} className={`adm-day ${days.has(v) ? "on" : ""}`}>
                    <input type="checkbox" checked={days.has(v)} onChange={() => toggleDay(v)} />
                    {l}
                  </label>
                ))}
              </div>
            </div>
            <div className="grid c2">
              <Field label="Qisqa vazifa muddati (soat)" hint="Qisqa savol uchun muddat, ish soatlarida">
                <input className="input num" type="number" min="1" max="48" step="0.5"
                  value={form.short_deadline_hours || ""} onChange={set("short_deadline_hours")} />
              </Field>
              <Field label="Kunlik hisobot vaqti" hint="Har kuni shu vaqtda rahbar chatiga kunlik hisobot tushadi (masalan 22:00)">
                <input className="input num" type="time" value={form.daily_report_time || ""} onChange={set("daily_report_time")} />
              </Field>
            </div>
          </div>

          <div className="card col">
            <div><div className="h2">Integratsiya</div><div className="sub small">Ulangan manbalar fon rejimida avtomatik yangilanadi.</div></div>
            <Field label="Yangilanish oralig'i (daqiqa)" hint="Google Sheets va API manbalari necha daqiqada qayta o'qiladi">
              <input className="input num" type="number" min="2" max="1440" style={{ maxWidth: 180 }}
                value={form.source_sync_minutes || ""} onChange={set("source_sync_minutes")} />
            </Field>
          </div>

          <div className="row">
            <button className="btn primary" disabled={busy || !dirty}>{busy ? "Saqlanmoqda…" : "Saqlash"}</button>
            {msg.ok && <span className="ok">{msg.ok}</span>}
            {msg.err && <span className="err">{msg.err}</span>}
            {!dirty && !msg.ok && <span className="muted small">O'zgarish yo'q</span>}
          </div>
        </form>

        <div className="col gap-l adm-side">
          <div className="card col">
            <div className="row between">
              <div className="h2">Xotira holati</div>
              {mem.indexed < mem.chunks && <Spinner />}
            </div>
            <div className="small">
              <div className="adm-kv"><span className="muted">Provayder</span><b>{providerName}</b></div>
              <div className="adm-kv"><span className="muted">Model</span><span className="mono">{mem.model || "—"}</span></div>
            </div>
            <div>
              <div className="row between small" style={{ marginBottom: 6 }}>
                <span><b className="num">{num(mem.indexed)}</b> / <span className="num">{num(mem.chunks)}</span> bo'lak indekslangan</span>
                <span className="muted num">{pct}%</span>
              </div>
              <div className="bar"><i className="green" style={{ width: `${pct}%` }} /></div>
            </div>
            <div className="small">
              {KINDS.map(([k, l]) => (
                <div key={k} className="adm-kv"><span className="muted">{l}</span><span className="num">{num((mem.by_kind || {})[k])}</span></div>
              ))}
              <div className="adm-kv"><span className="muted">Eslab qolingan faktlar</span><span className="num">{num(mem.facts)}</span></div>
            </div>
            <div>
              <button type="button" className="btn sm" onClick={reindex} disabled={reindexing}>{reindexing ? "Boshlanmoqda…" : "Qayta indekslash"}</button>
              <div className="hint">Embedding modeli o'zgarganda avtomatik bajariladi</div>
            </div>
          </div>

          <div className="card pad-0">
            <div style={{ padding: "16px 18px 6px" }}>
              <div className="h2">Shu oydagi AI sarfi</div>
              <div className="sub small">Foydalanuvchi va model kesimida.</div>
            </div>
            {usage.length === 0 ? (
              <Empty>Hali so'rov bo'lmagan</Empty>
            ) : (
              <div className="adm-scroll">
                <table className="table adm-usage">
                  <thead><tr><th>Foydalanuvchi</th><th>Model</th><th>So'rov</th><th>Kirish</th><th>Chiqish</th></tr></thead>
                  <tbody>
                    {usage.map((u, i) => (
                      <tr key={i}>
                        <td>{u.name || <span className="muted">Tizim</span>}</td>
                        <td className="mono small">{u.model}</td>
                        <td className="num">{num(u.calls)}</td>
                        <td className="num">{num(u.input_tokens)}</td>
                        <td className="num">{num(u.output_tokens)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
