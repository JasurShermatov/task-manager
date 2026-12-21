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

/* ---------- ikonkalar (chiziqli, matn rangida) ---------- */
const ICONS = {
  clip: <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 01-7.8-7.8l8.9-8.9a3.7 3.7 0 015.2 5.2l-8.9 8.9a1.8 1.8 0 01-2.6-2.6l8.2-8.2" />,
  mic: <><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5.5 11a6.5 6.5 0 0013 0M12 17.5V21M8.5 21h7" /></>,
  stop: <rect x="6.5" y="6.5" width="11" height="11" rx="2.5" fill="currentColor" stroke="none" />,
  copy: <><rect x="9" y="9" width="11" height="11" rx="2.5" /><path d="M5.5 15H5a2 2 0 01-2-2V5a2 2 0 012-2h8a2 2 0 012 2v.5" /></>,
  check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
  key: <><circle cx="8" cy="15" r="4.2" /><path d="M11.2 12L20 3.5M16.5 7l2.8 2.8M14 9.5l2 2" /></>,
  retry: <><path d="M4 12a8 8 0 0113.7-5.7L20 8.5" /><path d="M20 4v4.5h-4.5M20 12a8 8 0 01-13.7 5.7L4 15.5" /><path d="M4 20v-4.5h4.5" /></>,
};
export function Icon({ name, size = 18 }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{ICONS[name]}</svg>
  );
}

/* ---------- matndan nusxa olish ---------- */
export function CopyBtn({ text, label = "Nusxa olish" }) {
  const [done, setDone] = useState(false);
  async function copy() {
    const t = String(text || "");
    try {
      await navigator.clipboard.writeText(t);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = t; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); } catch {}
      document.body.removeChild(ta);
    }
    setDone(true); setTimeout(() => setDone(false), 1600);
  }
  return (
    <button type="button" className={`copy-btn ${done ? "done" : ""}`} onClick={copy} title={label} aria-label={label}>
      <Icon name={done ? "check" : "copy"} size={14} /><span>{done ? "Nusxalandi" : "Nusxa"}</span>
    </button>
  );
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

/* ---------- AI javobidagi grafik (ustunli yoki chiziqli, 1–4 qator) ---------- */
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"];   // toifa ranglari — tartibi o'zgarmaydi
const fmtNum = (v) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("ru-RU") : String(Math.round(v * 100) / 100));
const fmtAxis = (v) => {
  const a = Math.abs(v);
  if (a >= 1e9) return `${Math.round(v / 1e8) / 10} mlrd`;
  if (a >= 1e6) return `${Math.round(v / 1e5) / 10} mln`;
  if (a >= 1e4) return `${Math.round(v / 100) / 10} ming`;
  return fmtNum(v);
};

export function AnswerChart({ chart }) {
  const c = chart || {};
  const labels = c.labels || [];
  const series = (c.series || []).slice(0, 4);
  if (!labels.length || !series.length) return null;
  const all = series.flatMap((s) => s.values);
  const max = Math.max(...all, 0), min = Math.min(...all, 0);
  const span = max - min || 1;
  const unit = c.unit ? ` ${c.unit}` : "";
  const many = labels.length > 12;
  const tip = (s, i) => `${labels[i]} — ${s.name}: ${fmtNum(s.values[i])}${unit}`;
  let plot;
  if (c.type === "line") {
    const W = 640, H = 220, L = 8, R = 8, T = 12, B = 8;
    const x = (i) => L + ((W - L - R) * i) / Math.max(labels.length - 1, 1);
    const y = (v) => T + (H - T - B) * (1 - (v - min) / span);
    plot = (
      <div className="ach-line">
        <div className="ach-y"><span>{fmtAxis(max)}</span><span>{fmtAxis(min + span / 2)}</span><span>{fmtAxis(min)}</span></div>
        <div className="grow">
          <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label={c.title}>
            {[0, 0.5, 1].map((g) => <line key={g} x1={L} x2={W - R} y1={T + (H - T - B) * g} y2={T + (H - T - B) * g} className="ach-grid" />)}
            {series.map((s, si) => (
              <g key={s.name}>
                <polyline fill="none" stroke={SERIES[si]} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" strokeLinecap="round"
                  points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} />
                {s.values.map((v, i) => (
                  <g key={i}>
                    {!many && <circle cx={x(i)} cy={y(v)} r="4" fill={SERIES[si]} stroke="#fff" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
                    <circle cx={x(i)} cy={y(v)} r="12" fill="transparent"><title>{tip(s, i)}</title></circle>
                  </g>
                ))}
              </g>
            ))}
          </svg>
          <div className="ach-x">{labels.map((l, i) => <span key={i}>{!many || i % Math.ceil(labels.length / 8) === 0 || i === labels.length - 1 ? l : ""}</span>)}</div>
        </div>
      </div>
    );
  } else {
    plot = (
      <div className="ach-bars" style={{ gridTemplateColumns: `repeat(${labels.length}, minmax(0, 1fr))` }}>
        {labels.map((l, i) => (
          <div key={i} className="ach-col">
            <div className="ach-group">
              {series.map((s, si) => (
                <div key={s.name} className="ach-bar-wrap" title={tip(s, i)}>
                  {series.length === 1 && !many && <span className="ach-val">{fmtAxis(s.values[i])}</span>}
                  <i style={{ height: `${Math.max((100 * Math.max(s.values[i], 0)) / (max || 1), s.values[i] > 0 ? 2 : 0)}%`, background: SERIES[si] }} />
                </div>
              ))}
            </div>
            <span className="ach-label" title={l}>{l}</span>
          </div>
        ))}
      </div>
    );
  }
  return (
    <figure className="ach">
      <figcaption>{c.title}{c.unit ? <span className="ach-unit"> · {c.unit}</span> : null}</figcaption>
      {series.length > 1 && (
        <div className="rep-legend">{series.map((s, si) => <span key={s.name}><span className="dot" style={{ background: SERIES[si] }} /> {s.name}</span>)}</div>
      )}
      {plot}
      <details className="ach-table">
        <summary>Jadval ko'rinishi</summary>
        <div className="ach-scroll">
          <table>
            <thead><tr><th />{series.map((s) => <th key={s.name}>{s.name}</th>)}</tr></thead>
            <tbody>{labels.map((l, i) => <tr key={i}><td>{l}</td>{series.map((s) => <td key={s.name} className="num">{fmtNum(s.values[i])}{unit}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </details>
      {c.source && <div className="rep-foot">Manba: {c.source}</div>}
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
