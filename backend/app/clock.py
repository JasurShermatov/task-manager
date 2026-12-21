"""Ish vaqti bo'yicha muddat hisoblash (Asia/Tashkent). Bazada hamma vaqt UTC."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, db


def tz():
    return ZoneInfo(config.TZ_NAME)


def local_now() -> datetime:
    return datetime.now(tz())


def _hm(s, default):
    try:
        h, m = s.split(":")
        return int(h), int(m)
    except Exception:
        return default


def _cfg():
    start = _hm(db.setting("work_start"), (9, 0))
    end = _hm(db.setting("work_end"), (18, 0))
    try:
        days = {int(x) for x in db.setting("work_days").split(",") if x.strip()}
    except Exception:
        days = {1, 2, 3, 4, 5, 6}
    if not days:
        days = {1, 2, 3, 4, 5, 6}
    if end <= start:
        start, end = (9, 0), (18, 0)
    return start, end, days


def _bounds(d: datetime, start, end):
    return (d.replace(hour=start[0], minute=start[1], second=0, microsecond=0),
            d.replace(hour=end[0], minute=end[1], second=0, microsecond=0))


def _next_work_start(d: datetime, start, end, days) -> datetime:
    """d dan boshlab eng yaqin ish vaqti lahzasi (d ish vaqtida bo'lsa o'zi)."""
    for _ in range(15):
        s, e = _bounds(d, start, end)
        if d.isoweekday() in days:
            if d < s:
                return s
            if d < e:
                return d
        d = (d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return d


def add_work_hours(frm: datetime, hours: float) -> datetime:
    start, end, days = _cfg()
    cur = _next_work_start(frm.astimezone(tz()), start, end, days)
    left = timedelta(hours=max(hours, 0.01))
    for _ in range(400):
        _, e = _bounds(cur, start, end)
        if cur + left <= e:
            return cur + left
        left -= (e - cur)
        cur = _next_work_start(e, start, end, days)
    return cur


def end_of_work_day(frm: datetime) -> datetime:
    start, end, days = _cfg()
    cur = _next_work_start(frm.astimezone(tz()), start, end, days)
    return _bounds(cur, start, end)[1]


def to_utc_str(d: datetime) -> str:
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_local(ts: str) -> str:
    if not ts:
        return ""
    return db.parse(ts).astimezone(tz()).strftime("%d.%m.%Y %H:%M")


def parse_local(s: str):
    """'2026-12-22 12:00' yoki ISO -> aware datetime (mahalliy vaqt deb olinadi)."""
    s = (s or "").strip().replace("T", " ").replace("Z", "")
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d.%m.%Y %H:%M", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s[:19], f)
            if f == "%Y-%m-%d":
                _, end, _ = _cfg()
                d = d.replace(hour=end[0], minute=end[1])
            return d.replace(tzinfo=tz())
        except ValueError:
            continue
    return None


def period_range(period: str):
    """today | week | month | all | 'YYYY-MM' -> (utc_from, utc_to, label)"""
    n = local_now()
    period = (period or "month").strip()
    if period == "today":
        a = n.replace(hour=0, minute=0, second=0, microsecond=0); b = a + timedelta(days=1); label = "bugun"
    elif period == "week":
        a = (n - timedelta(days=n.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        b = a + timedelta(days=7); label = "shu hafta"
    elif period == "all":
        return "0000", "9999", "hamma vaqt"
    else:
        y, m = n.year, n.month
        if len(period) == 7 and period[4] == "-":
            try:
                y, m = int(period[:4]), int(period[5:7])
            except ValueError:
                pass
        a = datetime(y, m, 1, tzinfo=tz())
        b = datetime(y + (m == 12), (m % 12) + 1, 1, tzinfo=tz())
        label = f"{y}-{m:02d}"
    return to_utc_str(a), to_utc_str(b), label
