"use client";
import { useCallback, useEffect, useState } from "react";
import { get, post, put, getToken, setToken } from "@/lib/api";
import { Icon, Avatar, Modal, Spinner } from "@/components/ui";
import Login from "@/components/views/Login";
import Chat from "@/components/views/Chat";
import BossDashboard from "@/components/views/BossDashboard";
import Profile from "@/components/views/Profile";
import MyTasks from "@/components/views/MyTasks";
import Sources from "@/components/views/Sources";
import AdminUsers from "@/components/views/AdminUsers";
import AdminSettings from "@/components/views/AdminSettings";
import AdminMemory from "@/components/views/AdminMemory";
import Groups from "@/components/views/Groups";
import HeadCabinet from "@/components/views/HeadCabinet";

const NAV = {
  boss: [["dashboard", "Nazorat"], ["chat", "AI chat"], ["group", "Guruhlar"], ["sources", "Integratsiyalar"]],
  head: [["home", "Kabinet"], ["tasks", "Vazifalar"], ["chat", "AI yordamchi"], ["group", "Guruhlar"], ["sources", "Integratsiyalar"], ["profile", "Statistika"]],
  admin: [["users", "Xodimlar"], ["settings", "Sozlamalar"], ["memory", "Xotira"], ["dashboard", "Nazorat"], ["sources", "Integratsiyalar"]],
};
const ROLE = { boss: "Rahbar", head: "Bo'lim boshlig'i", admin: "Administrator" };

function Account({ user, onClose, onSaved }) {
  const [login, setLogin] = useState(user.login);
  const [password, setPassword] = useState("");
  const [current, setCurrent] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(e) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await put("/api/me", { login, password, current_password: current });
      onSaved(r.user);
    } catch (e2) { setErr(e2.message); } finally { setBusy(false); }
  }
  return (
    <Modal title="Login va parol" onClose={onClose}>
      <form className="col" onSubmit={save}>
        <div className="small muted">Kirish uchun login va parolingizni shu yerda o'zgartirasiz. Saqlash uchun joriy parol kerak. Parol o'zgarsa, boshqa qurilmalardagi kirishlar yopiladi.</div>
        <div className="field"><label className="label">Login</label>
          <input className="input" value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="username" /></div>
        <div className="field"><label className="label">Yangi parol</label>
          <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" placeholder="O'zgartirmasangiz bo'sh qoldiring" />
          <div className="hint">Kamida 4 belgi</div></div>
        <div className="field"><label className="label">Joriy parol</label>
          <input className="input" type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" /></div>
        {err && <div className="err">{err}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose}>Bekor qilish</button>
          <button className="btn primary" disabled={busy || !current || !login}>{busy ? "Saqlanmoqda…" : "Saqlash"}</button>
        </div>
      </form>
    </Modal>
  );
}

export default function App() {
  const [user, setUser] = useState(null);
  const [company, setCompany] = useState("");
  const [ready, setReady] = useState(false);
  const [view, setView] = useState({ name: "", params: {} });
  const [badge, setBadge] = useState({});
  const [account, setAccount] = useState(false);

  const go = useCallback((name, params = {}) => setView({ name, params }), []);
  const [pollNow, setPollNow] = useState(0);
  useEffect(() => { setPollNow((x) => x + 1); }, [view.name]);     // bo'lim almashganda belgilar darhol yangilanadi

  const enter = useCallback((u, comp) => {
    setUser(u);
    if (comp !== undefined) setCompany(comp);
    setView({ name: NAV[u.role][0][0], params: {} });
  }, []);

  useEffect(() => {
    (async () => {
      if (getToken()) {
        try { const r = await get("/api/me"); enter(r.user, r.company); } catch {}
      }
      setReady(true);
    })();
    const out = () => setUser(null);
    window.addEventListener("tm-logout", out);
    return () => window.removeEventListener("tm-logout", out);
  }, [enter]);

  useEffect(() => {
    if (!user) return;
    let stop = false;
    const tick = async () => { try { const r = await get("/api/poll"); if (!stop) setBadge(r); } catch {} };
    tick();
    const t = setInterval(tick, 5000);
    return () => { stop = true; clearInterval(t); };
  }, [user, pollNow]);

  async function logout() {
    try { await post("/api/logout"); } catch {}
    setToken(""); setUser(null);
  }

  const titleN = user ? (view.name === "chat" ? 0 : badge.chat_unread || 0) + (view.name === "group" ? 0 : badge.groups_unread || 0) : 0;
  useEffect(() => {
    if (typeof document === "undefined") return;
    const base = document.title.replace(/^\(\d+\)\s*/, "") || "TXT Vazifa";
    document.title = titleN > 0 ? `(${titleN}) ${base}` : base;
  }, [titleN]);

  if (!ready) return <div className="login-wrap"><Spinner /></div>;
  if (!user) return <Login onLogin={async (u) => { let c = ""; try { c = (await get("/api/me")).company; } catch {} enter(u, c); }} />;

  // qizil belgilar: har bo'limda nechta yangi narsa borligi (ochiq turgan bo'limning o'zida ko'rsatilmaydi)
  const count = (name) => {
    if (name === "tasks") return badge.open || 0;
    if (name === "dashboard") return badge.alerts || 0;
    if (name === "chat") return view.name === "chat" ? 0 : badge.chat_unread || 0;
    if (name === "group") return view.name === "group" ? 0 : badge.groups_unread || 0;
    return 0;
  };
  const navItems = NAV[user.role].filter(([name]) => name !== "group" || user.role === "boss" || badge.group_member);
  let body = null;
  if (view.name === "chat") body = <Chat key={view.params.text || "chat"} user={user} initialText={view.params.text} />;
  else if (view.name === "home") body = <HeadCabinet user={user} go={go} openAccount={() => setAccount(true)} />;
  else if (view.name === "dashboard") body = <BossDashboard user={user} go={go} />;
  else if (view.name === "profile") body = <Profile user={user} userId={view.params.id || user.id} go={go} />;
  else if (view.name === "tasks") body = <MyTasks user={user} />;
  else if (view.name === "sources") body = <Sources user={user} />;
  else if (view.name === "users") body = <AdminUsers user={user} />;
  else if (view.name === "settings") body = <AdminSettings user={user} />;
  else if (view.name === "memory") body = <AdminMemory user={user} />;
  else if (view.name === "group") body = <Groups user={user} />;

  return (
    <div className="shell">
      <aside className="side">
        <div className="brand"><div className="brand-mark">{(company || "TM").slice(0, 2).toUpperCase()}</div><span>{company || "Task Manager"}</span></div>
        {navItems.map(([name, label]) => (
          <button key={name} className={`nav ${view.name === name ? "active" : ""}`} onClick={() => go(name)}>
            {label}
            {count(name) > 0 && <span className="count">{count(name)}</span>}

          </button>
        ))}
        <div className="side-foot">
          <button className="btn ghost icon" style={{ padding: 0, borderRadius: "50%" }} onClick={() => setAccount(true)} title="Hisobim — login va parolni o'zgartirish"><Avatar name={user.name} /></button>
          <div className="grow who" style={{ cursor: "pointer" }} onClick={() => setAccount(true)} title="Hisobim">
            <div style={{ fontWeight: 600, lineHeight: 1.2 }}>{user.name}</div>
            <div className="small muted">{user.role === "head" ? user.department : ROLE[user.role]}</div>
          </div>
          <button className="btn ghost icon" onClick={() => setAccount(true)} title="Login va parolni o'zgartirish" aria-label="Login va parolni o'zgartirish"><Icon name="key" /></button>
          <button className="btn ghost sm" onClick={logout} title="Chiqish">Chiqish</button>
        </div>
      </aside>
      <main className="main">{body}</main>
      {account && <Account user={user} onClose={() => setAccount(false)} onSaved={(u) => { setUser(u); setAccount(false); }} />}
    </div>
  );
}
