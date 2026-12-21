"use client";
import { useState } from "react";
import { get, post, del } from "@/lib/api";
import { useApi, Pill, Spinner, Empty } from "@/components/ui";

const PROVIDER = { openai: "OpenAI", ollama: "Ollama", hash: "Zaxira (kalitsiz)" };
const KINDS = [["doc", "Hujjat / jadval"], ["msg", "Suhbat"], ["task", "Vazifa"], ["fact", "Fakt"]];
const KIND_LABEL = { doc: "Hujjat", msg: "Suhbat", task: "Vazifa", fact: "Fakt" };
const FILTERS = [["", "Hammasi"], ["doc", "Hujjat"], ["task", "Vazifa"], ["fact", "Fakt"]];
const num = (n) => Number(n || 0).toLocaleString("ru-RU");

function scopeLabel(f) {
  if (f.scope === "company") return "Kompaniya";
  if (f.scope === "department") return `Bo'lim: ${f.department || "—"}`;
  return `Shaxsiy: ${f.user_name || "—"}`;
}

function Result({ r }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="adm-mem-result" onClick={() => setOpen(!open)} title={open ? "Yig'ish" : "To'liq ko'rish"}>
      <div className="row wrap gap-s">
        <Pill>{KIND_LABEL[r.kind] || r.kind}</Pill>
        <b className="adm-mem-title">{r.title || "—"}</b>
        {r.department && <span className="small muted">{r.department}</span>}
        <span className="small muted">{r.created}</span>
        <span className="small muted mono adm-mem-score">{r.score}</span>
      </div>
      <div className={`adm-mem-text ${open ? "" : "clamp"}`}>{r.text}</div>
    </div>
  );
}

export default function AdminMemory({ user }) {
  // statlar va faktlar har 6 soniyada yangilanadi; qidiruv natijalari alohida holatda turadi
  const { data, error, loading, reload, setData } = useApi("/api/admin/memory", { interval: 6000 });
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [results, setResults] = useState(null);   // null — hali qidirilmagan
  const [searching, setSearching] = useState(false);
  const [searchErr, setSearchErr] = useState("");
  const [reindexing, setReindexing] = useState(false);
  const [note, setNote] = useState({ ok: "", err: "" });
  const [confirmId, setConfirmId] = useState(null);
  const [deleting, setDeleting] = useState(null);

  async function search(e, k) {
    if (e) e.preventDefault();
    const text = q.trim();
    const useKind = k !== undefined ? k : kind;
    if (!text) { setResults(null); setSearchErr(""); return; }
    setSearching(true); setSearchErr("");
    try {
      const r = await get(`/api/admin/memory?q=${encodeURIComponent(text)}&kind=${encodeURIComponent(useKind)}`);
      setResults(r.results || []);
    } catch (e2) {
      setSearchErr(e2.message);
    } finally {
      setSearching(false);
    }
  }

  function pickKind(k) {
    setKind(k);
    if (q.trim()) search(null, k);
  }

  async function reindex() {
    setReindexing(true); setNote({ ok: "", err: "" });
    try {
      await post("/api/memory/reindex");
      await reload();
      setNote({ ok: "Qayta indekslash boshlandi", err: "" });
    } catch (e2) {
      setNote({ ok: "", err: e2.message });
    } finally {
      setReindexing(false);
    }
  }

  async function removeFact(id) {
    if (confirmId !== id) { setConfirmId(id); return; }
    setDeleting(id); setNote({ ok: "", err: "" });
    try {
      await del(`/api/admin/facts/${id}`);
      setData((d) => (d ? { ...d, facts: (d.facts || []).filter((f) => f.id !== id) } : d));
      reload();
    } catch (e2) {
      setNote({ ok: "", err: e2.message });
    } finally {
      setDeleting(null); setConfirmId(null);
    }
  }

  if (error && !data) return <div className="page"><div className="err">{error}</div></div>;
  if (loading && !data) return <div className="page"><Empty><Spinner /></Empty></div>;

  const st = (data && data.stats) || { provider: "", model: "", chunks: 0, indexed: 0, by_kind: {}, facts: 0 };
  const facts = (data && data.facts) || [];
  const pct = st.chunks ? Math.round((100 * st.indexed) / st.chunks) : 100;
  const indexing = st.indexed < st.chunks;

  return (
    <div className="page">
      <div className="page-head">
        <div className="grow">
          <div className="h1">Xotira nazorati</div>
          <div className="sub">AI nimani eslab qolgani va ulangan ma'lumotdan nimani topishi.</div>
        </div>
        <div className="row wrap">
          {note.ok && <span className="ok">{note.ok}</span>}
          {note.err && <span className="err">{note.err}</span>}
          <button className="btn" onClick={reindex} disabled={reindexing}>
            {reindexing ? <><Spinner /> Boshlanmoqda…</> : "Qayta indekslash"}
          </button>
        </div>
      </div>

      {st.provider === "hash" && (
        <div className="adm-warn mb">
          Xotira zaxira rejimda ishlayapti — sifat past. Sozlamalar'ga OpenAI kalitini kiriting, shunda qidiruv ma'no bo'yicha ishlaydi.
        </div>
      )}

      <div className="grid c4 keep2">
        <div className="card stat"><b>{num(st.chunks)}</b><span>Jami bo'laklar</span></div>
        <div className="card stat">
          <b>{num(st.indexed)} <small className={`adm-mem-pct ${pct === 100 ? "t-green" : "t-yellow"}`}>{pct}%</small></b>
          <span>Indekslangan {indexing && <Spinner />}</span>
        </div>
        <div className="card stat"><b>{num(st.facts)}</b><span>Eslab qolingan faktlar</span></div>
        <div className="card stat">
          <b className="adm-mem-provider">{PROVIDER[st.provider] || st.provider || "—"}</b>
          <span>Embedding · <span className="mono adm-mem-model">{st.model || "—"}</span></span>
        </div>
      </div>

      <div className="card mt">
        <div className="bar"><i className="green" style={{ width: `${pct}%` }} /></div>
        <div className="adm-mem-kinds">
          {KINDS.map(([k, l]) => (
            <span key={k}><span className="muted">{l}</span> <b className="num">{num((st.by_kind || {})[k])}</b></span>
          ))}
        </div>
      </div>

      <div className="mt-l">
        <div className="h2">Qidiruvni sinash</div>
        <div className="sub small">AI ham har savolda aynan shu qidiruvdan foydalanadi.</div>
        <form className="adm-mem-search mt" onSubmit={search}>
          <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="masalan: dekabr oyida nechta xonadon sotildi" />
          <button className="btn primary" disabled={searching || !q.trim()}>{searching ? <><Spinner /> Qidirilmoqda…</> : "Qidirish"}</button>
        </form>
        <div className="tabs adm-mem-tabs mt">
          {FILTERS.map(([k, l]) => (
            <button key={k || "all"} type="button" className={`tab ${kind === k ? "active" : ""}`} onClick={() => pickKind(k)}>{l}</button>
          ))}
        </div>
        <div className="hint">Shaxsiy suhbatlar qidiruvga kirmaydi.</div>
        {searchErr && <div className="err mt">{searchErr}</div>}
        {results !== null && (
          <div className="card pad-0 mt">
            {results.length === 0
              ? <Empty>Hech narsa topilmadi</Empty>
              : results.map((r) => <Result key={r.id} r={r} />)}
          </div>
        )}
      </div>

      <div className="mt-l">
        <div className="row between">
          <div className="h2">Eslab qolingan faktlar</div>
          <span className="small muted">{facts.length} ta</span>
        </div>
        <div className="card pad-0 mt">
          {facts.length === 0 ? (
            <Empty>AI hali fakt eslab qolmagan</Empty>
          ) : (
            facts.map((f) => (
              <div key={f.id} className="adm-mem-fact">
                <div className="grow">
                  <div className="adm-mem-text">{f.text}</div>
                  <div className="row wrap small muted gap-s" style={{ marginTop: 4 }}>
                    <span className="pill plain">{scopeLabel(f)}</span>
                    <span>{f.created}</span>
                  </div>
                </div>
                <button type="button" className="btn sm danger" disabled={deleting === f.id}
                  onClick={() => removeFact(f.id)} onBlur={() => setConfirmId((c) => (c === f.id ? null : c))}>
                  {deleting === f.id ? <Spinner /> : confirmId === f.id ? "Rostdan o'chirilsinmi?" : "O'chirish"}
                </button>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
