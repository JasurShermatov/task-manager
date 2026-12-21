"""Demo ma'lumot: python -m app.seed_demo  (rahbar + 10 bo'lim boshlig'i, namunaviy vazifalar). Parollar: 1234"""
import random
from datetime import timedelta

from . import auth, clock, db, tasks

HEADS = [("Jasur Shermatov", "Marketing"), ("Parvina Karimova", "Sotuv"), ("Bobur Aliyev", "Qurilish"),
         ("Dilnoza Yusupova", "HR"), ("Sardor Rahimov", "Moliya"), ("Aziz Tursunov", "Ta'minot"),
         ("Nodira Ismoilova", "Yuridik"), ("Otabek Qodirov", "IT"), ("Shahzod Ergashev", "Loyihalash"),
         ("Malika Sobirova", "Sifat nazorati")]
SAMPLES = ["Bugungi sotuvlar soni obyektlar kesimida", "Haftalik hisobotni yuboring", "Shartnomalar holati qanday",
           "Byudjet ijrosi bo'yicha ma'lumot", "Yangi xodimlar ro'yxati", "Obyektdagi ishlar foizi",
           "Qarzdorlik bo'yicha qisqa ma'lumot", "Kelasi hafta rejasi"]


def main():
    db.init(); auth.ensure_admin()
    if db.one("SELECT id FROM users WHERE role='boss'"):
        print("Demo allaqachon bor"); return
    boss = db.run("INSERT INTO users(name,login,pass_hash,role,position,created_at) VALUES(?,?,?,?,?,?)",
                  ("Xurshid aka", "boss", auth.hash_password("1234"), "boss", "Rahbar", db.now()))
    ids = []
    for i, (n, d) in enumerate(HEADS, 1):
        ids.append(db.run("INSERT INTO users(name,login,pass_hash,role,department,position,created_at) VALUES(?,?,?,?,?,?,?)",
                          (n, f"user{i}", auth.hash_password("1234"), "head", d, d + " bo'limi boshlig'i", db.now())))
    random.seed(7)
    now = clock.local_now()
    for uid in ids:
        for k in range(random.randint(6, 12)):
            created = now - timedelta(days=random.randint(0, 19), hours=random.randint(0, 6))
            dl = created + timedelta(hours=random.choice([6, 9, 24]))
            st = random.choices(["done", "late", "overdue", "incomplete", "open"], [58, 12, 12, 8, 10])[0]
            if st == "open":
                created, dl = now - timedelta(hours=1), now + timedelta(hours=random.randint(2, 6))
            if st in ("overdue", "incomplete") and dl > now:
                dl = now - timedelta(hours=2)
            ans = None if st in ("overdue", "open") else created + timedelta(hours=random.randint(1, 5))
            if st == "late":
                ans = dl + timedelta(hours=random.randint(1, 20))
            title = random.choice(SAMPLES)
            tid = db.run("INSERT INTO tasks(title,description,creator_id,assignee_id,created_at,deadline_at,status,answered_at,"
                         "answer_text,ai_complete,ai_comment) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                         (title, title, boss, uid, clock.to_utc_str(created), clock.to_utc_str(dl), st,
                          clock.to_utc_str(ans) if ans else None,
                          None if not ans else ("Tayyor, hisobot biriktirildi." if st != "incomplete" else "Qilyapmiz."),
                          None if not ans else int(st != "incomplete"),
                          None if not ans else ("Javob vazifaga mos." if st != "incomplete" else "Aniq natija berilmagan.")))
            tasks.event(tid, boss, "created", "demo")
    print("Demo tayyor. Kirish: boss/1234, user1..user10/1234, admin/" + "(.env dagi parol)")


if __name__ == "__main__":
    main()
