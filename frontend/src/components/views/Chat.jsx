"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { get, post, api, uploadFiles, fileUrl } from "@/lib/api";
import { serverStt, dictationSupported, startDictation } from "@/lib/dictation";
import { AnswerChart, Icon, CopyBtn, ReportChart, Md, TaskCard, Files, Modal, Spinner, Empty, Pill } from "@/components/ui";

const SUGGEST = {
  boss: [
    "Marketing bo'limi boshlig'iga: bugungi sotuvlar sonini obyektlar kesimida bering",
    "Shu oy qaysi bo'lim nechta vazifani bajarmadi?",
    "Shu oy nechta sotuv bo'ldi?",
    "Sotuvni oshirish uchun nima qilish kerak?",
  ],
  head: [
    "Sotuvni yaxshilash uchun nima qilay?",
    "Menga berilgan vazifalardan qaysilari ochiq?",
    "Bo'limim ma'lumotlarini tahlil qilib ber",
    "Vazifam bo'yicha javob: …",
  ],
};
const SCOPE = { user: "Shaxsiy", department: "Bo'lim", company: "Kompaniya" };

export const isImage = (f) => (f.mime || "").startsWith("image/");
// Saqlangan matn oxiridagi "[fayl: nom]" belgilarini ko'rsatmaymiz — fayllar alohida chiqadi
export const cleanText = (s) => String(s || "").replace(/\n?(\[fayl: [^\]]*\]\s*)+$/, "").trim();
export const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;

export function Attachments({ files }) {
  if (!files || !files.length) return null;
  const imgs = files.filter(isImage);
  const rest = files.filter((f) => !isImage(f));
  return (
    <div className="chat-att">
      {imgs.length > 0 && (
        <div className="chat-imgs">
          {imgs.map((f) => (
            <a key={f.id} href={fileUrl(f.id)} target="_blank" rel="noreferrer" title={f.name}>
              <img className="chat-img" src={fileUrl(f.id)} alt={f.name} />
            </a>
          ))}
        </div>
      )}
      <Files files={rest} />
    </div>
  );
}

function MemoryModal({ onClose }) {
  const [facts, setFacts] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(0);

  const load = useCallback(async () => {
    try { const r = await get("/api/facts"); setFacts(r.facts || []); setErr(""); } catch (e) { setErr(e.message); setFacts((f) => f || []); }
  }, []);
  useEffect(() => { load(); }, [load]);

  async function remove(id) {
    setBusy(id);
    try { await api(`/api/facts/${id}`, { method: "DELETE" }); await load(); } catch (e) { setErr(e.message); } finally { setBusy(0); }
  }

  return (
    <Modal title="Xotira" onClose={onClose}>
      <div className="sub mb">AI suhbatlar davomida eslab qolgan faktlar. Keraksizini o'chirishingiz mumkin.</div>
      {err && <div className="err mb">{err}</div>}
      {facts === null ? (
        <div className="empty"><Spinner /></div>
      ) : facts.length === 0 ? (
        <Empty>AI hali hech narsa eslab qolmagan</Empty>
      ) : (
        <div className="col">
          {facts.map((f) => (
            <div key={f.id} className="chat-fact">
              <div className="grow">
                <div style={{ whiteSpace: "pre-wrap" }}>{f.text}</div>
                <div className="mt" style={{ marginTop: 6 }}>
                  <Pill color="muted">{SCOPE[f.scope] || f.scope}{f.scope === "department" && f.department ? `: ${f.department}` : ""}</Pill>
                </div>
              </div>
              <button className="btn danger sm" disabled={busy === f.id} onClick={() => remove(f.id)}>
                {busy === f.id ? "…" : "O'chirish"}
              </button>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}

export default function Chat({ user, initialText }) {
  const isBoss = user.role === "boss";
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [text, setText] = useState(initialText || "");
  const [files, setFiles] = useState([]);
  const [uploading, setUploading] = useState(false);
  const [sending, setSending] = useState(false);
  const [pending, setPending] = useState(null); // optimistik foydalanuvchi xabari
  const [err, setErr] = useState("");
  const [waited, setWaited] = useState(0);
  const [remoteBusy, setRemoteBusy] = useState(false);   // javob serverda fonda tayyorlanmoqda (sahifa qayta ochilgan bo'lsa ham)
  const [recording, setRecording] = useState(false);
  const [recSec, setRecSec] = useState(0);
  const [transcribing, setTranscribing] = useState(false);
  const [memOpen, setMemOpen] = useState(false);
  const [cancelAsk, setCancelAsk] = useState(0);
  const [cancelBusy, setCancelBusy] = useState(0);
  const [reportBusy, setReportBusy] = useState(false);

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
    const r = await get("/api/chat");
    if (!alive.current) return;
    const ms = r.messages || [];
    const s = `${ms.length}:${ms.length ? ms[ms.length - 1].id : 0}`;
    if (force || s !== sig.current) {
      sig.current = s;
      setMessages(ms);
    }
    setRemoteBusy(!!r.busy);
    return r;
  }, []);

  // birinchi yuklash + har 6 soniyada yangilash (yuborish paytida emas)
  useEffect(() => {
    alive.current = true;
    (async () => {
      try { await load(true); } catch (e) { if (alive.current) setErr(e.message); }
      if (alive.current) setLoading(false);
    })();
    const t = setInterval(() => { if (!sendingRef.current) load().catch(() => {}); }, 3000);
    return () => { alive.current = false; clearInterval(t); };
  }, [load]);

  // yangi xabar kelganda, foydalanuvchi pastda bo'lsa — pastga
  useEffect(() => {
    if (!atBottom.current) return;
    toBottom();
    const id = requestAnimationFrame(toBottom);
    return () => cancelAnimationFrame(id);
  }, [messages, pending, sending, remoteBusy, loading, toBottom]);

  // textarea avto-balandlik
  useEffect(() => {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = `${Math.min(ta.scrollHeight, 180)}px`;
  }, [text]);

  // kutish hisoblagichi
  const thinking = sending || remoteBusy;
  useEffect(() => {
    if (!thinking) { setWaited(0); return; }
    const t = setInterval(() => setWaited((w) => w + 1), 1000);
    return () => clearInterval(t);
  }, [thinking]);

  // «oldingi javob tayyorlanmoqda» ogohlantirishi javob kelgach o'zi yo'qoladi
  useEffect(() => {
    if (!thinking) setErr((e) => (e && e.includes("tayyorlanmoqda") ? "" : e));
  }, [thinking, messages]);

  const longWait = thinking && waited >= 15;
  useEffect(() => { if (longWait && atBottom.current) toBottom(); }, [longWait, toBottom]);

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

  const canSend = (text.trim().length > 0 || files.length > 0) && !thinking && !uploading && !transcribing;

  async function send() {
    if (!canSend) return;
    const t = text.trim();
    const sent = files;
    setPending({ content: t, files: sent });
    setText(""); setFiles([]); setErr("");
    setSending(true); sendingRef.current = true; atBottom.current = true;
    try {
      const res = await post("/api/chat", { text: t, file_ids: sent.map((f) => f.id) });
      if (res && res.pending) {
        // chuqur tahlil bir necha daqiqa olishi mumkin: javob fonda yoziladi, biz har 2.5 soniyada so'raymiz
        for (let i = 0; i < 600; i++) {
          await new Promise((ok) => setTimeout(ok, i === 0 ? 700 : 2500));
          if (!alive.current) return;
          let g = null;
          try { g = await load(true); } catch { continue; }
          setPending(null);
          if (!g || !g.busy) break;
        }
      } else {
        await load(true);
      }
      if (alive.current) setPending(null);
    } catch (e) {
      if (!alive.current) return;
      setErr(e.message);
      // xabar serverga yetib borgan bo'lishi mumkin (masalan, javob kutish uzilib qolsa)
      let stored = false;
      try {
        const r = await get("/api/chat");
        const ms = r.messages || [];
        const lastUser = [...ms].reverse().find((m) => m.role === "user");
        stored = !!lastUser && !!t && cleanText(lastUser.content) === t && ms.length > Number(sig.current.split(":")[0] || 0);
        sig.current = `${ms.length}:${ms.length ? ms[ms.length - 1].id : 0}`;
        setMessages(ms);
      } catch {}
      if (stored) setPending(null);
      else { setPending(null); setText(t); setFiles(sent); }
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

  async function cancelTask(id) {
    if (cancelAsk !== id) { setCancelAsk(id); return; }
    setCancelBusy(id); setErr("");
    try {
      await post(`/api/tasks/${id}/decision`, { action: "cancel" });
      await load(true);
    } catch (e) {
      setErr(e.message);
    } finally {
      if (alive.current) { setCancelBusy(0); setCancelAsk(0); }
    }
  }

  async function dailyReport() {
    if (reportBusy) return;
    setReportBusy(true); setErr("");
    try {
      await post("/api/report/daily", {});
      atBottom.current = true;
      await load(true);
      if (alive.current) requestAnimationFrame(toBottom);
    } catch (e) {
      if (alive.current) setErr(e.message);
    } finally {
      if (alive.current) setReportBusy(false);
    }
  }

  async function newChat() {
    setErr("");
    try {
      await post("/api/chat/clear");
      sig.current = "0:0";
      setMessages([]); setPending(null);
    } catch (e) {
      setErr(e.message);
    }
  }

  function renderMessage(m, i) {
    if (m.kind === "error" || (m.role === "assistant" && !m.kind && /^⚠️/.test(m.content || ""))) {
      const prev = [...messages.slice(0, i)].reverse().find((x) => x.role === "user");
      const again = prev ? cleanText(prev.content) : "";
      return (
        <div key={m.id} className="chat-notify red chat-error">
          <div className="grow">
            <Md text={m.content.replace(/^⚠️\s*/, "")} />
            {again && (
              <button type="button" className="btn sm mt" onClick={() => { setText(again); if (taRef.current) taRef.current.focus(); }}>
                <Icon name="retry" size={14} /> Savolni qayta yozish
              </button>
            )}
          </div>
          <span className="chat-time nowrap">{m.at}</span>
        </div>
      );
    }
    if (m.kind === "notify") {
      return (
        <div key={m.id} className={`chat-notify ${m.color || "wait"}`}>
          <div className="grow"><Md text={m.content} /></div>
          <span className="chat-time nowrap">{m.at}</span>
        </div>
      );
    }
    if (m.kind === "report") {
      return (
        <div key={m.id} className="chat-msg ai">
          <div className="chat-mark">AI</div>
          <div className="grow chat-ai-body">
            <div className="card chat-report">
              <div className="row between mb">
                <Pill color="plain">Kunlik hisobot</Pill>
                <span className="chat-time nowrap" style={{ marginTop: 0 }}>{m.at}</span>
              </div>
              <Md text={m.content} />
              <ReportChart chart={m.chart} />
            </div>
          </div>
        </div>
      );
    }
    if (m.role === "user") {
      const body = cleanText(m.content);
      return (
        <div key={m.id} className="chat-msg user">
          {body && <div className="chat-bubble">{body}</div>}
          <Attachments files={m.files} />
          <div className="chat-meta">{body && <CopyBtn text={body} />}<span className="chat-time">{m.at}</span></div>
        </div>
      );
    }
    return (
      <div key={m.id} className="chat-msg ai">
        <div className="chat-mark">AI</div>
        <div className="grow chat-ai-body">
          <Md text={m.content} />
          {(m.charts || []).map((ch, ci) => <AnswerChart key={ci} chart={ch} />)}
          {m.tasks && m.tasks.length > 0 && (
            <div className="col chat-tasks">
              {m.tasks.map((t) => (
                <TaskCard key={t.id} task={t}>
                  {isBoss && t.status === "open" ? (
                    <div className="row">
                      <button className="btn danger sm" disabled={cancelBusy === t.id} onClick={() => cancelTask(t.id)}>
                        {cancelBusy === t.id ? "Bekor qilinmoqda…" : cancelAsk === t.id ? "Ha, bekor qilinsin" : "Bekor qilish"}
                      </button>
                      {cancelAsk === t.id && cancelBusy !== t.id && (
                        <button className="btn ghost sm" onClick={() => setCancelAsk(0)}>Yo'q</button>
                      )}
                    </div>
                  ) : null}
                </TaskCard>
              ))}
            </div>
          )}
          <div className="chat-meta"><span className="chat-time">{m.at}</span>{m.content && <CopyBtn text={m.content} />}</div>
        </div>
      </div>
    );
  }

  const empty = !loading && messages.length === 0 && !pending;

  return (
    <div className="chat">
      <div className="chat-head">
        <div className="grow">
          <div className="h1 chat-title">{isBoss ? "AI chat" : "AI yordamchi"}</div>
          <div className="sub chat-sub">
            {isBoss
              ? "Bo'lim boshlig'iga ism bilan murojaat qilsangiz — vazifa bo'lib ketadi. Ismsiz savol — AI o'zi javob beradi."
              : "Bo'limingiz ma'lumotlari va internet asosida javob beradi. Vazifaga javobingizni shu yerga yozsangiz (fayl bilan), AI uni rahbarga topshiradi."}
          </div>
        </div>
        <div className="row gap-s chat-head-actions">
          {isBoss && (
            <button className="btn sm" onClick={dailyReport} disabled={reportBusy || sending} title="Bugungi vazifalar bo'yicha hisobot tayyorlaydi">
              {reportBusy ? <><Spinner /> Hisobot tayyorlanmoqda…</> : "Kunlik hisobot"}
            </button>
          )}
          <button className="btn sm" onClick={() => setMemOpen(true)}>Xotira</button>
          <button className="btn sm" onClick={newChat} disabled={sending} title="Suhbat tozalanadi, xotira saqlanadi">Yangi suhbat</button>
        </div>
      </div>

      <div className="chat-scroll" ref={scrollRef} onScroll={onScroll}>
        <div className="chat-inner">
          {loading && <div className="empty"><Spinner /></div>}
          {empty && (
            <div className="chat-empty">
              <div className="chat-mark lg">AI</div>
              <div className="h2" style={{ marginTop: 14 }}>{isBoss ? "Nimadan boshlaymiz?" : "Qanday yordam kerak?"}</div>
              <div className="sub">Savol yozing yoki namunalardan birini tanlang</div>
              <div className="chat-suggest">
                {(SUGGEST[user.role] || SUGGEST.head).map((s) => (
                  <button key={s} className="chat-sugg" onClick={() => { setText(s); if (taRef.current) taRef.current.focus(); }}>{s}</button>
                ))}
              </div>
            </div>
          )}
          {messages.map(renderMessage)}
          {pending && (
            <div className="chat-msg user">
              {pending.content && <div className="chat-bubble">{pending.content}</div>}
              <Attachments files={pending.files} />
            </div>
          )}
          {thinking && (
            <div className="chat-msg ai">
              <div className="chat-mark">AI</div>
              <div className="chat-typing" role="status" aria-live="polite">
                <div className="chat-typing-bubble">
                  <span className="chat-dots"><i /><i /><i /></span>
                  <span>{waited < 15 ? "AI yozmoqda" : "AI ma'lumotlarni o'rganmoqda"}</span>
                </div>
                {waited >= 15 && <div className="chat-typing-note">Chuqur savolda bir necha daqiqa olishi mumkin · {mmss(waited)}</div>}
              </div>
            </div>
          )}
        </div>
      </div>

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
              placeholder={isBoss ? "Xabar yozing… masalan: «Jasur, bugun nechta uy sotildi?»" : "Savol yoki vazifangizga javobni yozing…"}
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
                {recording && <span className="chat-rec"><i /> Yozilmoqda {mmss(recSec)} — to'xtatish uchun tugmani yana bosing</span>}
                {transcribing && <span className="row gap-s small muted"><Spinner /> Matnga o'girilmoqda…</span>}
              </div>
              <div className="row gap-s">
                <span className="small muted chat-hint">Enter — yuborish · Shift+Enter — yangi qator</span>
                <button type="button" className="btn primary" disabled={!canSend} onClick={send}>{thinking ? "Kutilmoqda…" : "Yuborish"}</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      {memOpen && <MemoryModal onClose={() => setMemOpen(false)} />}
    </div>
  );
}
