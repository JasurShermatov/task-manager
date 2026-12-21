"use client";
import { useState } from "react";
import { Icon, useApi, Pill, Spinner, StatBar, StatLegend, fmtLeft } from "@/components/ui";

const ORDER = { overdue: 0, incomplete: 1, open: 2 };
const MONTHS = ["Yan", "Fev", "Mar", "Apr", "May", "Iyn", "Iyl", "Avg", "Sen", "Okt", "Noy", "Dek"];
const ASK = ["Menga berilgan vazifalardan qaysi biri eng shoshilinch?", "Bo'limim ma'lumotlarini tahlil qilib ber", "Shu oydagi natijamni qanday yaxshilasam bo'ladi?"];

function greeting() {
  const h = new Date().getHours();
  return h < 11 ? "Xayrli tong" : h < 17 ? "Xayrli kun" : "Xayrli kech";
}

/* "2 soat 10 daq qoldi" -> ["2 soat 10 daq", "qoldi"] */
function splitLeft(sec) {
  const s = fmtLeft(sec);
  const i = s.lastIndexOf(" ");
  return [s.slice(0, i), s.slice(i + 1)];
}

function summary(active) {
  const overdue = active.filter((t) => t.status === "overdue").length;
  const back = active.filter((t) => t.status === "incomplete").length;
  if (!active.length) return "Hozir sizdan javob kutilayotgan vazifa yo'q.";
  const parts = [`${active.length} ta vazifa javobingizni kutyapti`];
  if (overdue) parts.push(`${overdue} tasining muddati o'tgan`);
  if (back) parts.push(`${back} tasi to'ldirish uchun qaytgan`);
  return parts.join(", ") + ".";
}

export default function HeadCabinet({ user, go, openAccount }) {
  const tasksQ = useApi("/api/tasks", { interval: 10000 });
  const profQ = useApi(`/api/profile/${user.id}?period=month`, { interval: 30000 });
  const groupQ = useApi("/api/groups", { interval: 15000 });
  const [ask, setAsk] = useState("");

  const tasks = (tasksQ.data && tasksQ.data.tasks) || [];
  const active = tasks
    .filter((t) => t.status in ORDER)
    .sort((a, b) => ORDER[a.status] - ORDER[b.status] || a.seconds_left - b.seconds_left);
  const sent = tasks.filter((t) => t.answered).slice(0, 6);
  const stats = profQ.data && profQ.data.stats;
  const months = (profQ.data && profQ.data.months) || [];
  const maxGiven = Math.max(1, ...months.map((m) => m.given));
  const myGroups = (groupQ.data && groupQ.data.groups) || [];

  const toChat = (text) => { if (text.trim()) go("chat", { text: text.trim() }); };

  return (
    <div className="page cab">
      <header className="cab-hello">
        <div>
          <h1 className="h1">{greeting()}, {user.name.split(" ")[0]}</h1>
          <p className="cab-lead">{tasksQ.loading ? "Yuklanmoqda…" : summary(active)}</p>
        </div>
        {openAccount && (
          <button type="button" className="btn sm cab-account" onClick={openAccount}><Icon name="key" size={15} /> Login va parol</button>
        )}
      </header>

      <div className="cab-grid">
        <div className="cab-col">
          <section>
            <div className="cab-sec-head">
              <h2 className="h2">Navbatdagi vazifalar</h2>
              <button className="btn ghost sm" onClick={() => go("tasks")}>Hammasi</button>
            </div>
            {tasksQ.loading ? <div className="card"><Spinner /></div> : active.length === 0 ? (
              <div className="card cab-clear">
                <b>Navbat bo'sh</b>
                <span>Rahbar yangi vazifa bersa, shu yerda muddati bilan ko'rinadi.</span>
              </div>
            ) : (
              <ol className="card pad-0 cab-queue">
                {active.map((t) => {
                  const [amount, word] = splitLeft(t.seconds_left);
                  const tone = t.status === "overdue" ? "red" : t.status === "incomplete" ? "yellow" : "";
                  return (
                    <li key={t.id} className={`cab-q ${tone}`}>
                      <div className="cab-q-time">
                        <b>{amount}</b>
                        <span>{word}</span>
                      </div>
                      <div className="cab-q-main">
                        <div className="cab-q-title">{t.title}</div>
                        {t.description && t.description !== t.title && <div className="cab-q-desc clamp">{t.description}</div>}
                        <div className="cab-q-meta">
                          Muddat {t.deadline}
                          {t.status === "incomplete" && t.ai_comment ? ` · Qaytdi: ${t.ai_comment}` : ""}
                        </div>
                      </div>
                      <button className={`btn sm ${tone ? "primary" : ""}`} onClick={() => go("tasks")}>
                        {t.status === "incomplete" ? "To'ldirish" : "Javob berish"}
                      </button>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>

          <section>
            <div className="cab-sec-head">
              <h2 className="h2">Topshirilganlar</h2>
              <button className="btn ghost sm" onClick={() => go("tasks")}>Hammasi</button>
            </div>
            {sent.length === 0 ? (
              <div className="card cab-clear"><span>Hali topshirilgan vazifa yo'q.</span></div>
            ) : (
              <ul className="card pad-0 cab-sent">
                {sent.map((t) => (
                  <li key={t.id}>
                    <div className="grow">
                      <div className="cab-q-title">{t.title}</div>
                      <div className="cab-q-meta">Topshirildi {t.answered}{t.ai_comment ? ` · ${t.ai_comment}` : ""}</div>
                    </div>
                    <Pill color={t.color}>{t.label}</Pill>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <aside className="cab-col">
          <section>
            <div className="cab-sec-head"><h2 className="h2">AI yordamchi</h2></div>
            <form className="card cab-ask" onSubmit={(e) => { e.preventDefault(); toChat(ask); }}>
              <textarea
                className="textarea" rows={3} value={ask} onChange={(e) => setAsk(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); toChat(ask); } }}
                placeholder="Savol bering yoki vazifangizga javobni yozing"
                aria-label="AI yordamchiga xabar"
              />
              <div className="cab-ask-row">
                <span className="hint">Bo'limingiz ma'lumotlari va internet asosida javob beradi</span>
                <button className="btn primary sm" disabled={!ask.trim()}>So'rash</button>
              </div>
              <div className="cab-chips">
                {ASK.map((q) => <button type="button" key={q} className="cab-chip" onClick={() => toChat(q)}>{q}</button>)}
              </div>
            </form>
          </section>

          <section>
            <div className="cab-sec-head">
              <h2 className="h2">Shu oydagi natijam</h2>
              <button className="btn ghost sm" onClick={() => go("profile")}>Batafsil</button>
            </div>
            <div className="card">
              {!stats ? <Spinner /> : (
                <>
                  <div className="cab-score">
                    <b>{stats.closed ? `${stats.pct_done}%` : "—"}</b>
                    <span>{stats.given} ta vazifadan {stats.done + stats.late} tasi bajarildi{stats.in_progress ? `, ${stats.in_progress} tasi jarayonda` : ""}{stats.failed ? `, ${stats.failed} tasi bajarilmadi` : ""}</span>
                  </div>
                  <StatBar s={stats} />
                  <div className="mt"><StatLegend s={stats} /></div>
                  <div className="cab-months" role="img" aria-label="Oxirgi olti oy bo'yicha bajarilish">
                    {months.map((m) => (
                      <div key={m.month} className="cab-month" title={`${m.month}: ${m.given} ta, ${m.pct_done}%`}>
                        <div className="cab-month-bar">
                          <i className="fail" style={{ height: `${(100 * m.failed) / maxGiven}%` }} />
                          <i className="ok" style={{ height: `${(100 * (m.done + m.late)) / maxGiven}%` }} />
                        </div>
                        <span>{MONTHS[Number(m.month.slice(5, 7)) - 1]}</span>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          </section>

          {myGroups.length > 0 && (
            <section>
              <div className="cab-sec-head">
                <h2 className="h2">Guruhlar</h2>
                <button className="btn ghost sm" onClick={() => go("group")}>Ochish</button>
              </div>
              <div className="card cab-group" onClick={() => go("group")} role="button" tabIndex={0}
                   onKeyDown={(e) => { if (e.key === "Enter") go("group"); }}>
                {myGroups.slice(0, 4).map((g) => (
                  <div key={g.id} className="cab-msg">
                    <b>{g.name}</b>
                    <span className="clamp">{g.last_text ? `${g.last_name}: ${g.last_text}` : "Hali xabar yo'q"}</span>
                  </div>
                ))}
              </div>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
