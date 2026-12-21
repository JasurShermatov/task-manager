"use client";
import { useRef, useState } from "react";
import { api, post, del } from "@/lib/api";
import { useApi, Pill, Spinner, Empty, Modal } from "@/components/ui";

const KIND = { gsheet: "Google Sheets", api: "API", file: "Fayl", erp: "ERP" };
const KINDS = [["erp", "ERP"], ["gsheet", "Google Sheets"], ["api", "API"], ["file", "Fayl"]];
const BOSS_DEPT = "Rahbariyat"; // rahbarning o'z / kompaniya darajasidagi manbalari

/* 'YYYY-MM-DDTHH:MM:SSZ' (UTC) -> mahalliy 'DD.MM.YYYY HH:MM' */
function fmtTime(iso) {
  if (!iso) return "hali yangilanmagan";
  const d = new Date(iso);
  if (isNaN(d.getTime())) return iso;
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

function StatusPill({ status }) {
  if (status === "ok") return <Pill color="green">Ulangan</Pill>;
  if (status === "error") return <Pill color="red">Xato</Pill>;
  if (status === "syncing") return <Pill color="yellow">Yuklanmoqda…</Pill>;
  return <Pill>Yangi</Pill>;
}

function SourceCard({ s, onChange, onDeleted }) {
  const [busy, setBusy] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState("");
  const tables = s.tables || [];
  const url = s.config && (s.config.url || s.config.base_url);

  async function sync() {
    setBusy("sync"); setErr("");
    try {
      const r = await post(`/api/sources/${s.id}/sync`);
      if (r && r.source) onChange(r.source);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy("");
    }
  }

  async function remove() {
    if (!confirm) { setConfirm(true); return; }
    setBusy("del"); setErr("");
    try {
      await del(`/api/sources/${s.id}`);
      onDeleted(s.id);
    } catch (e) {
      setErr(e.message); setBusy(""); setConfirm(false);
    }
  }

  return (
    <div className="card src-card">
      <div className="row between top">
        <div className="grow">
          <div className="row wrap gap-s">
            <span className="h2 src-name">{s.name}</span>
            <span className="src-kind">{KIND[s.kind] || s.kind}</span>
          </div>
          {url && (
            s.kind === "gsheet"
              ? <a className="src-url" href={url} target="_blank" rel="noreferrer noopener">{url}</a>
              : <div className="src-url">{url}</div>
          )}
        </div>
        <StatusPill status={s.status} />
      </div>

      {s.status === "error" && s.error && <div className="src-error">{s.error}</div>}
      {s.status === "ok" && s.error && <div className="hint" style={{ marginTop: 10 }}>Ba'zi ro'yxatlar o'qilmadi: {s.error}</div>}

      <div className="src-meta">
        <span><b className="num">{(s.tables || []).length}</b> jadval</span>
        <span><b className="num">{Number(s.rows || 0).toLocaleString("ru-RU")}</b> qator</span>
        <span>Yangilangan: {fmtTime(s.last_sync)}</span>
      </div>

      {tables.length > 0 && (
        <div className="src-tables">
          <button type="button" className="src-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
            <span className={`src-caret ${open ? "open" : ""}`}>▸</span> Jadvallar · {tables.length}
          </button>
          {open && (
            <div className="col gap-s mt">
              {tables.map((t) => (
                <div key={t.table} className="src-table">
                  <div className="row between">
                    <b>{t.label || t.table}</b>
                    <span className="small muted num">{Number(t.rows || 0).toLocaleString("ru-RU")} qator</span>
                  </div>
                  <div className="src-cols">{(t.columns || []).join(" · ")}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {err && <div className="err mt">{err}</div>}

      <div className="row wrap mt">
        <button type="button" className="btn sm" disabled={!!busy} onClick={sync}>
          {busy === "sync" ? <><Spinner /> Yangilanmoqda…</> : "Yangilash"}
        </button>
        <button type="button" className="btn sm danger" disabled={!!busy} onClick={remove} onBlur={() => setConfirm(false)}>
          {busy === "del" ? <><Spinner /> O'chirilmoqda…</> : confirm ? "Rostdan o'chirilsinmi?" : "O'chirish"}
        </button>
      </div>
    </div>
  );
}

function AddModal({ user, departments, onClose, onReload }) {
  const isHead = true; // manba shaxsiy — bo'lim tanlanmaydi
  const [kind, setKind] = useState("erp");
  // rahbar/admin uchun ro'yxat boshida «Rahbariyat»; rahbarda u default tanlov
  const deptOptions = departments.includes(BOSS_DEPT) ? departments : [BOSS_DEPT, ...departments];
  const [department, setDepartment] = useState(user.role === "boss" ? BOSS_DEPT : (departments[0] || BOSS_DEPT));
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [headerName, setHeaderName] = useState("Authorization");
  const [headerValue, setHeaderValue] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [erpUrl, setErpUrl] = useState("");
  const [erpLogin, setErpLogin] = useState("");
  const [erpPass, setErpPass] = useState("");
  const [erpEps, setErpEps] = useState(null);     // null — hali tekshirilmagan
  const [erpSel, setErpSel] = useState(() => new Set());
  const [erpQ, setErpQ] = useState("");
  const [erpAll, setErpAll] = useState(true);    // to'liq kirish: hamma ro'yxat
  const [checking, setChecking] = useState(false);

  async function erpCheck() {
    setErr("");
    if (!erpUrl.trim() || !erpLogin.trim() || !erpPass) { setErr("ERP manzili, login va parolni kiriting"); return; }
    setChecking(true);
    try {
      const r = await post("/api/sources/erp/discover", { base_url: erpUrl.trim(), login: erpLogin.trim(), password: erpPass });
      setErpEps(r.endpoints || []);
      setErpUrl(r.base_url || erpUrl);
      if (!name.trim() && r.title) setName(r.title);
    } catch (e2) { setErr(e2.message); setErpEps(null); } finally { setChecking(false); }
  }
  function erpToggle(path) {
    setErpSel((p) => { const n = new Set(p); if (n.has(path)) n.delete(path); else n.add(path); return n; });
  }
  const fileRef = useRef(null);

  function switchKind(k) { setKind(k); setErr(""); }

  async function submit(e) {
    e.preventDefault();
    if (busy) return;
    setErr("");
    if (!isHead && !department.trim()) { setErr("Bo'limni tanlang"); return; }
    if (kind === "erp" && !erpEps) { erpCheck(); return; }
    if (kind === "erp" && !erpAll && erpSel.size === 0) { setErr("Kamida bitta ro'yxatni belgilang"); return; }
    if (kind !== "file" && kind !== "erp" && !name.trim()) { setErr("Manba nomini kiriting"); return; }
    if (kind !== "file" && kind !== "erp" && !url.trim()) { setErr(kind === "gsheet" ? "Jadval havolasini kiriting" : "API manzilini kiriting"); return; }
    if (kind === "file" && !file) { setErr("Fayl tanlang"); return; }
    setBusy(true);
    try {
      let r;
      const dep = isHead ? undefined : department.trim();
      if (kind === "erp") {
        r = await post("/api/sources", { kind, name: name.trim() || "ERP", base_url: erpUrl.trim(), login: erpLogin.trim(), password: erpPass, all: erpAll, paths: erpAll ? [] : Array.from(erpSel), department: dep });
      } else if (kind === "gsheet") {
        r = await post("/api/sources", { kind, name: name.trim(), url: url.trim(), department: dep });
      } else if (kind === "api") {
        r = await post("/api/sources", { kind, name: name.trim(), url: url.trim(), header_name: headerName.trim(), header_value: headerValue.trim(), department: dep });
      } else {
        const form = new FormData();
        form.append("kind", "file");
        form.append("name", name.trim());
        if (dep) form.append("department", dep);
        form.append("file", file, file.name);
        r = await api("/api/sources", { method: "POST", form });
      }
      onReload();
      if (r && r.source && r.source.status === "error") {
        setErr(`${r.source.error || "Manbani o'qib bo'lmadi"} — manba ro'yxatga qo'shildi, tuzatib «Yangilash»ni bosing yoki o'chirib qayta ulang.`);
      } else {
        onClose();
      }
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title="Manba ulash" onClose={busy ? undefined : onClose}>
      <form className="col" onSubmit={submit}>
        <div className="tabs src-kind-tabs">
          {KINDS.map(([k, label]) => (
            <button key={k} type="button" className={`tab ${kind === k ? "active" : ""}`} onClick={() => switchKind(k)}>{label}</button>
          ))}
        </div>

        {!isHead && (
          <div className="field">
            <label className="label">Bo'lim</label>
            <select className="select" value={department} onChange={(e) => setDepartment(e.target.value)}>
              {deptOptions.map((d) => <option key={d} value={d}>{d}</option>)}
            </select>
            <div className="hint">
              {department === BOSS_DEPT
                ? "\"Rahbariyat\" manbalarini faqat rahbar ko'radi."
                : "Bu manbani shu bo'lim boshlig'i va rahbar ko'radi."}
              {departments.length === 0 && " Bo'lim boshliqlari qo'shilgach, ularning bo'limlari ham shu ro'yxatda chiqadi."}
            </div>
          </div>
        )}

        <div className="field">
          <label className="label">Nom{kind === "file" || kind === "erp" ? " (ixtiyoriy)" : ""}</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)}
            placeholder={kind === "erp" ? "masalan: SAFF ERP" : kind === "gsheet" ? "masalan: Sotuv jadvali" : kind === "api" ? "masalan: ERP — sotuvlar" : "bo'sh qolsa fayl nomi olinadi"} />
        </div>

        {kind === "erp" && (
          <>
            <div className="field">
              <label className="label" htmlFor="erp-url">ERP manzili</label>
              <input id="erp-url" className="input" value={erpUrl} onChange={(e) => { setErpUrl(e.target.value); setErpEps(null); }} placeholder="https://txt.safferp.uz" />
            </div>
            <div className="grid c2">
              <div className="field">
                <label className="label" htmlFor="erp-login">Login</label>
                <input id="erp-login" className="input" value={erpLogin} onChange={(e) => { setErpLogin(e.target.value); setErpEps(null); }} autoComplete="off" />
              </div>
              <div className="field">
                <label className="label" htmlFor="erp-pass">Parol</label>
                <input id="erp-pass" className="input" type="password" value={erpPass} onChange={(e) => { setErpPass(e.target.value); setErpEps(null); }} autoComplete="new-password" />
              </div>
            </div>
            <div className="hint">ERP'da faqat ko'rish huquqi bor alohida foydalanuvchi yarating va shuni kiriting (admin emas). Tizim o'zi kiradi, token eskirsa o'zi yangilaydi va ma'lumotni muntazam tortib turadi. Parol shifrlangan holda saqlanadi.</div>
            {erpEps === null ? (
              <div><button type="button" className="btn" onClick={erpCheck} disabled={checking}>{checking ? <><Spinner /> Tekshirilmoqda…</> : "Ulanishni tekshirish"}</button></div>
            ) : (
              <div className="col">
                <div className="src-erp-ok">Ulanish tekshirildi: ERP'da {erpEps.length} ta ro'yxat topildi.</div>
                <label className="src-erp-mode">
                  <input type="radio" name="erp-mode" checked={erpAll} onChange={() => setErpAll(true)} />
                  <span><b>To'liq kirish</b> — hamma ro'yxat ulanadi ({erpEps.length} ta). Foydalanuvchi roli nimani ko'rsa, AI ham shuni ko'radi.</span>
                </label>
                <label className="src-erp-mode">
                  <input type="radio" name="erp-mode" checked={!erpAll} onChange={() => setErpAll(false)} />
                  <span><b>Tanlab ulash</b> — faqat kerakli ro'yxatlar{!erpAll ? ` (${erpSel.size} ta tanlandi)` : ""}</span>
                </label>
                {!erpAll && (
                  <div className="field">
                    <input id="erp-q" className="input" value={erpQ} onChange={(e) => setErpQ(e.target.value)} placeholder="Qidirish: sotuv, shartnoma, to'lov, sales…" aria-label="Ro'yxatlardan qidirish" />
                    <div className="src-erp-list">
                      {erpEps.filter((e) => { const q = erpQ.trim().toLowerCase(); return !q || `${e.label} ${e.path} ${e.tag}`.toLowerCase().includes(q); }).slice(0, 300).map((e) => (
                        <label key={e.path} className="src-erp-row">
                          <input type="checkbox" checked={erpSel.has(e.path)} onChange={() => erpToggle(e.path)} />
                          <span className="grow">
                            <span className="src-erp-name">{e.label}</span>
                            <span className="src-erp-path">{e.tag ? `${e.tag} · ` : ""}{e.path}</span>
                          </span>
                        </label>
                      ))}
                    </div>
                  </div>
                )}
                <div className="hint">{erpAll
                  ? "Birinchi yuklash 1–3 daqiqa oladi va fonda ketadi. Keyin AI savol berganda kerakli jadval shu zahoti yangilanadi; to'liq aylanish har 10 daqiqada."
                  : "Rol ruxsat bermagan ro'yxatlar «ruxsat yo'q» deb ko'rsatiladi."}</div>
              </div>
            )}
          </>
        )}

        {kind === "gsheet" && (
          <div className="field">
            <label className="label">Havola</label>
            <input className="input" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://docs.google.com/spreadsheets/d/…" />
            <div className="hint">Jadvalda: Ulashish → "Havolasi bor har kim" → Ko'ruvchi. Hamma varaqlar o'qiladi va har 15 daqiqada yangilanadi.</div>
          </div>
        )}

        {kind === "api" && (
          <>
            <div className="field">
              <label className="label">Manzil</label>
              <input className="input" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://erp.example.uz/api/sales" />
              <div className="hint">JSON qaytaradigan GET manzil. Har 15 daqiqada qayta o'qiladi.</div>
            </div>
            <div className="grid c2">
              <div className="field">
                <label className="label">Sarlavha nomi</label>
                <input className="input" value={headerName} onChange={(e) => setHeaderName(e.target.value)} placeholder="Authorization" />
              </div>
              <div className="field">
                <label className="label">Sarlavha qiymati</label>
                <input className="input" type="password" value={headerValue} onChange={(e) => setHeaderValue(e.target.value)} autoComplete="off" />
                <div className="hint">masalan: Bearer &lt;token&gt;</div>
              </div>
            </div>
          </>
        )}

        {kind === "file" && (
          <div className="field">
            <label className="label">Fayl</label>
            <input ref={fileRef} type="file" hidden accept=".xlsx,.csv,.pdf,.docx,.txt"
              onChange={(e) => setFile((e.target.files && e.target.files[0]) || null)} />
            <button type="button" className="src-drop" onClick={() => fileRef.current && fileRef.current.click()}>
              {file ? <><b>📎 {file.name}</b><span className="small muted">{(file.size / 1024 / 1024).toFixed(2)} MB · almashtirish uchun bosing</span></>
                : <><b>Fayl tanlash</b><span className="small muted">.xlsx, .csv, .pdf, .docx, .txt — 30 MB gacha</span></>}
            </button>
            <div className="hint">Excel/CSV — jadval sifatida (AI aniq hisoblaydi), PDF/Word/matn — hujjat sifatida xotiraga tushadi.</div>
          </div>
        )}

        {err && <div className="err">{err}</div>}

        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn ghost" onClick={onClose} disabled={busy}>Bekor qilish</button>
          <button type="submit" className="btn primary" disabled={busy}>
            {busy ? <><Spinner /> Ulanmoqda…</> : kind === "erp" && !erpEps ? "Tekshirish" : "Ulash"}
          </button>
        </div>
        {busy && <div className="hint">Katta jadval 10–20 soniya olishi mumkin.</div>}
      </form>
    </Modal>
  );
}

export default function Sources({ user }) {
  const { data, error, loading, reload, setData } = useApi("/api/sources", { interval: 6000 });
  const [adding, setAdding] = useState(false);
  const isHead = user.role !== "admin"; // administrator hamma manbani bo'lim bo'yicha ko'radi

  const sources = (data && data.sources) || [];
  const departments = (data && data.departments) || [];

  const onChange = (src) => setData((d) => (d ? { ...d, sources: d.sources.map((x) => (x.id === src.id ? src : x)) } : d));
  const onDeleted = (id) => setData((d) => (d ? { ...d, sources: d.sources.filter((x) => x.id !== id) } : d));

  // rahbar/admin uchun bo'lim bo'yicha guruhlash
  const groups = [];
  if (!isHead) {
    const map = {};
    for (const s of sources) (map[s.department || "—"] = map[s.department || "—"] || []).push(s);
    for (const dep of Object.keys(map).sort((a, b) => a.localeCompare(b))) groups.push([dep, map[dep]]);
  }

  return (
    <div className="page">
      <div className="page-head">
        <div className="grow">
          <div className="h1">Integratsiyalar</div>
          <div className="sub">{user.role === "boss"
            ? "Bu yerda faqat siz ulagan manbalar turadi. Bo'lim boshliqlari o'z manbalarini o'zlari ulaydi — ular bu ro'yxatda ko'rinmaydi, lekin AI yordamchingiz savolingizga javob berishda ulardan ma'lumot oladi."
            : "Ulangan manbalardan AI aniq raqamlarni o'qiydi. Manbani siz ulaysiz va siz uzasiz; uni boshqa bo'limlar ko'rmaydi. Rahbarning AI yordamchisi undan ma'lumot ola oladi."}</div>
        </div>
        <button className="btn primary" onClick={() => setAdding(true)}>+ Manba ulash</button>
      </div>

      {error && <div className="err mb">{error}</div>}
      {loading && !data && <div className="empty"><Spinner /></div>}

      {data && sources.length === 0 && (
        <div className="card"><Empty>Hali manba ulanmagan. Google Sheets havolasi, ERP API manzili yoki Excel fayl ulang.</Empty></div>
      )}

      {data && sources.length > 0 && isHead && (
        <div className="grid auto src-grid">
          {sources.map((s) => <SourceCard key={s.id} s={s} onChange={onChange} onDeleted={onDeleted} />)}
        </div>
      )}

      {data && sources.length > 0 && !isHead && groups.map(([dep, list]) => (
        <section key={dep} className="src-group">
          <div className="src-group-title">
            <span className="h2">{dep}</span>
            <span className="small muted">{list.length} ta manba</span>
          </div>
          <div className="grid auto src-grid">
            {list.map((s) => <SourceCard key={s.id} s={s} onChange={onChange} onDeleted={onDeleted} />)}
          </div>
        </section>
      ))}

      {adding && <AddModal user={user} departments={departments} onClose={() => setAdding(false)} onReload={reload} />}
    </div>
  );
}
