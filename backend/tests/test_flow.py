"""Asosiy oqim sinovi (soxta AI bilan): python tests/test_flow.py"""
import os, shutil, sys, tempfile
d = tempfile.mkdtemp(); os.environ.update(DATA_DIR=d, MOCK_LLM="1", ADMIN_LOGIN="admin", ADMIN_PASSWORD="admin1234")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from starlette.testclient import TestClient
from app import db, tasks
from app.main import app

with TestClient(app) as c:
    def call(method, url, token=None, **kw):
        r = c.request(method, url, headers={"Authorization": f"Bearer {token}"} if token else {}, **kw)
        return r.status_code, r.json()
    s, r = call("POST", "/api/login", json={"login": "admin", "password": "admin1234"}); assert s == 200, r
    adm = r["token"]
    assert call("POST", "/api/login", json={"login": "admin", "password": "x"})[0] == 401
    codes = [call("POST", "/api/login", json={"login": "begona", "password": "x"})[0] for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429, codes   # parol tanlashdan himoya
    for name, lg, role, dep in [("Xurshid aka", "boss", "boss", ""), ("Jasur Shermatov", "jasur", "head", "Marketing"),
                                ("Parvina Karimova", "parvina", "head", "Moliya")]:
        s, r = call("POST", "/api/users", adm, json={"name": name, "login": lg, "password": "1234", "role": role, "department": dep}); assert s == 200, r
    ds = [x["name"] for x in call("GET", "/api/departments", adm)[1]["departments"]]
    assert "Marketing" in ds and "Qurilish" in ds and call("POST", "/api/users", adm, json={"name": "A", "login": "a1", "password": "1234", "role": "head"})[0] == 400
    assert call("POST", "/api/departments", adm, json={"name": "  Sifat   nazorati "})[1]["name"] == "Sifat nazorati"
    assert call("POST", "/api/departments/delete", adm, json={"name": "Marketing"})[0] == 400      # boshlig'i bor
    assert call("POST", "/api/departments/delete", adm, json={"name": "Sifat nazorati"})[0] == 200
    boss = call("POST", "/api/login", json={"login": "boss", "password": "1234"})[1]["token"]
    assert call("GET", "/api/departments", boss)[0] == 403
    jasur = call("POST", "/api/login", json={"login": "jasur", "password": "1234"})[1]["token"]
    parvina = call("POST", "/api/login", json={"login": "parvina", "password": "1234"})[1]["token"]
    # ruxsatlar
    assert call("GET", "/api/settings", boss)[0] == 403 and call("GET", "/api/dashboard", jasur)[0] == 403
    assert call("POST", "/api/tasks", jasur, json={"assignee_id": 3, "title": "x"})[0] == 403
    # 1) rahbar chatda vazifa beradi -> AI ajratib yuboradi
    s, r = call("POST", "/api/chat", boss, json={"text": "Jasur, bugun nechta uy sotildi obyektlar kesimida ayt"}); assert s == 200, r
    assert len(r["message"]["tasks"]) == 1, r
    tid = r["message"]["tasks"][0]["id"]; assert r["message"]["tasks"][0]["assignee"] == "Jasur Shermatov"
    s, r = call("GET", "/api/tasks", jasur); assert [t["id"] for t in r["tasks"]] == [tid]
    assert call("GET", "/api/tasks", parvina)[1]["tasks"] == []
    assert call("POST", f"/api/tasks/{tid}/answer", parvina, json={"text": "men emas"})[0] == 400
    # 2) to'liq bo'lmagan javob -> sariq, rahbarga xabar
    s, r = call("POST", f"/api/tasks/{tid}/answer", jasur, json={"text": "bilmayman"}); assert r["task"]["status"] == "incomplete", r
    assert any("to'liq emas" in m["content"] for m in call("GET", "/api/chat", boss)[1]["messages"])
    # 3) to'liq javob -> yashil
    s, r = call("POST", f"/api/tasks/{tid}/answer", jasur, json={"text": "Jami 100 ta: Do'stlik 60, Navro'z 40"}); assert r["task"]["status"] == "done", r
    # 4) muddat o'tsa -> qizil (javob bermadi)
    s, r = call("POST", "/api/tasks", boss, json={"assignee_id": 4, "title": "Kassa qoldig'i", "deadline_hours": 1}); assert s == 200, r
    t2 = r["task"]["id"]
    db.run("UPDATE tasks SET deadline_at='2020-01-01T00:00:00Z' WHERE id=?", (t2,))
    assert tasks.mark_overdue() == 1 and tasks.mark_overdue() == 0      # idempotent
    s, r = call("GET", "/api/dashboard", boss); assert s == 200
    assert [a["id"] for a in r["alerts"]] == [t2] and r["alerts"][0]["color"] == "red"
    st = {h["name"]: h for h in r["heads"]}
    assert st["Jasur Shermatov"]["done"] == 1 and st["Parvina Karimova"]["overdue"] == 1 and st["Parvina Karimova"]["pct_done"] == 0
    assert any("bajarmadi" in m["content"] for m in call("GET", "/api/chat", boss)[1]["messages"])
    # kech javob -> "late"
    s, r = call("POST", f"/api/tasks/{t2}/answer", parvina, json={"text": "Kassa qoldig'i 1.2 mlrd so'm, hisobot ilovada"}); assert r["task"]["status"] == "late", r
    # 5) profil: o'ziniki ha, boshqaniki yo'q
    assert call("GET", "/api/profile/3", jasur)[0] == 200 and call("GET", "/api/profile/4", jasur)[0] == 403
    assert call("GET", "/api/profile/4", boss)[1]["stats"]["late"] == 1
    # 6) integratsiya: fayl -> jadval; boshqa bo'lim ko'rmaydi
    csvb = "sana,obyekt,summa\n2026-12-01,Do'stlik,100\n2026-12-02,Navro'z,250\n".encode()
    s, r = call("POST", "/api/sources", jasur, data={"kind": "file", "name": "Sotuv"}, files={"file": ("sotuv.csv", csvb, "text/csv")})
    assert s == 200 and r["source"]["status"] == "ok" and r["source"]["rows"] == 2, r
    assert len(call("GET", "/api/sources", jasur)[1]["sources"]) == 1 and call("GET", "/api/sources", parvina)[1]["sources"] == []
    assert call("GET", "/api/sources", boss)[1]["sources"] == [] and len(call("GET", "/api/sources", adm)[1]["sources"]) == 1   # manba shaxsiy
    from app import sources as _src
    # rahbar manbani ro'yxatda ko'rmaydi, lekin uning AI'si o'qiy oladi; boshqa bo'lim boshlig'i o'qiy olmaydi
    _boss = {"id": 2, "role": "boss", "department": ""}
    assert _src.sql_query(_boss, "select count(*) from src1_1")["rows"] == [[2]]
    assert _src.sql_query({"id": 3, "role": "head", "department": "Marketing"}, "select count(*) from src1_1")["rows"] == [[2]]
    assert "error" in _src.sql_query({"id": 4, "role": "head", "department": "Moliya"}, "select count(*) from src1_1")
    assert _src.describe_data(_boss, department="Marketing")["tables"][0]["ulagan"] == "Jasur Shermatov"
    assert "ulamagan" in _src.describe_data(_boss, department="Yuridik")["note"] and "topilmadi" in _src.describe_data(_boss, query="zzz")["note"]
    sid = r["source"]["id"]
    assert call("DELETE", f"/api/sources/{sid}", parvina)[0] == 404
    # 7) chat tarixi, xotira, sozlamalar
    s, r = call("POST", "/api/chat", jasur, json={"text": "Sotuvni oshirish uchun nima qilay?"}); assert s == 200 and r["message"]["content"], r
    s, r = call("PUT", "/api/settings", adm, json={"anthropic_api_key": "sk-ant-api03-sinov-kalit-uzun-qiymat-1234", "work_end": "19:00"}); assert s == 200
    g = call("GET", "/api/settings", adm)[1]
    assert g["settings"]["anthropic_api_key"] == "••••1234" and g["settings"]["work_end"] == "19:00" and g["memory"]["chunks"] > 0
    assert call("PUT", "/api/users/3", adm, json={"active": False})[0] == 200 and call("GET", "/api/me", jasur)[0] == 401
    # 9) bo'lim boshlig'i chatdan topshiradi; guruh; kunlik hisobot
    call("PUT", "/api/users/3", adm, json={"active": True}); jasur = call("POST", "/api/login", json={"login": "jasur", "password": "1234"})[1]["token"]
    s, r = call("POST", "/api/tasks", boss, json={"assignee_id": 3, "title": "Reklama byudjeti", "deadline_hours": 6}); t3 = r["task"]["id"]
    s, r = call("POST", "/api/chat", jasur, json={"text": "Javob: reklama byudjeti dekabrda 120 mln so'm, kanallar kesimida ilovada"}); assert s == 200, r
    assert r["message"]["tasks"] and r["message"]["tasks"][0]["id"] == t3 and r["message"]["tasks"][0]["status"] == "done", r
    assert call("GET", "/api/groups", boss)[1] == {"can_manage": True, "groups": []}
    assert call("POST", "/api/groups", jasur, json={"name": "x"})[0] == 403 and call("POST", "/api/groups", boss, json={"name": " "})[0] == 400
    s, r = call("POST", "/api/groups", boss, json={"name": "Rahbariyat yig'ini"}); assert s == 200, r
    gid = r["group"]["id"]
    assert call("GET", f"/api/groups/{gid}", jasur)[1]["member"] is False and call("POST", f"/api/groups/{gid}", jasur, json={"text": "salom"})[0] == 400
    assert call("GET", "/api/groups", jasur)[1]["groups"] == [] and call("GET", "/api/poll", jasur)[1]["group_member"] is False
    assert call("PUT", f"/api/groups/{gid}/members", jasur, json={"user_ids": [3]})[0] == 403
    s, r = call("PUT", f"/api/groups/{gid}/members", boss, json={"user_ids": [3, 4, 999]}); assert s == 200 and len(r["members"]) == 3, r
    assert all(m["role"] != "admin" for m in r["members"]) and all(u["role"] != "admin" for u in call("GET", "/api/users", boss)[1]["users"])
    s, r = call("POST", f"/api/groups/{gid}", boss, json={"text": "Parvina, qarzdorlik bo'yicha bugungi holatni yozing"}); assert s == 200, r
    g = call("GET", f"/api/groups/{gid}", parvina)[1]
    assert g["member"] and g["group"]["name"] == "Rahbariyat yig'ini" and g["messages"][-1]["role"] == "ai" and g["messages"][-1]["tasks"][0]["assignee"] == "Parvina Karimova", g["messages"][-1]
    t4 = g["messages"][-1]["tasks"][0]["id"]
    s, r = call("POST", f"/api/groups/{gid}", parvina, json={"text": "Qarzdorlik bugun 340 mln so'm, 12 ta mijoz, ro'yxat ilovada"}); assert s == 200
    g = call("GET", f"/api/groups/{gid}", boss)[1]
    assert "qabul qilindi" in g["messages"][-1]["content"] and g["messages"][-1]["tasks"][0]["id"] == t4, g["messages"][-1]
    gl = call("GET", "/api/groups", jasur)[1]["groups"]; assert len(gl) == 1 and gl[0]["members_count"] == 3 and gl[0]["last_text"], gl
    s, r = call("POST", "/api/groups", boss, json={"name": "Vaqtinchalik"}); g2 = r["group"]["id"]
    assert call("PUT", f"/api/groups/{g2}", boss, json={"name": "Sotuv guruhi"})[0] == 200 and len(call("GET", "/api/groups", boss)[1]["groups"]) == 2
    assert call("DELETE", f"/api/groups/{g2}", boss)[0] == 200 and len(call("GET", "/api/groups", boss)[1]["groups"]) == 1
    assert call("GET", "/api/poll", parvina)[1]["group_member"] is True
    s, r = call("POST", "/api/report/daily", boss); assert s == 200 and r["message"]["kind"] == "report" and "Kunlik hisobot" in r["message"]["content"], r
    assert "Parvina Karimova" in r["message"]["content"] and "| Bo'lim boshlig'i |" in r["message"]["content"]
    from app import reports
    db.set_setting("daily_report_time", "00:00"); n0 = len(db.q("SELECT id FROM messages WHERE meta LIKE '%report%'"))
    reports.tick(); reports.tick(); assert len(db.q("SELECT id FROM messages WHERE meta LIKE '%report%'")) == n0 + 1   # kuniga bir marta
    s, r = call("GET", "/api/admin/memory?q=qarzdorlik", adm); assert s == 200 and r["results"] and all(x["kind"] != "msg" for x in r["results"]), r
    assert call("GET", "/api/admin/memory", boss)[0] == 403
    # 8) o'z login/parolini almashtirish
    assert call("PUT", "/api/me", adm, json={"current_password": "x", "password": "yangi1"})[0] == 400
    s, r = call("PUT", "/api/me", adm, json={"current_password": "admin1234", "login": "boshliq", "password": "yangi1"}); assert s == 200 and r["user"]["login"] == "boshliq", r
    assert call("POST", "/api/login", json={"login": "admin", "password": "admin1234"})[0] == 401
    assert call("POST", "/api/login", json={"login": "boshliq", "password": "yangi1"})[0] == 200
    assert call("PUT", "/api/users/1", adm, json={"role": "head"})[0] == 400 and call("PUT", "/api/users/2", adm, json={"login": "boshliq"})[0] == 400
print("HAMMASI O'TDI")
shutil.rmtree(d, ignore_errors=True)
