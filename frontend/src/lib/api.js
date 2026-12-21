// Backend bilan aloqa. Token localStorage'da; 401 bo'lsa avtomatik chiqadi.
const BASE = process.env.NEXT_PUBLIC_API_URL || "";
const KEY = "tm_token";

export function getToken() {
  if (typeof window === "undefined") return "";
  try { return window.localStorage.getItem(KEY) || ""; } catch { return ""; }
}
export function setToken(t) {
  try { t ? window.localStorage.setItem(KEY, t) : window.localStorage.removeItem(KEY); } catch {}
}

export async function api(path, { method = "GET", body, form } = {}) {
  const headers = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch(BASE + path, { method, headers, body: payload, cache: "no-store" });
  } catch {
    throw new Error("Server bilan aloqa yo'q");
  }
  let data = null;
  try { data = await res.json(); } catch {}
  if (res.status === 401 && path !== "/api/login") {
    setToken("");
    if (typeof window !== "undefined") window.dispatchEvent(new Event("tm-logout"));
  }
  if (!res.ok) throw new Error((data && data.error) || `Xatolik (${res.status})`);
  return data;
}

export const get = (p) => api(p);
export const post = (p, body) => api(p, { method: "POST", body: body ?? {} });
export const put = (p, body) => api(p, { method: "PUT", body: body ?? {} });
export const del = (p) => api(p, { method: "DELETE" });

// FileList / File[] -> [{id, name, mime}]
export async function uploadFiles(files) {
  const form = new FormData();
  for (const f of files) form.append("file", f, f.name);
  const r = await api("/api/upload", { method: "POST", form });
  return r.files;
}

// <img src> va <a href> uchun (token so'rov parametrida)
export function fileUrl(id) {
  return `${BASE}/api/files/${id}?t=${encodeURIComponent(getToken())}`;
}
