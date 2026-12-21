"use client";
import { useState } from "react";
import { post } from "@/lib/api";
import { useApi, TaskCard, StatBar, Avatar, Spinner, Empty, Modal, fmtLeft, ReportChart, TrendChart } from "@/components/ui";

const PERIODS = [["today", "Bugun"], ["week", "Hafta"], ["month", "Oy"]];

/* Rahbar qarori tugmalari: qabul qilish / qaytarish / bekor qilish */
function AlertActions({ task, onDone }) {
  const [busy, setBusy] = useState(false);
  const [returning, setReturning] = useState(false);
  const [comment, setComment] = useState("");
  const [err, setErr] = useState("");

  async function act(action, extra = {}) {
    setBusy(true); setErr("");
    try {
      await post(`/api/tasks/${task.id}/decision`, { action, ...extra });
      setReturning(false); setComment("");
      onDone && onDone();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }

  if (task.status === "incomplete") {
    return (
      <div className="col gap-s">
        {returning ? (
          <div className="row wrap">
            <input
              className="input grow boss-comment"
              placeholder="Izoh: nima yetishmayapti? (ixtiyoriy)"
              value={comment}
              autoFocus
              onChange={(e) => setComment(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !busy && act("return", { comment })}
            />
            <button className="btn primary sm" disabled={busy} onClick={() => act("return", { comment })}>Yuborish</button>
            <button className="btn ghost sm" disabled={busy} onClick={() => { setReturning(false); setComment(""); }}>Bekor</button>
          </div>
        ) : (
          <div className="row wrap">
            <button className="btn primary sm" disabled={busy} onClick={() => act("accept")}>Qabul qilish</button>
            <button className="btn sm" disabled={busy} onClick={() => setReturning(true)}>Qaytarish</button>
          </div>
        )}
        {err && <div className="err">{err}</div>}
      </div>
    );
  }
  return (
    <div className="col gap-s">
      <div className="row wrap">
        <button className="btn sm" disabled={busy} onClick={() => act("accept")}>Baribir qabul qilish</button>
        <button className="btn danger sm" disabled={busy} onClick={() => act("cancel")}>Bekor qilish</button>
      </div>
      {err && <div className="err">{err}</div>}
    </div>
  );
}

function HeadCard({ h, go }) {
  const finished = (h.done || 0) + (h.late || 0);
  return (
    <div className="card click col" onClick={() => go("profile", { id: h.user_id })}>
      <div className="row">
        <Avatar name={h.name} />
        <div className="grow">
          <div className="h2 boss-ellipsis">{h.name}</div>
          <div className="small muted boss-ellipsis">{h.department}</div>
        </div>
        <div className="boss-pct num">{h.given ? `${h.pct_done}%` : "—"}</div>
      </div>
      <StatBar s={h} />
      <div className="row between wrap small">
        <span className="muted">
          {h.given} berildi · {finished} bajarildi · {h.in_progress || 0} jarayonda ·{" "}
          <span className={h.failed > 0 ? "t-red boss-strong" : ""}>{h.failed} bajarilmadi</span>
        </span>
        {h.recent && h.recent.length > 0 && (
          <span className="row gap-s">
            {h.recent.map((t) => (
              <span key={t.id} className={`dot ${t.color}`} title={`${t.title} — ${t.label}`} />
            ))}
          </span>
        )}
      </div>
    </div>
  );
}

export default function BossDashboard({ user, go }) {
  const [period, setPeriod] = useState("month");
  const [open, setOpen] = useState(null);
  const [allAlerts, setAllAlerts] = useState(false);
  const { data, error, loading, reload } = useApi(`/api/dashboard?period=${period}`, { interval: 10000 });
  const isBoss = user.role === "boss";

  const head = (
    <div className="page-head">
      <div>
        <div className="h1">Nazorat</div>
        <div className="sub">Bo'limlar bo'yicha vazifalar holati{data ? ` · ${data.period}` : ""}</div>
      </div>
      <div className="tabs">
        {PERIODS.map(([k, label]) => (
          <button key={k} className={`tab ${period === k ? "active" : ""}`} onClick={() => setPeriod(k)}>{label}</button>
        ))}
      </div>
    </div>
  );

  if (!data) {
    return (
      <div className="page">
        {head}
        {error ? <div className="err">{error}</div> : <div className="empty"><Spinner /></div>}
      </div>
    );
  }

  const tot = data.total || {};
  const alerts = data.alerts || [];
  const heads = data.heads || [];
  const waiting = data.waiting || [];
  const feed = data.feed || [];
  const finished = (tot.done || 0) + (tot.late || 0);
  const redCount = alerts.filter((t) => t.status === "overdue").length;

  return (
    <div className="page">
      {head}
      {error && <div className="err mb">{error}</div>}

      {/* 1. Umumiy raqamlar */}
      <div className="grid c4 keep2">
        <div className="card stat"><b>{tot.given || 0}</b><span>Berilgan vazifalar</span></div>
        <div className="card stat">
          <b className={finished ? "t-green" : ""}>{finished}</b>
          <span>Bajarildi</span>
        </div>
        <div className="card stat">
          <b className={tot.failed > 0 ? "t-red" : ""}>{tot.failed || 0}</b>
          <span>Bajarilmadi</span>
        </div>
        <div className="card stat"><b className={tot.in_progress > 0 ? "t-yellow" : ""}>{tot.in_progress || 0}</b><span>Jarayonda</span></div>
      </div>

      {/* 1b. Bajarilish foizi + dinamika + bo'limlar kesimi */}
      <div className="grid c2 mt boss-over">
        <div className="card">
          <div className="row between top">
            <div>
              <div className="h2">Bajarilish</div>
              <div className="small muted">{data.period} · yopilgan {tot.closed || 0} ta vazifadan</div>
            </div>
            <div className="boss-big num">{tot.closed ? `${tot.pct_done}%` : "—"}</div>
          </div>
          <div className="bar boss-bar-lg mt">
            {tot.finished ? <i className="green" style={{ width: `${(100 * tot.finished) / Math.max(tot.given, 1)}%` }} /> : null}
            {tot.in_progress ? <i className="yellow" style={{ width: `${(100 * tot.in_progress) / Math.max(tot.given, 1)}%` }} /> : null}
            {tot.failed ? <i className="red" style={{ width: `${(100 * tot.failed) / Math.max(tot.given, 1)}%` }} /> : null}
          </div>
          <div className="row wrap small muted mt" style={{ gap: 14 }}>
            <span><span className="dot green" /> Bajarildi {tot.finished || 0}{tot.late ? ` (${tot.late} tasi kechikib)` : ""}</span>
            <span><span className="dot yellow" /> Jarayonda {tot.in_progress || 0}</span>
            <span><span className="dot red" /> Bajarilmadi {tot.failed || 0}</span>
          </div>
          <div className="boss-sep" />
          <div className="h2">Oxirgi 14 kun</div>
          <TrendChart days={data.trend} />
        </div>
        <div className="card">
          {heads.length === 0 ? <Empty>Bo'lim boshliqlari hali qo'shilmagan</Empty> : (
            <ReportChart chart={{
              title: `Bo'lim boshliqlari kesimida · ${data.period}`,
              rows: [...heads].sort((a, b) => (b.failed - a.failed) || (b.given - a.given)).map((h) => ({
                name: h.name, department: h.department, done: h.finished || 0, progress: h.in_progress || 0, failed: h.failed || 0, pct: h.pct_done, closed: h.closed })),
            }} />
          )}
        </div>
      </div>

      {/* 1c. Rahbar javobini kutayotgan savollar */}
      {(data.asking || []).length > 0 && (
        <>
          <div className="row mt-l mb">
            <div className="h2">Sizning javobingiz kutilmoqda</div>
            <span className="boss-count yellow">{data.asking.length}</span>
          </div>
          <div className="col">
            {data.asking.map((t) => (
              <div key={t.id} className="card yellow boss-ask">
                <div className="grow">
                  <div className="boss-strong">{t.assignee} <span className="muted small">· {t.department} · «{t.title}»</span></div>
                  <div className="boss-ask-q">{t.notes[t.notes.length - 1].text}</div>
                  <div className="small muted">Javobingizgacha bu vazifaning muddat nazorati to'xtab turadi.</div>
                </div>
                {isBoss && <button className="btn primary sm nowrap" onClick={() => go("chat", { text: `${t.assignee.split(" ")[0]}ga «${t.title}» vazifasi bo'yicha ayt: ` })}>Javob yozish</button>}
              </div>
            ))}
          </div>
        </>
      )}

      {/* 2. Diqqat talab qiladi */}
      <div className="row between mt-l mb">
        <div className="row">
          <div className="h2">Diqqat talab qiladi</div>
          {alerts.length > 0 && <span className="boss-count">{alerts.length}</span>}
        </div>
        {alerts.length > 0 && (
          <div className="small muted">
            <span className="dot red" /> {redCount} javob bermadi · <span className="dot yellow" /> {alerts.length - redCount} to'liq emas
          </div>
        )}
      </div>
      {alerts.length === 0 ? (
        <div className="card green boss-allok">
          <span className="dot green" /> Hammasi joyida — bajarilmagan vazifa yo'q
        </div>
      ) : (
        <div className="col">
          {(allAlerts ? alerts : alerts.slice(0, 3)).map((t) => (
            <TaskCard key={t.id} task={t} tint>
              {isBoss ? <AlertActions task={t} onDone={reload} /> : null}
            </TaskCard>
          ))}
          {alerts.length > 3 && (
            <button className="btn ghost" onClick={() => setAllAlerts((x) => !x)}>
              {allAlerts ? "Yig'ish" : `Yana ${alerts.length - 3} tasini ko'rsatish`}
            </button>
          )}
        </div>
      )}

      {/* 3. Bo'limlar */}
      <div className="row between mt-l mb">
        <div className="h2">Bo'limlar</div>
        <div className="small muted">{heads.length} ta bo'lim boshlig'i</div>
      </div>
      {heads.length === 0 ? (
        <div className="card"><Empty>Bo'lim boshliqlari hali qo'shilmagan (Admin → Xodimlar)</Empty></div>
      ) : (
        <div className="grid auto">
          {heads.map((h) => <HeadCard key={h.user_id} h={h} go={go} />)}
        </div>
      )}

      {/* 4. Kutilmoqda / So'nggi javoblar */}
      <div className="grid c2 mt-l">
        <div>
          <div className="row between mb">
            <div className="h2">Jarayonda</div>
            <div className="small muted">{waiting.length} ta</div>
          </div>
          <div className="card pad-0">
            {waiting.length === 0 ? (
              <Empty>Jarayondagi vazifa yo'q</Empty>
            ) : (
              waiting.map((t) => (
                <div key={t.id} className="boss-line" onClick={() => setOpen(t)}>
                  <span className="dot" />
                  <div className="grow">
                    <div className="boss-ellipsis boss-strong">{t.title}</div>
                    <div className="small muted boss-ellipsis">{t.assignee} · {t.department}</div>
                  </div>
                  <div className={`small nowrap ${t.seconds_left < 3600 ? "t-yellow" : "muted"}`}>{fmtLeft(t.seconds_left)}</div>
                </div>
              ))
            )}
          </div>
        </div>
        <div>
          <div className="row between mb">
            <div className="h2">So'nggi javoblar</div>
            <div className="small muted">{feed.length} ta</div>
          </div>
          <div className="card pad-0">
            {feed.length === 0 ? (
              <Empty>Hali javoblar yo'q</Empty>
            ) : (
              feed.map((t) => (
                <div key={t.id} className="boss-line top" onClick={() => setOpen(t)}>
                  <span className="dot green boss-dot-top" />
                  <div className="grow">
                    <div className="row between">
                      <div className="boss-ellipsis boss-strong">{t.title}</div>
                      <div className="small muted nowrap">{t.answered}</div>
                    </div>
                    <div className="small muted boss-ellipsis">
                      {t.assignee} · {t.department}{t.status === "late" ? " · kechikib" : ""}
                    </div>
                    {t.answer_text && <div className="small clamp boss-answer">{t.answer_text}</div>}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {open && (
        <Modal title="Vazifa" onClose={() => setOpen(null)}>
          <TaskCard task={open} />
        </Modal>
      )}
    </div>
  );
}
