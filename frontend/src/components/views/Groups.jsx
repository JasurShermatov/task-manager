"use client";
import { useState } from "react";
import { post, put, del } from "@/lib/api";
import { useApi, Modal, Spinner } from "@/components/ui";
import Group from "@/components/views/Group";

function NameModal({ title, initial = "", action, onClose, onDone }) {
  const [name, setName] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  async function submit(e) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true); setErr("");
    try { onDone(await action(name.trim())); } catch (e2) { setErr(e2.message); setBusy(false); }
  }
  return (
    <Modal title={title} onClose={onClose}>
      <form className="col" onSubmit={submit}>
        <div className="field">
          <label className="label" htmlFor="grp-name">Guruh nomi</label>
          <input id="grp-name" className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus maxLength={80}
                 placeholder="Masalan: Rahbariyat yig'ini" />
        </div>
        {err && <div className="err">{err}</div>}
        <div className="row" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="btn" onClick={onClose}>Bekor qilish</button>
          <button className="btn primary" disabled={busy || !name.trim()}>{busy ? "Saqlanmoqda…" : "Saqlash"}</button>
        </div>
      </form>
    </Modal>
  );
}

export default function Groups({ user }) {
  const { data, loading, error, reload } = useApi("/api/groups", { interval: 8000 });
  const [openId, setOpenId] = useState(0);
  const [creating, setCreating] = useState(false);
  const [renaming, setRenaming] = useState(null);
  const [askDelete, setAskDelete] = useState(0);
  const isBoss = user.role === "boss";

  if (openId) return <Group key={openId} user={user} groupId={openId} onBack={() => { setOpenId(0); reload(); }} />;

  const groups = (data && data.groups) || [];

  async function remove(id) {
    try { await del(`/api/groups/${id}`); } catch {}
    setAskDelete(0); reload();
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="h1">Guruhlar</h1>
          <p className="sub">{isBoss ? "Guruh yarating va unga bo'lim boshliqlarini qo'shing. Guruhda ism bilan murojaat qilsangiz, vazifa bo'lib ketadi."
            : "Rahbar sizni qo'shgan guruhlar. Vazifangizga javobni guruhga yozsangiz ham qabul qilinadi."}</p>
        </div>
        {isBoss && <button className="btn primary" onClick={() => setCreating(true)}>Guruh yaratish</button>}
      </div>

      {error && <div className="err mb">{error}</div>}
      {loading ? <Spinner /> : groups.length === 0 ? (
        <div className="card grp-empty">
          <b>{isBoss ? "Hali guruh yo'q" : "Siz hali hech qaysi guruhga qo'shilmagansiz"}</b>
          <span>{isBoss ? "Birinchi guruhni yarating, keyin ichiga kirib «A'zolar» orqali bo'lim boshliqlarini qo'shing."
            : "Rahbar sizni guruhga qo'shgach, u shu yerda ko'rinadi."}</span>
          {isBoss && <div><button className="btn primary" onClick={() => setCreating(true)}>Guruh yaratish</button></div>}
        </div>
      ) : (
        <ul className="card pad-0 grp-list">
          {groups.map((g) => (
            <li key={g.id}>
              <button className="grp-row" onClick={() => setOpenId(g.id)}>
                <span className="avatar">{g.name.slice(0, 2).toUpperCase()}</span>
                <span className="grow">
                  <span className="grp-row-name">{g.name}</span>
                  <span className="grp-row-last">
                    {g.last_text ? `${g.last_name}: ${g.last_text}` : `${g.members_count} a'zo, hali xabar yo'q`}
                  </span>
                </span>
                <span className="grp-row-meta">
                  {g.last_at || `${g.members_count} a'zo`}
                  {g.unread > 0 && openId !== g.id && <span className="count grp-unread" title="Yangi xabarlar">{g.unread}</span>}
                </span>
              </button>
              {isBoss && (
                <span className="grp-row-actions">
                  {askDelete === g.id ? (
                    <>
                      <button className="btn sm danger" onClick={() => remove(g.id)}>O'chirilsin</button>
                      <button className="btn sm ghost" onClick={() => setAskDelete(0)}>Yo'q</button>
                    </>
                  ) : (
                    <>
                      <button className="btn sm ghost" onClick={() => setRenaming(g)}>Nomini o'zgartirish</button>
                      <button className="btn sm ghost" onClick={() => setAskDelete(g.id)}>O'chirish</button>
                    </>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}

      {creating && (
        <NameModal title="Guruh yaratish" onClose={() => setCreating(false)}
                   action={(name) => post("/api/groups", { name })}
                   onDone={(r) => { setCreating(false); reload(); setOpenId(r.group.id); }} />
      )}
      {renaming && (
        <NameModal title="Guruh nomini o'zgartirish" initial={renaming.name} onClose={() => setRenaming(null)}
                   action={(name) => put(`/api/groups/${renaming.id}`, { name })}
                   onDone={() => { setRenaming(null); reload(); }} />
      )}
    </div>
  );
}
