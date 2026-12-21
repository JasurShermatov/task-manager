"use client";
import { useState } from "react";
import { api, setToken } from "@/lib/api";

export default function Login({ onLogin }) {
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setBusy(true); setErr("");
    try {
      const r = await api("/api/login", { method: "POST", body: { login, password } });
      setToken(r.token);
      onLogin(r.user);
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-wrap">
      <form className="login card col gap-l" style={{ padding: 28 }} onSubmit={submit}>
        <div>
          <div className="brand" style={{ padding: 0, marginBottom: 14 }}><div className="brand-mark">TM</div><span>Task Manager AI</span></div>
          <div className="h1" style={{ fontSize: 20 }}>Tizimga kirish</div>
          <div className="sub">Login va parolingizni kiriting</div>
        </div>
        <div className="col">
          <div className="field"><label className="label">Login</label>
            <input className="input" value={login} onChange={(e) => setLogin(e.target.value)} autoFocus autoComplete="username" /></div>
          <div className="field"><label className="label">Parol</label>
            <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" /></div>
          {err && <div className="err">{err}</div>}
        </div>
        <button className="btn primary" disabled={busy || !login || !password}>{busy ? "Kirilmoqda…" : "Kirish"}</button>
      </form>
    </div>
  );
}
