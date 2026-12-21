"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, put, api, uploadFiles } from "@/lib/api";
import { serverStt, dictationSupported, startDictation } from "@/lib/dictation";
import { Icon, Md, TaskCard, Modal, Spinner, Empty, Avatar } from "@/components/ui";
import { Attachments, isImage, cleanText, mmss } from "@/components/views/Chat";

const SEEN_KEY = "tm_group_seen";

function markSeen(id) {
  if (!id) return;
  try {
    const cur = Number(window.localStorage.getItem(SEEN_KEY) || 0);
    if (id > cur) window.localStorage.setItem(SEEN_KEY, String(id));
  } catch {}
}

function membersLine(members) {
  const n = members.length;
  if (!n) return "A'zolar yo'q";
  const names = members.slice(0, 2).map((m) => m.name).join(", ");
  return n > 2 ? `${n} a'zo · ${names} va yana ${n - 2} kishi` : `${n} a'zo · ${names}`;
}

function MembersModal({ base, candidates, members, onClose, onSaved }) {
  const [sel, setSel] = useState(() => new Set(members.filter((m) => m.role !== "boss").map((m) => m.id)));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  function toggle(id) {
    setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  }
  async function save() {
    setBusy(true); setErr("");
    try {
      await put(`${base}/members`, { user_ids: Array.from(sel) });
      onSaved();
    } catch (e) {
      setErr(e.message); setBusy(false);
    }
  }

  return (
    <Modal title="Guruh a'zolari" onClose={onClose}>
      <div className="sub mb">Guruhda siz doim borsiz. Qaysi bo'lim boshliqlari qatnashishini belgilang.</div>
      {candidates.length === 0 ? (
        <Empty>Bo'lim boshliqlari hali qo'shilmagan</Empty>
      ) : (
        <>
          <div className="row between mb">
            <span className="small muted">{sel.size} / {candidates.length} tanlangan</span>
            <div className="row gap-s">
              <button type="button" className="btn sm" onClick={() => setSel(new Set(candidates.map((c) => c.id)))}>Hammasini belgilash</button>
              <button type="button" className="btn ghost sm" onClick={() => setSel(new Set())}>Tozalash</button>
            </div>
          </div>
          <div className="grp-list">
            {candidates.map((c) => (
              <label key={c.id} className="grp-item">
                <input type="checkbox" checked={sel.has(c.id)} onChange={() => toggle(c.id)} />
                <Avatar name={c.name} />
                <div className="grow">
                  <div style={{ fontWeight: 600, lineHeight: 1.25 }}>{c.name}</div>
                  <div className="small muted">{c.department}</div>
                </div>
              </label>
            ))}
          </div>
        </>
      )}
      {err && <div className="err mt">{err}</div>}
      <div className="row mt" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="btn" onClick={onClose}>Bekor qilish</button>
        <button type="button" className="btn primary" disabled={busy || candidates.length === 0} onClick={save}>{busy ? "Saqlanmoqda…" : "Saqlash"}</button>
      </div>
    </Modal>
  );
}

export default function Group({ user, groupId, onBack }) {
  const base = `/api/groups/${groupId}`;
  const isBoss = user.role === "boss";
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [text, setText] = useState("");
  const [files, setFiles] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState(null);
  const [err, setErr] = useState("");
  const [recording, setRecording] = useState(false);
  const [recSec, setRecSec] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [membersOpen, setMembersOpen] = useState(false);

  const scrollRef = useRef(null);
  const taRef = useRef(null);
  const fileRef = useRef(null);
  const atBottom = useRef(true);
  const sig = useRef("");
  const sendingRef = useRef(false);
  const alive = useRef(true);
  const rec = useRef({ recorder: null, stream: null, chunks: [], timer: null });

  const toBottom = useCallback(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);

  const load = useCallback(async (force = false) => {
    const r = await get(base);
    if (!alive.current) return;
    const ms = r.messages || [];
    const last = ms.length ? ms[ms.length - 1].id : 0;
    const s = `${ms.length}:${last}:${(r.members || []).length}:${r.member ? 1 : 0}:${(r.candidates || []).length}:${r.ai_busy ? 1 : 0}`;
    if (force || s !== sig.current) {
      sig.current = s;
      setData({ ...r, messages: ms, members: r.members || [], candidates: r.candidates || [] });
    }
    markSeen(last);
  }, []);

  // birinchi yuklash + har 4 soniyada yangilash (yuborish paytida emas)
  useEffect(() => {
    alive.current = true;
    (async () => {
      try { await load(true); } catch (e) { if (alive.current) setErr(e.message); }
      if (alive.current) setLoading(false);
    })();
    const t = setInterval(() => { if (!sendingRef.current) load().catch(() => {}); }, 2000);
    return () => { alive.current = false; clearInterval(t); };
  }, [load]);

  useEffect(() => {
    if (!atBottom.current) return;
    toBottom();
    const id = requestAnimationFrame(toBottom);
    return () => cancelAnimationFrame(id);
  }, [data, pending, loading, toBottom]);


  // chiqishda mikrofonni bo'shatish
  useEffect(() => () => {
    const r = rec.current;
    if (r.timer) clearInterval(r.timer);
    if (r.dictation) r.dictation.abort();
    try { if (r.recorder && r.recorder.state !== "inactive") { r.recorder.onstop = null; r.recorder.stop(); } } catch {}
    if (r.stream) r.stream.getTracks().forEach((t) => t.stop());
  }, []);

  function onScroll() {
    const el = scrollRef.current;
    if (el) atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
  }

  const canSend = (text.trim().length > 0 || files.length > 0) && !sending && !uploading && !transcribing;

  async function send() {
    if (!canSend) return;
    const t = text.trim();
    const sent = files;
    const before = data ? data.messages.length : 0;
    setPending({ content: t, files: sent });
    setText(""); setFiles([]); setErr("");
    setSending(true); sendingRef.current = true; atBottom.current = true;
    try {
      await post(base, { text: t, file_ids: sent.map((f) => f.id) });
      await load(true);
      if (alive.current) setPending(null);
    } catch (e) {
      if (!alive.current) return;
      setErr(e.message);
      // xabar serverga yetib borgan bo'lishi mumkin (AI ishlovi uzilib qolsa)
      let stored = false;
      try {
        const r = await get(base);
        const ms = r.messages || [];
        const mine = [...ms].reverse().find((m) => m.mine);
        stored = !!mine && ms.length > before && cleanText(mine.content) === t;
        sig.current = "";
        setData({ ...r, messages: ms, members: r.members || [], candidates: r.candidates || [] });
      } catch {}
      setPending(null);
      if (!stored) { setText(t); setFiles(sent); }
    } finally {
      sendingRef.current = false;
      if (alive.current) { setSending(false); if (taRef.current) taRef.current.focus(); }
    }
  }

  function onKey(e) {
    if (e.key === "Enter" && !e.shiftKey && !(e.nativeEvent && e.nativeEvent.isComposing)) {
      e.preventDefault();
      send();
    }
  }

  async function attach(list) {
    const arr = Array.from(list || []);
    if (!arr.length) return;
    setUploading(true); setErr("");
    try {
      const up = await uploadFiles(arr);
      setFiles((f) => [...f, ...up]);
    } catch (e) {
      setErr(e.message);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  function onPaste(e) {
    const fs = Array.from((e.clipboardData && e.clipboardData.files) || []);
    if (fs.length) { e.preventDefault(); attach(fs); }
  }

  async function toggleRec() {
    const r = rec.current;
    if (recording) {
      if (r.dictation) { r.dictation.stop(); return; }
      try { if (r.recorder && r.recorder.state !== "inactive") r.recorder.stop(); } catch {}
      return;
    }
    setErr("");
    // Serverda ovoz→matn kaliti bo'lmasa — brauzerning o'z diktovkasi (kalit kerak emas)
    if (!(await serverStt())) {
      if (!dictationSupported()) {
        setErr("Ovozli xabar hozircha faqat Chrome, Edge yoki Safari brauzerida ishlaydi. Matn bilan yozing.");
        return;
      }
      try {
        r.dictation = startDictation({
          onText: (got) => { if (alive.current) setText((p) => (p.trim() ? `${p.trimEnd()} ${got}` : got)); },
          onError: (m) => { if (alive.current) setErr(m); },
          onEnd: () => {
            r.dictation = null;
            if (r.timer) { clearInterval(r.timer); r.timer = null; }
            if (alive.current) { setRecording(false); if (taRef.current) taRef.current.focus(); }
          },
        });
        setRecSec(0); setRecording(true);
        r.timer = setInterval(() => setRecSec((x) => x + 1), 1000);
      } catch {
        r.dictation = null;
        setErr("Ovoz yozishni boshlab bo'lmadi");
      }
      return;
    }
    if (typeof navigator === "undefined" || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      setErr("Bu brauzer ovoz yozishni qo'llab-quvvatlamaydi");
      return;
    }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    } catch {
      setErr("Mikrofonga ruxsat berilmadi. Brauzer sozlamalaridan ruxsat bering.");
      return;
    }
    try {
      const ok = (m) => typeof MediaRecorder.isTypeSupported === "function" && MediaRecorder.isTypeSupported(m);
      const mime = ok("audio/webm") ? "audio/webm" : ok("audio/mp4") ? "audio/mp4" : "";
      const recorder = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      r.recorder = recorder; r.stream = stream; r.chunks = [];
      recorder.ondataavailable = (ev) => { if (ev.data && ev.data.size) r.chunks.push(ev.data); };
      recorder.onstop = async () => {
        if (r.timer) { clearInterval(r.timer); r.timer = null; }
        stream.getTracks().forEach((t) => t.stop());
        r.stream = null;
        if (!alive.current) return;
        setRecording(false);
        const type = recorder.mimeType || mime || "audio/webm";
        const blob = new Blob(r.chunks, { type });
        r.chunks = [];
        if (!blob.size) { setErr("Ovoz yozilmadi, qayta urinib ko'ring"); return; }
        const ext = type.includes("mp4") ? "mp4" : type.includes("ogg") ? "ogg" : "webm";
        setTranscribing(true);
        try {
          const form = new FormData();
          form.append("file", blob, `voice.${ext}`);
          const res = await api("/api/transcribe", { method: "POST", form });
          const got = ((res && res.text) || "").trim();
          if (!alive.current) return;
          if (got) setText((p) => (p.trim() ? `${p.trimEnd()} ${got}` : got));
          else setErr("Ovozdan matn chiqmadi, qayta urinib ko'ring");
        } catch (e) {
          if (alive.current) setErr(e.message);
        } finally {
          if (alive.current) { setTranscribing(false); if (taRef.current) taRef.current.focus(); }
        }
      };
      recorder.start();
      setRecSec(0); setRecording(true);
      r.timer = setInterval(() => setRecSec((s) => s + 1), 1000);
    } catch {
      stream.getTracks().forEach((t) => t.stop());
      setErr("Ovoz yozishni boshlab bo'lmadi");
    }
  }

  const messages = data ? data.messages : [];
  const members = data ? data.members : [];
  const canManage = !!(data && data.can_manage);
  const isMember = !!(data && data.member);
  const headCount = members.filter((m) => m.role !== "boss").length;
  const notIn = !loading && data && !isMember && !canManage;
  const emptyGroup = !loading && data && canManage && headCount === 0;
  const showComposer = !loading && data && !notIn && !emptyGroup;

  // textarea avto-balandlik (composer yuklangandan keyin paydo bo'ladi — shuning uchun showComposer ham kuzatiladi)
  useEffect(() => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 160)}px`;
  }, [text, showComposer]);

  function renderMessage(m, i) {
    const prev = i > 0 ? messages[i - 1] : null;
    if (m.role === "ai") {
      return (
        <div key={m.id} className="grp-ai">
          <div className="chat-mark">AI</div>
          <div className="grp-ai-body">
            <Md text={m.content} />
            {m.tasks && m.tasks.length > 0 && (
              <div className="col">
                {m.tasks.map((t) => <TaskCard key={t.id} task={t} />)}
              </div>
            )}
            <div className="chat-time">{m.at}</div>
          </div>
        </div>
      );
    }
    const cont = !!prev && prev.role !== "ai" && prev.user_id === m.user_id;
    const body = cleanText(m.content);
    const hasTasks = m.tasks && m.tasks.length > 0;
    if (m.mine) {
      return (
        <div key={m.id} className={`chat-msg user ${cont ? "grp-cont" : ""}`}>
          {body && <div className="chat-bubble">{body}</div>}
          <Attachments files={m.files} />
          {hasTasks && <div className="col" style={{ alignSelf: "stretch" }}>{m.tasks.map((t) => <TaskCard key={t.id} task={t} />)}</div>}
          <div className="chat-time">{m.at}</div>
        </div>
      );
    }
    return (
      <div key={m.id} className={`grp-row ${cont ? "cont" : ""}`}>
        <div className="grp-av">{!cont && <Avatar name={m.name} />}</div>
        <div className="grp-body">
          {!cont && (
            <div className="grp-name"><b>{m.name}</b><span>{m.role === "boss" ? "Rahbar" : m.department}</span></div>
          )}
          {body && <div className="grp-bubble">{body}</div>}
          <Attachments files={m.files} />
          {hasTasks && <div className="col" style={{ alignSelf: "stretch" }}>{m.tasks.map((t) => <TaskCard key={t.id} task={t} />)}</div>}
          <div className="chat-time">{m.at}</div>
        </div>
      </div>
    );
  }

  return (
    <div className="chat">
      <div className="chat-head">
        <div className="grow">
          <div className="h1 chat-title">
            {onBack && <button className="btn ghost sm grp-back" onClick={onBack} aria-label="Guruhlar ro'yxatiga qaytish">←</button>}
            {(data && data.group && data.group.name) || "Guruh"}
          </div>
          <div className="sub chat-sub grp-sub" title={members.map((m) => m.name).join(", ")}>
            {loading || !data ? "Yuklanmoqda…" : notIn ? "Rahbar va bo'lim boshliqlarining umumiy chati" : membersLine(members)}
          </div>
        </div>
        {canManage && (
          <div className="row gap-s chat-head-actions">
            <button className="btn sm" onClick={() => setMembersOpen(true)}>A'zolar{headCount ? ` · ${headCount}` : ""}</button>
          </div>
        )}
      </div>

      <div className="chat-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="chat-inner">
          {loading && <div className="empty"><Spinner /></div>}
          {!loading && !data && <div className="err">{err || "Guruhni yuklab bo'lmadi"}</div>}
          {notIn && <Empty>Siz guruhga qo'shilmagansiz. Rahbar qo'shgach shu yerda ko'rinadi.</Empty>}
          {emptyGroup && (
            <div className="grp-hint">
              <div>Guruh bo'sh — "A'zolar" orqali bo'lim boshliqlarini qo'shing.</div>
              <button className="btn primary" onClick={() => setMembersOpen(true)}>A'zolarni tanlash</button>
            </div>
          )}
          {showComposer && messages.length === 0 && !pending && (
            <div className="grp-hint">
              <div>Hali xabar yo'q. Birinchi bo'lib yozing.</div>
            </div>
          )}
          {!notIn && messages.map(renderMessage)}
          {pending && (
            <div className="chat-msg user">
              {pending.content && <div className="chat-bubble">{pending.content}</div>}
              <Attachments files={pending.files} />
              <div className="grp-sending">Yuborilmoqda…</div>
            </div>
          )}
          {!notIn && data && data.ai_busy && (
            <div className="chat-msg ai">
              <div className="chat-mark">AI</div>
              <div className="chat-typing" role="status" aria-live="polite">
                <div className="chat-typing-bubble"><span className="chat-dots"><i /><i /><i /></span><span>AI ko'rib chiqmoqda</span></div>
              </div>
            </div>
          )}
        </div>
      </div>

      {showComposer && (
        <div className="chat-composer">
          <div className="chat-composer-inner">
            {err && <div className="err chat-err">{err}</div>}
            <div className="chat-box">
              {(files.length > 0 || uploading) && (
                <div className="row wrap gap-s chat-chips">
                  {files.map((f) => (
                    <span key={f.id} className="chat-chip" title={f.name}>
                      <span className="chat-chip-name">{isImage(f) ? "🖼" : "📎"} {f.name}</span>
                      <button type="button" className="chat-chip-x" onClick={() => setFiles((x) => x.filter((y) => y.id !== f.id))} aria-label="Olib tashlash">×</button>
                    </span>
                  ))}
                  {uploading && <span className="chat-chip"><Spinner /> Yuklanmoqda…</span>}
                </div>
              )}
              <textarea
                ref={taRef}
                className="chat-input"
                rows={1}
                value={text}
                placeholder={isBoss
                  ? "Guruhga yozing… ism bilan murojaat qilsangiz vazifa bo'lib ketadi"
                  : "Guruhga yozing… vazifangizga javob yozsangiz AI uni topshiriq sifatida qabul qiladi"}
                onChange={(e) => setText(e.target.value)}
                onKeyDown={onKey}
                onPaste={onPaste}
              />
              <div className="row between">
                <div className="row gap-s">
                  <input ref={fileRef} type="file" multiple hidden onChange={(e) => attach(e.target.files)} />
                  <button type="button" className="btn ghost icon" title="Fayl yoki rasm biriktirish" disabled={uploading || sending} onClick={() => fileRef.current && fileRef.current.click()} aria-label="Fayl yoki rasm biriktirish"><Icon name="clip" /></button>
                  <button type="button" className={`btn ghost icon ${recording ? "chat-rec-on" : ""}`} title={recording ? "To'xtatish" : "Ovoz bilan yozish"} disabled={transcribing || sending} onClick={toggleRec}>
                    <Icon name={recording ? "stop" : "mic"} />
                  </button>
                  {recording && <span className="chat-rec"><i /> Yozilmoqda {mmss(recSec)}</span>}
                  {transcribing && <span className="row gap-s small muted"><Spinner /> Matnga o'girilmoqda…</span>}
                </div>
                <div className="row gap-s">
                  <span className="small muted chat-hint">Enter — yuborish · Shift+Enter — yangi qator</span>
                  <button type="button" className="btn primary" disabled={!canSend} onClick={send}>{sending ? "Yuborilmoqda…" : "Yuborish"}</button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {membersOpen && data && (
        <MembersModal base={base}
          candidates={data.candidates}
          members={members}
          onClose={() => setMembersOpen(false)}
          onSaved={async () => { setMembersOpen(false); try { await load(true); } catch (e) { setErr(e.message); } }}
        />
      )}
    </div>
  );
}
