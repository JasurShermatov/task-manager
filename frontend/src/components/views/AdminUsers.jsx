"use client";
import { useMemo, useState } from "react";
import { post, put } from "@/lib/api";
import { useApi, Pill, Avatar, Spinner, Empty, Modal } from "@/components/ui";

const ROLE_LABEL = { admin: "Administrator", boss: "Rahbar", head: "Bo'lim boshlig'i" };
const ROLE_ORDER = { boss: 0, head: 1, admin: 2 };
const NEW = "__new__";
const EMPTY = { name: "", login: "", password: "", role: "head", department: "", position: "", active: true };

function UserForm({ initial, isEdit, isSelf, departments, onClose, onSaved }) {
  const [f, setF] = useState(initial);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));

  const [newDept, setNewDept] = useState(false);
  const deptOptions = initial.department && !departments.includes(initial.department) ? [initial.department, ...departments] : departments;
  async function submit(e) {
    e.preventDefault();
    setErr("");
    const name = f.name.trim();
    const login = f.login.trim();
    const department = f.department.trim();
    if (!name || !login) return setErr("Ism va login kerak");
    if (!isEdit && f.password.length < 4) return setErr("Parol kamida 4 belgi bo'lishi kerak");
    if (isEdit && f.password && f.password.length < 4) return setErr("Parol kamida 4 belgi bo'lishi kerak");
    if (f.role === "head" && !department) return setErr(newDept ? "Yangi bo'lim nomini yozing" : "Bo'limni tanlang");
    setBusy(true);
    try {
      if (isEdit) {
        const body = { name, login, role: f.role, department, position: f.position.trim(), active: !!f.active };
        if (f.password) body.password = f.password;
        await put(`/api/users/${initial.id}`, body);
      } else {
        await post("/api/users", { name, login, password: f.password, role: f.role, department, position: f.position.trim() });
      }
      onSaved();
    } catch (e2) {
      setErr(e2.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Modal title={isEdit ? "Xodimni tahrirlash" : "Xodim qo'shish"} onClose={onClose}>
      <form className="col" onSubmit={submit} autoComplete="off">
        <div className="field">
          <label className="label">Ism familiya</label>
          <input className="input" value={f.name} onChange={set("name")} autoFocus placeholder="Masalan: Jasur Shermatov" />
        </div>
        <div className="grid c2">
          <div className="field">
            <label className="label">Login</label>
            <input className="input mono" value={f.login} onChange={set("login")} autoComplete="off" />
          </div>
          <div className="field">
            <label className="label">{isEdit ? "Yangi parol" : "Parol"}</label>
            <input className="input" type="password" value={f.password} onChange={set("password")} autoComplete="new-password"
              placeholder={isEdit ? "O'zgartirmaslik uchun bo'sh qoldiring" : "Kamida 4 belgi"} />
          </div>
        </div>
        <div className="grid c2">
          <div className="field">
            <label className="label">Rol</label>
            <select className="select" value={f.role} onChange={set("role")}>
              <option value="head">Bo'lim boshlig'i</option>
              <option value="boss">Rahbar</option>
              <option value="admin">Administrator</option>
            </select>
          </div>
          {f.role === "head" && (
            <div className="field">
              <label className="label" htmlFor="adm-dept">Bo'lim *</label>
              <select id="adm-dept" className="select" value={newDept ? NEW : f.department}
                onChange={(e) => {
                  if (e.target.value === NEW) { setNewDept(true); setF((x) => ({ ...x, department: "" })); }
                  else { setNewDept(false); setF((x) => ({ ...x, department: e.target.value })); }
                }}>
                <option value="">Bo'limni tanlang</option>
                {deptOptions.map((d) => <option key={d} value={d}>{d}</option>)}
                <option value={NEW}>+ Yangi bo'lim qo'shish</option>
              </select>
              {newDept && (
                <input className="input" style={{ marginTop: 8 }} value={f.department} onChange={set("department")} autoFocus
                  placeholder="Yangi bo'lim nomi" aria-label="Yangi bo'lim nomi" />
              )}
            </div>
          )}
        </div>
        <div className="field">
          <label className="label" htmlFor="adm-pos">Lavozim</label>
          <input id="adm-pos" className="input" value={f.position} onChange={set("position")} placeholder="Ixtiyoriy, masalan: Marketing direktori" />
        </div>
        {isEdit && (
          <label className="adm-check">
            <input type="checkbox" checked={!!f.active} onChange={set("active")} disabled={isSelf} />
            <span>Faol{isSelf ? " (o'zingizni o'chira olmaysiz)" : " — o'chirilsa tizimga kira olmaydi"}</span>
          </label>
        )}
        {err && <div className="err">{err}</div>}
        <div className="row" style={{ justifyContent: "flex-end", marginTop: 4 }}>
          <button type="button" className="btn" onClick={onClose}>Bekor qilish</button>
          <button className="btn primary" disabled={busy}>{busy ? "Saqlanmoqda…" : isEdit ? "Saqlash" : "Qo'shish"}</button>
        </div>
      </form>
    </Modal>
  );
}

export default function AdminUsers({ user }) {
  const { data, error, loading, reload } = useApi("/api/users");
  const [modal, setModal] = useState(null); // null | {mode:'add'} | {mode:'edit', u}

  const users = useMemo(() => {
    const list = (data && data.users) || [];
    return [...list].sort((a, b) =>
      (ROLE_ORDER[a.role] ?? 9) - (ROLE_ORDER[b.role] ?? 9) ||
      (a.department || "").localeCompare(b.department || "") ||
      (a.name || "").localeCompare(b.name || ""));
  }, [data]);
  const deptQ = useApi("/api/departments");
  const departments = useMemo(() => ((deptQ.data && deptQ.data.departments) || []).map((d) => d.name), [deptQ.data]);
  const bosses = users.filter((u) => u.role === "boss" && u.active).length;
  const heads = users.filter((u) => u.role === "head" && u.active).length;
  const onlyAdmins = users.length > 0 && users.every((u) => u.role === "admin");

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <div className="h1">Xodimlar</div>
          <div className="sub">Rahbar va bo'lim boshliqlarini shu yerda qo'shasiz.</div>
        </div>
        <div className="row">
          {!loading && <span className="muted small nowrap">{bosses} rahbar · {heads} bo'lim boshlig'i</span>}
          <button className="btn primary" onClick={() => setModal({ mode: "add" })}>Xodim qo'shish</button>
        </div>
      </div>

      {error && <div className="err mb">{error}</div>}

      {onlyAdmins && (
        <div className="card mb adm-guide">
          <div className="h2">Boshlash uchun</div>
          <ol>
            <li>Rahbarni qo'shing (rol: Rahbar).</li>
            <li>Har bo'lim uchun bo'lim boshlig'ini qo'shing.</li>
            <li>Sozlamalar bo'limida Claude API kalitini kiriting.</li>
          </ol>
        </div>
      )}

      <div className="card pad-0">
        {loading ? (
          <Empty><Spinner /></Empty>
        ) : users.length === 0 ? (
          <Empty>Hali xodim yo'q</Empty>
        ) : (
          <div className="adm-scroll">
            <table className="table">
              <thead>
                <tr><th>Xodim</th><th>Login</th><th>Rol</th><th>Bo'lim</th><th>Lavozim</th><th>Holat</th><th /></tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id} className={u.active ? "" : "adm-off"}>
                    <td>
                      <div className="row">
                        <Avatar name={u.name} />
                        <span style={{ fontWeight: 600 }}>{u.name}{u.id === user.id && <span className="muted small"> · siz</span>}</span>
                      </div>
                    </td>
                    <td className="mono small">{u.login}</td>
                    <td><span className="pill plain">{ROLE_LABEL[u.role] || u.role}</span></td>
                    <td>{u.department || <span className="muted">—</span>}</td>
                    <td>{u.position || <span className="muted">—</span>}</td>
                    <td>{u.active ? <Pill color="green">Faol</Pill> : <Pill>O'chirilgan</Pill>}</td>
                    <td style={{ textAlign: "right" }}>
                      <button className="btn sm" onClick={() => setModal({ mode: "edit", u })}>Tahrirlash</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {modal && modal.mode === "add" && (
        <UserForm initial={EMPTY} isEdit={false} departments={departments}
          onClose={() => setModal(null)} onSaved={() => { setModal(null); reload(); deptQ.reload(); }} />
      )}
      {modal && modal.mode === "edit" && (
        <UserForm
          initial={{ id: modal.u.id, name: modal.u.name || "", login: modal.u.login || "", password: "", role: modal.u.role,
            department: modal.u.department || "", position: modal.u.position || "", active: !!modal.u.active }}
          isEdit isSelf={modal.u.id === user.id} departments={departments}
          onClose={() => setModal(null)} onSaved={() => { setModal(null); reload(); deptQ.reload(); }} />
      )}
    </div>
  );
}
