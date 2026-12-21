"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { get, fileUrl } from "@/lib/api";

/* ---------- ma'lumot olish (ixtiyoriy davriy yangilash bilan) ---------- */
export function useApi(path, { interval = 0 } = {}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);
  const reload = useCallback(async () => {
    if (!path) return;
    try {
      const d = await get(path);
      if (alive.current) { setData(d); setError(""); }
    } catch (e) {
      if (alive.current) setError(e.message);
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    alive.current = true;
    setLoading(true);
    reload();
    let t;
    if (interval) t = setInterval(reload, interval);
    return () => { alive.current = false; if (t) clearInterval(t); };
  }, [reload, interval]);
  return { data, error, loading, reload, setData };
}

/* ---------- kichik elementlar ---------- */
export function Spinner() { return <span className="spinner" />; }
export function Empty({ children }) { return <div className="empty">{children}</div>; }
export function Pill({ color = "", children }) { return <span className={`pill ${color === "wait" || color === "muted" ? "" : color}`}>{children}</span>; }
export function initials(name = "") { return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase() || "?"; }
export function Avatar({ name, lg }) { return <div className={`avatar ${lg ? "lg" : ""}`}>{initials(name)}</div>; }

export function Modal({ title, onClose, children }) {
  useEffect(() => {
    const h = (e) => e.key === "Escape" && onClose && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose && onClose()}>
      <div className="modal">
        <div className="row between mb">
          <div className="h2">{title}</div>
          <button className="btn ghost sm" onClick={onClose}>Yopish</button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Files({ files }) {
  if (!files || !files.length) return null;
  return (
    <div className="row wrap gap-s">
      {files.map((f) => (
        <a key={f.id} className="file-chip" href={fileUrl(f.id)} target="_blank" rel="noreferrer">📎 {f.name}</a>
      ))}
    </div>
  );
}

/* qolgan vaqt: seconds_left -> "2 soat 10 daq qoldi" / "3 soat kechikdi" */
export function fmtLeft(sec) {
  const late = sec < 0;
  let s = Math.abs(sec);
  const d = Math.floor(s / 86400); s -= d * 86400;
  const h = Math.floor(s / 3600); s -= h * 3600;
  const m = Math.floor(s / 60);
  const txt = d ? `${d} kun ${h} soat` : h ? `${h} soat ${m} daq` : `${Math.max(m, 1)} daq`;
  return late ? `${txt} kechikdi` : `${txt} qoldi`;
}

/* ---------- statistika chizig'i ---------- */
export function StatBar({ s }) {
  const total = Math.max(s.given || 0, 1);
  const seg = (n, cls) => (n ? <i className={cls} style={{ width: `${(100 * n) / total}%` }} title={`${n}`} /> : null);
  return (
    <div className="bar">
      {seg((s.done || 0) + (s.late || 0), "green")}{seg((s.open || 0) + (s.incomplete || 0), "yellow")}{seg(s.overdue, "red")}
    </div>
  );
}

export function StatLegend({ s }) {
  return (
    <div className="row wrap small muted" style={{ gap: 12 }}>
      <span><span className="dot green" /> Bajarildi {(s.done || 0) + (s.late || 0)}{s.late ? ` (${s.late} tasi kechikib)` : ""}</span>
      <span><span className="dot yellow" /> Jarayonda {(s.open || 0) + (s.incomplete || 0)}</span>
      <span><span className="dot red" /> Bajarilmadi {s.overdue || 0}</span>
    </div>
  );
}

/* ---------- hisobot grafigi: har bo'lim boshlig'i bo'yicha uch guruh ---------- */
export function ReportChart({ chart }) {
  const rows = (chart && chart.rows) || [];
  if (!rows.length) return null;
  const max = Math.max(...rows.map((r) => r.done + r.progress + r.failed), 1);
  const seg = (n, cls, label) => (n ? <i className={cls} style={{ flexGrow: n }} title={`${label}: ${n}`} /> : null);
  return (
    <figure className="rep-chart">
      <figcaption>{chart.title}</figcaption>
      <div className="rep-legend">
        <span><span className="dot green" /> Bajarildi</span>
        <span><span className="dot yellow" /> Jarayonda</span>
        <span><span className="dot red" /> Bajarilmadi</span>
      </div>
      {rows.map((r) => {
        const total = r.done + r.progress + r.failed;
        return (
          <div key={r.name} className="rep-row">
            <div className="rep-name"><b>{r.name}</b><span>{r.department}</span></div>
            <div className="rep-track">
              <div className="rep-bar" style={{ width: `${Math.max((100 * total) / max, total ? 6 : 0)}%` }}>
                {seg(r.done, "green", "Bajarildi")}{seg(r.progress, "yellow", "Jarayonda")}{seg(r.failed, "red", "Bajarilmadi")}
              </div>
            </div>
            <div className="rep-nums num">
              <span title="Bajarildi">{r.done}</span> · <span title="Jarayonda">{r.progress}</span> · <span title="Bajarilmadi">{r.failed}</span>
              <b>{r.closed ? `${r.pct}%` : "—"}</b>
            </div>
          </div>
        );
      })}
      <div className="rep-foot">Sonlar: bajarildi · jarayonda · bajarilmadi. Foiz — yopilgan vazifalardan (jarayondagilar hisobga kirmaydi).</div>
    </figure>
  );
}

/* ---------- 14 kunlik dinamika: kuniga berilgan va bajarilgan vazifalar ---------- */
export function TrendChart({ days }) {
  const rows = days || [];
  const max = Math.max(...rows.map((d) => Math.max(d.given, d.finished + d.failed)), 1);
  const totalGiven = rows.reduce((a, d) => a + d.given, 0);
  const totalDone = rows.reduce((a, d) => a + d.finished, 0);
  const totalFailed = rows.reduce((a, d) => a + d.failed, 0);
  if (!totalGiven && !totalDone && !totalFailed) return <div className="trend-empty">Oxirgi 14 kunda vazifalar bo'yicha harakat yo'q</div>;
  const h = (n) => `${n ? Math.max((100 * n) / max, 5) : 0}%`;
  return (
    <figure className="trend">
      <div className="rep-legend">
        <span><span className="dot trend-given" /> Berildi {totalGiven}</span>
        <span><span className="dot green" /> Bajarildi {totalDone}</span>
        <span><span className="dot red" /> Bajarilmadi {totalFailed}</span>
      </div>
      <div className="trend-plot" role="img" aria-label={`Oxirgi 14 kun: ${totalGiven} ta berildi, ${totalDone} ta bajarildi, ${totalFailed} ta bajarilmadi`}>
        {rows.map((d, i) => (
          <div key={d.day} className={`trend-day ${d.weekday === 6 ? "off" : ""}`}
            title={`${d.day}: ${d.given} berildi · ${d.finished} bajarildi · ${d.failed} bajarilmadi`}>
            <div className="trend-bars">
              <i className="given" style={{ height: h(d.given) }} />
              <span className="trend-stack" style={{ height: h(d.finished + d.failed) }}>
                {d.failed ? <i className="red" style={{ flexGrow: d.failed }} /> : null}
                {d.finished ? <i className="green" style={{ flexGrow: d.finished }} /> : null}
              </span>
            </div>
            <span className="trend-x">{i % 2 === 1 || i === rows.length - 1 ? d.day : ""}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}

/* ---------- vazifa kartochkasi (faqat ko'rsatish; tugmalar children orqali) ---------- */
export function TaskCard({ task, showAssignee = true, tint = false, children }) {
  const t = task;
  const tintCls = tint && ["red", "yellow", "green"].includes(t.color) ? t.color : "";
  return (
    <div className={`card ${tintCls}`}>
      <div className="row between top">
        <div className="grow">
          <div className="h2">{t.title}</div>
          {t.description && t.description !== t.title && <div className="sub" style={{ whiteSpace: "pre-wrap" }}>{t.description}</div>}
        </div>
        <Pill color={t.color}>{t.label}</Pill>
      </div>
      <div className="row wrap small muted mt" style={{ gap: 14 }}>
        {showAssignee && <span><b style={{ color: "var(--text)" }}>{t.assignee}</b> · {t.department}</span>}
        <span>Berildi: {t.created}</span>
        <span>Muddat: {t.deadline}</span>
        {t.status === "open" && <span>{fmtLeft(t.seconds_left)}</span>}
        {t.status === "overdue" && <span className="t-red">{fmtLeft(t.seconds_left)}</span>}
        {t.answered && <span>Javob: {t.answered}</span>}
      </div>
      {t.files && t.files.length > 0 && <div className="mt"><Files files={t.files} /></div>}
      {t.answer_text && (
        <div className="mt" style={{ borderTop: "1px solid var(--line)", paddingTop: 12 }}>
          <div className="label">Javob</div>
          <div style={{ whiteSpace: "pre-wrap" }}>{t.answer_text}</div>
          {t.answers && t.answers.length > 0 && <div className="mt"><Files files={t.answers[t.answers.length - 1].files} /></div>}
        </div>
      )}
      {t.ai_comment && (
        <div className={`small mt ${t.ai_complete === 0 ? "t-yellow" : "muted"}`}>AI bahosi: {t.ai_comment}</div>
      )}
      {t.notes && t.notes.length > 0 && (
        <div className="mt task-notes">
          <div className="label">Aniqlashtirish</div>
          {t.notes.map((n) => (
            <div key={n.id} className={`task-note ${n.role}`}>
              <b>{n.role === "boss" ? "Rahbar" : n.name}</b> <span className="muted small">{n.at}</span>
              <div style={{ whiteSpace: "pre-wrap" }}>{n.text}</div>
            </div>
          ))}
          {t.asking && <div className="small t-yellow">Rahbar javobi kutilmoqda — shu vaqtda muddat nazorati to'xtab turadi.</div>}
        </div>
      )}
      {t.boss_comment && <div className="small mt">Rahbar izohi: {t.boss_comment}</div>}
      {children && <div className="mt">{children}</div>}
    </div>
  );
}

/* ---------- xavfsiz markdown (AI javoblari uchun) ---------- */
function esc(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"); }
function inline(s) {
  return s
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noreferrer noopener">$1</a>');
}
export function mdToHtml(src) {
  const lines = esc(String(src || "")).split("\n");
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (l.startsWith("```")) {
      const buf = []; i++;
      while (i < lines.length && !lines[i].startsWith("```")) buf.push(lines[i++]);
      i++; out.push(`<pre><code>${buf.join("\n")}</code></pre>`); continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim()));
      const head = cells(l); i += 2; const rows = [];
      while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(cells(lines[i++]));
      out.push(`<table><thead><tr>${head.map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    const h = l.match(/^(#{1,4})\s+(.*)$/);
    if (h) { out.push(`<h3>${inline(h[2])}</h3>`); i++; continue; }
    if (/^\s*[-*•]\s+/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) buf.push(`<li>${inline(lines[i++].replace(/^\s*[-*•]\s+/, ""))}</li>`);
      out.push(`<ul>${buf.join("")}</ul>`); continue;
    }
    if (/^\s*\d+[.)]\s+/.test(l)) {
      const buf = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) buf.push(`<li>${inline(lines[i++].replace(/^\s*\d+[.)]\s+/, ""))}</li>`);
      out.push(`<ol>${buf.join("")}</ol>`); continue;
    }
    if (/^&gt;\s?/.test(l)) {
      const buf = [];
      while (i < lines.length && /^&gt;\s?/.test(lines[i])) buf.push(inline(lines[i++].replace(/^&gt;\s?/, "")));
      out.push(`<blockquote>${buf.join("<br/>")}</blockquote>`); continue;
    }
    if (!l.trim()) { i++; continue; }
    const buf = [];
    while (i < lines.length && lines[i].trim() && !/^(```|#{1,4}\s|\s*[-*•]\s+|\s*\d+[.)]\s+|&gt;)/.test(lines[i]) && !/^\s*\|.*\|\s*$/.test(lines[i])) buf.push(inline(lines[i++]));
    out.push(`<p>${buf.join("<br/>")}</p>`);
  }
  return out.join("");
}
export function Md({ text }) {
  return <div className="md" dangerouslySetInnerHTML={{ __html: mdToHtml(text) }} />;
}
