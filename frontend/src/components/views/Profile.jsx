"use client";
import { Fragment, useEffect, useState } from "react";
import { useApi, TaskCard, StatBar, StatLegend, Pill, Avatar, Spinner, Empty } from "@/components/ui";

const MONTHS = ["Yan", "Fev", "Mar", "Apr", "May", "Iyn", "Iyl", "Avg", "Sen", "Okt", "Noy", "Dek"];
const MONTHS_FULL = ["Yanvar", "Fevral", "Mart", "Aprel", "May", "Iyun", "Iyul", "Avgust", "Sentabr", "Oktabr", "Noyabr", "Dekabr"];
const FILTERS = [
  ["all", "Hammasi", () => true],
  ["finished", "Bajarildi", (t) => t.status === "done" || t.status === "late"],
  ["open", "Jarayonda", (t) => t.status === "open" || t.status === "incomplete"],
  ["failed", "Bajarilmadi", (t) => t.status === "overdue"],
];

function monthShort(key) {
  const m = parseInt(String(key).slice(5, 7), 10);
  return MONTHS[m - 1] || key;
}
function monthFull(key) {
  const m = parseInt(String(key).slice(5, 7), 10);
  return MONTHS_FULL[m - 1] ? `${MONTHS_FULL[m - 1]} ${String(key).slice(0, 4)}` : key;
}

/* Oxirgi 6 oy: ustun balandligi — berilgan vazifalar soni; ichida holatlar ulushi */
function MonthChart({ months, selected, onSelect }) {
  const max = Math.max(1, ...months.map((m) => m.given || 0));
  return (
    <div className="prof-chart">
      {months.map((m) => {
        const given = m.given || 0;
        const h = given ? Math.max(8, Math.round((100 * given) / max)) : 0;
        const part = (n) => (given && n ? `${(100 * n) / given}%` : 0);
        const ok = (m.done || 0) + (m.late || 0);
        return (
          <button
            key={m.month}
            type="button"
            className={`prof-col ${selected === m.month ? "active" : ""}`}
            onClick={() => onSelect(m.month)}
            title={`${monthFull(m.month)}: ${given} berildi, ${ok} bajarildi, ${m.failed || 0} bajarilmadi`}
          >
            <span className="prof-col-top num">{m.closed ? `${m.pct_done}%` : "—"}</span>
            <span className="prof-col-track">
              <span className="prof-col-bar" style={{ height: `${h}%` }}>
                {/* pastdan tepaga: yashil, sariq, qizil, kulrang */}
                {m.overdue ? <i className="red" style={{ height: part(m.overdue) }} /> : null}
                {m.in_progress ? <i className="yellow" style={{ height: part(m.in_progress) }} /> : null}
                {ok ? <i className="green" style={{ height: part(ok) }} /> : null}
              </span>
            </span>
            <span className="prof-col-label">{monthShort(m.month)}</span>
            <span className="prof-col-n num">{given} ta</span>
          </button>
        );
      })}
    </div>
  );
}

export default function Profile({ user, userId, go }) {
  const [period, setPeriod] = useState("month");
  const [filter, setFilter] = useState("all");
  const [openId, setOpenId] = useState(null);
  const { data, error } = useApi(`/api/profile/${userId}?period=${period}`, { interval: 15000 });

  useEffect(() => { setPeriod("month"); setFilter("all"); setOpenId(null); }, [userId]);

  const back = user.role !== "head" && (
    <button className="btn ghost sm prof-back" onClick={() => go("dashboard")}>← Nazorat</button>
  );

  if (!data) {
    return (
      <div className="page">
        {back}
        {error ? <div className="err mt">{error}</div> : <div className="empty"><Spinner /></div>}
      </div>
    );
  }

  const u = data.user || {};
  const s = data.stats || {};
  const months = data.months || [];
  const tasks = data.tasks || [];
  const selected = period === "month" ? (months.length ? months[months.length - 1].month : "") : period;
  const pred = (FILTERS.find((f) => f[0] === filter) || FILTERS[0])[2];
  const shown = tasks.filter(pred);
  const count = (key) => tasks.filter((FILTERS.find((f) => f[0] === key) || FILTERS[0])[2]).length;
  const subtitle = [u.department, u.position].filter(Boolean).join(" · ");
  const periodLabel = selected ? monthFull(selected) : s.period;

  return (
    <div className="page">
      {back}
      <div className="page-head">
        <div className="row">
          <Avatar name={u.name} lg />
          <div>
            <div className="h1">{u.name}</div>
            <div className="sub">{subtitle || (u.role === "head" ? "Bo'lim boshlig'i" : "")}</div>
          </div>
        </div>
        <div className="prof-score">
          <b className="num">{s.closed ? `${s.pct_done}%` : "—"}</b>
          <span className="small muted">{periodLabel} · bajarilish</span>
        </div>
      </div>
      {error && <div className="err mb">{error}</div>}

      {/* 6 oylik dinamika */}
      <div className="card">
        <div className="row between mb">
          <div className="h2">Oxirgi 6 oy</div>
          <div className="small muted">Oyni tanlash uchun ustunni bosing</div>
        </div>
        <MonthChart months={months} selected={selected} onSelect={(m) => { setPeriod(m); setOpenId(null); }} />
      </div>

      {/* Tanlangan oy raqamlari */}
      <div className="grid c3 keep2 prof-stats mt">
        <div className="card stat"><b>{s.given || 0}</b><span>Berildi</span></div>
        <div className="card stat"><b className={s.finished ? "t-green" : ""}>{s.finished || 0}</b><span>Bajarildi{s.late ? ` (${s.late} tasi kechikib)` : ""}</span></div>
        <div className="card stat"><b className={s.in_progress ? "t-yellow" : ""}>{s.in_progress || 0}</b><span>Jarayonda</span></div>
        <div className="card stat"><b className={s.failed ? "t-red" : ""}>{s.failed || 0}</b><span>Bajarilmadi</span></div>
        <div className="card stat"><b>{s.incomplete || 0}</b><span>Shundan javobi to'liq emas</span></div>
        <div className="card stat"><b>{s.closed ? `${s.pct_done}%` : "—"}</b><span>Bajarilish foizi (yopilganlardan)</span></div>
      </div>

      <div className="card mt col">
        <StatBar s={s} />
        <StatLegend s={s} />
        <div className={s.failed > 0 ? "prof-summary t-red" : "prof-summary"}>
          {s.given
            ? `${periodLabel}: ${s.given} ta vazifadan ${s.finished || 0} tasi bajarildi, ${s.in_progress || 0} tasi jarayonda, ${s.failed || 0} tasi bajarilmadi.`
            : `${periodLabel}: vazifa berilmagan.`}
        </div>
      </div>

      {/* Vazifalar */}
      <div className="row between wrap mt-l mb">
        <div className="h2">Vazifalar</div>
        <div className="tabs prof-tabs">
          {FILTERS.map(([key, label]) => (
            <button key={key} className={`tab ${filter === key ? "active" : ""}`} onClick={() => { setFilter(key); setOpenId(null); }}>
              {label} <span className="muted num">{count(key)}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="card pad-0">
        {shown.length === 0 ? (
          <Empty>{tasks.length ? "Bu filtr bo'yicha vazifa yo'q" : "Bu davrda vazifa berilmagan"}</Empty>
        ) : (
          <div className="prof-scroll">
            <table className="table">
              <thead>
                <tr><th>Holat</th><th>Vazifa</th><th>Berildi</th><th>Muddat</th><th>Javob vaqti</th></tr>
              </thead>
              <tbody>
                {shown.map((t) => (
                  <Fragment key={t.id}>
                    <tr className={`click ${openId === t.id ? "prof-open" : ""}`} onClick={() => setOpenId(openId === t.id ? null : t.id)}>
                      <td><Pill color={t.color}>{t.label}</Pill></td>
                      <td className="prof-title">{t.title}</td>
                      <td className="small muted nowrap">{t.created}</td>
                      <td className="small muted nowrap">{t.deadline}</td>
                      <td className="small muted nowrap">{t.answered || "—"}</td>
                    </tr>
                    {openId === t.id && (
                      <tr className="prof-detail">
                        <td colSpan={5}><TaskCard task={t} showAssignee={false} /></td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
