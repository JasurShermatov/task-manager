"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { post, uploadFiles } from "@/lib/api";
import { useApi, TaskCard, Spinner, Empty } from "@/components/ui";

const EMPTY = { text: "", files: [], busy: "", err: "", result: null, drafted: false };
const ORDER = { overdue: 0, incomplete: 1, open: 2 };
const ACTIVE = ["open", "overdue", "incomplete"];
const FINISHED = ["done", "late"];

/* Bitta vazifaga javob formasi. Holat (matn, fayllar) ota komponentda vazifa id'si bo'yicha saqlanadi. */
function AnswerForm({ task, st, patch, onSent }) {
  const fileRef = useRef(null);
  const busy = st.busy;

  async function pick(e) {
    const list = Array.from(e.target.files || []);
    e.target.value = "";
    if (!list.length) return;
    patch({ busy: "upload", err: "" });
    try {
      const up = await uploadFiles(list);
      patch((s) => ({ files: [...s.files, ...up], busy: "" }));
    } catch (er) {
      patch({ busy: "", err: er.message });
    }
  }

  async function draft() {
    patch({ busy: "draft", err: "", result: null });
    try {
      const r = await post(`/api/tasks/${task.id}/draft`);
      const d = String((r && r.draft) || "").trim();
      if (!d || d.startsWith("⚠️")) {
        patch({ busy: "", err: d ? d.replace(/^⚠️\s*/, "") : "AI qoralama tayyorlay olmadi" });
      } else {
        patch((s) => ({ busy: "", drafted: true, text: s.text.trim() ? `${s.text.trimEnd()}\n\n${d}` : d }));
      }
    } catch (er) {
      patch({ busy: "", err: er.message });
    }
  }

  async function send() {
    const text = st.text.trim();
    if (!text && !st.files.length) return;
    patch({ busy: "send", err: "", result: null });
    try {
      const r = await post(`/api/tasks/${task.id}/answer`, { text, file_ids: st.files.map((f) => f.id) });
      const t = r.task;
      if (t.asking) {
        patch({ ...EMPTY, result: { color: "yellow", text: "Bu savol sifatida rahbarga yuborildi. Javobi kelguncha vazifa jarayonda turadi, muddat nazorati to'xtaydi." } });
      } else if (t.status === "incomplete") {
        const why = String(t.ai_comment || "so'ralgan narsa to'liq berilmagan").replace(/[.\s]+$/, "");
        patch({ busy: "", files: [], drafted: false, result: { color: "yellow", text: `AI: javob to'liq emas — ${why}. To'ldirib qayta yuboring.` } });
      } else {
        patch({ ...EMPTY });
      }
      onSent(t);
    } catch (er) {
      patch({ busy: "", err: er.message });
    }
  }

  const canSend = !busy && (st.text.trim() || st.files.length > 0);

  return (
    <div className="head-form">
      <textarea
        className="textarea"
        placeholder="Javobingizni yozing… Vazifa tushunarsiz bo'lsa — savolingizni yozing, rahbarga boradi"
        value={st.text}
        disabled={busy === "send"}
        onChange={(e) => patch({ text: e.target.value })}
        onKeyDown={(e) => { if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && canSend) send(); }}
      />
      {st.files.length > 0 && (
        <div className="head-chips">
          {st.files.map((f) => (
            <span key={f.id} className="head-chip" title={f.name}>
              <span className="head-chip-name">📎 {f.name}</span>
              <button type="button" aria-label="Olib tashlash" onClick={() => patch((s) => ({ files: s.files.filter((x) => x.id !== f.id) }))}>×</button>
            </span>
          ))}
        </div>
      )}
      {busy === "draft" && (
        <div className="head-note"><Spinner /> AI ma'lumotlardan qoralama tayyorlayapti… (1 daqiqagacha)</div>
      )}
      {st.drafted && !busy && <div className="hint">Qoralamani tekshirib, keyin yuboring</div>}
      {st.err && <div className="err">{st.err}</div>}
      {st.result && <div className={`head-result ${st.result.color}`}>{st.result.text}</div>}
      <div className="head-actions">
        <input ref={fileRef} type="file" multiple hidden onChange={pick} />
        <button type="button" className="btn sm" disabled={!!busy} onClick={() => fileRef.current && fileRef.current.click()}>
          {busy === "upload" ? <><Spinner /> Yuklanmoqda…</> : "📎 Fayl biriktirish"}
        </button>
        <button type="button" className="btn sm" disabled={!!busy} onClick={draft}>
          {busy === "draft" ? <><Spinner /> Tayyorlanmoqda…</> : "✨ AI qoralama"}
        </button>
        <span className="grow" />
        <button type="button" className="btn primary" disabled={!canSend} onClick={send}>
          {busy === "send" ? <><Spinner /> AI tekshiryapti…</> : "Javob yuborish"}
        </button>
      </div>
    </div>
  );
}

/* To'liq emas deb qaytgan vazifada oldingi urinishlar */
function History({ answers }) {
  if (!answers || !answers.length) return null;
  return (
    <div className="head-history">
      <div className="label">Oldingi javoblar</div>
      {answers.map((a) => (
        <div key={a.id} className="head-history-item">
          <div className="small muted">{a.at}</div>
          {a.text && <div className="head-history-text">{a.text}</div>}
          {a.ai_comment && <div className={`small ${a.ai_complete === 0 ? "t-yellow" : "muted"}`}>AI bahosi: {a.ai_comment}</div>}
        </div>
      ))}
    </div>
  );
}

export default function MyTasks({ user }) {
  const { data, error, loading, reload, setData } = useApi("/api/tasks", { interval: 10000 });
  const [tab, setTab] = useState("active");
  const [forms, setForms] = useState({});   // { [taskId]: {text, files, busy, err, result, drafted} }
  const [flash, setFlash] = useState("");
  const flashTimer = useRef(null);

  useEffect(() => () => { if (flashTimer.current) clearTimeout(flashTimer.current); }, []);

  const patch = useCallback((id, p) => {
    setForms((m) => {
      const cur = m[id] || EMPTY;
      const next = typeof p === "function" ? p(cur) : p;
      return { ...m, [id]: { ...cur, ...next } };
    });
  }, []);

  function onSent(t) {
    setData((d) => (d ? { ...d, tasks: d.tasks.map((x) => (x.id === t.id ? t : x)) } : d));
    if (t.status !== "incomplete") {
      setFlash(`«${t.title}» — javob qabul qilindi${t.status === "late" ? " (muddatdan kech)" : ""}.`);
      if (flashTimer.current) clearTimeout(flashTimer.current);
      flashTimer.current = setTimeout(() => setFlash(""), 7000);
    }
    reload();
  }

  const tasks = (data && data.tasks) || [];
  const active = tasks
    .filter((t) => ACTIVE.includes(t.status))
    .sort((a, b) => (ORDER[a.status] - ORDER[b.status]) || (a.seconds_left - b.seconds_left));
  const finished = tasks.filter((t) => FINISHED.includes(t.status));
  const overdue = active.filter((t) => t.status === "overdue").length;
  const incomplete = active.filter((t) => t.status === "incomplete").length;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="h1">Vazifalarim</div>
          <div className="sub">
            {active.length === 0
              ? "Rahbar bergan vazifalar shu yerda chiqadi. Har biriga alohida javob bering."
              : <>
                  {active.length} ta faol vazifa
                  {overdue > 0 && <span className="t-red"> · {overdue} tasining muddati o'tgan</span>}
                  {incomplete > 0 && <span className="t-yellow"> · {incomplete} tasi to'liq emas</span>}
                </>}
          </div>
        </div>
        <div className="tabs">
          <button className={`tab ${tab === "active" ? "active" : ""}`} onClick={() => setTab("active")}>Faol · {active.length}</button>
          <button className={`tab ${tab === "done" ? "active" : ""}`} onClick={() => setTab("done")}>Bajarilgan · {finished.length}</button>
        </div>
      </div>

      {flash && <div className="head-result green head-flash">✓ {flash}</div>}
      {error && <div className="err mb">{error}</div>}
      {loading && !data && <div className="empty"><Spinner /></div>}

      {data && tab === "active" && (
        active.length === 0
          ? <Empty>Faol vazifa yo'q</Empty>
          : <div className="col gap-l head-list">
              {active.map((t) => (
                <TaskCard key={t.id} task={t} showAssignee={false} tint>
                  {t.status === "incomplete" && <History answers={(t.answers || []).slice(0, -1)} />}
                  <AnswerForm task={t} st={forms[t.id] || EMPTY} patch={(p) => patch(t.id, p)} onSent={onSent} />
                </TaskCard>
              ))}
            </div>
      )}

      {data && tab === "done" && (
        finished.length === 0
          ? <Empty>Hali bajarilgan vazifa yo'q</Empty>
          : <div className="col head-list">
              {finished.map((t) => <TaskCard key={t.id} task={t} showAssignee={false} />)}
            </div>
      )}
    </div>
  );
}
