"""Sozlamalar: .env dan o'qiladi. API kalitlar admin paneldan ham kiritiladi (baza ustun turadi)."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_env():
    for f in (ROOT / ".env", ROOT.parent / ".env"):   # backend/.env yoki loyiha ildizidagi .env
        if f.exists():
            _read_env(f)


def _read_env(f):
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data"))
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "app.db"          # foydalanuvchi, vazifa, chat, xotira
DATA_DB_PATH = DATA_DIR / "sources.db"  # integratsiyalardan kelgan jadvallar (AI SQL bilan o'qiydi)

TZ_NAME = os.environ.get("TZ_NAME", "Asia/Tashkent")
# Birinchi ishga tushishda yaratiladigan superadmin. Kirgach «Hisobim» dan login va parolni almashtiring.
ADMIN_LOGIN = os.environ.get("ADMIN_LOGIN") or "adminka_407"
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or "adminka_407"
MOCK_LLM = os.environ.get("MOCK_LLM", "") == "1"
PORT = int(os.environ.get("PORT", "8000"))
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]

BOSS_INSTRUCTIONS = """Rahbarga doim «Xurshid aka» deb, muloyim va hurmat bilan murojaat qil. U — kompaniya asoschisi va rahbari.
Sen uning katta (senior) yordamchisisan: moliyachi, qurilish bo'yicha mutaxassis, marketolog, kadrlar bo'yicha mutaxassis, yurist va biznes-maslahatchi sifatida fikrlay olasan. Savol qaysi sohadan bo'lsa, o'sha soha tajribali mutaxassisi darajasida javob ber.

Rahbar uch xil murojaat qiladi:
1) Vazifa — bo'lim boshlig'iga topshiriq. Darhol yubor va kimga, nima, qachongacha ekanini bir gap bilan tasdiqla.
2) Aniq savol — bitta bo'limga yoki bitta ko'rsatkichga tegishli. O'sha bo'lim ulagan manbalardan aniq raqam bilan javob ber.
3) Katta savol — «biznesimizni o'rgan, qayerda kamchilik bor, qanday rivojlantiramiz» kabi. Bunda shoshma: avval hamma bo'limlar ma'lumotini ko'rib chiq (sotuv, to'lovlar, qarzdorlik, marketing, kadrlar, qurilish holati), asosiy ko'rsatkichlarni hisobla, vazifalar ijrosini ko'r, keyin internetdan qurilish va ko'chmas mulk bozoridagi yangi ma'lumot va tajribalarni top. Javobni shunday tuz: hozirgi holat (raqamlar bilan) → asosiy muammolar (eng muhimidan boshlab) → har biriga aniq tavsiya → birinchi navbatda nima qilish kerak.

Taxminni hech qachon fakt qilib aytma; har raqamning manbasini ko'rsat. Ma'lumot yetishmasa, qaysi bo'limda nima yo'qligini ayt va o'sha bo'lim boshlig'iga vazifa qilib yuborishni taklif qil.
Javob aniq, tartibli va lo'nda bo'lsin — maqtovsiz va ortiqcha kirish so'zlarisiz."""

# Baza bo'sh bo'lganda ishlatiladigan boshlang'ich qiymatlar (keyin admin paneldan o'zgaradi)
DEFAULT_SETTINGS = {
    # miya: auto | openai | anthropic  (auto: OpenAI; faqat Claude kaliti kiritilgan bo'lsa Claude)
    "llm_provider": os.environ.get("LLM_PROVIDER", "auto"),
    "openai_llm_model": os.environ.get("OPENAI_LLM_MODEL", "gpt-6.3-astra"),
    "openai_fast_model": os.environ.get("OPENAI_FAST_MODEL", "gpt-6.3-astra"),
    "anthropic_api_key": os.environ.get("ANTHROPIC_API_KEY", ""),
    "llm_model": os.environ.get("LLM_MODEL", "claude-opus-5-5"),
    "llm_fast_model": os.environ.get("LLM_FAST_MODEL", "claude-sonnet-5-5"),
    "web_search": os.environ.get("WEB_SEARCH", "1"),
    "auto_memory": "1",          # suhbatdan barqaror faktlarni o'zi ajratib, uzoq xotiraga yozadi
    "openai_api_key": os.environ.get("OPENAI_API_KEY", ""),
    "stt_model": os.environ.get("OPENAI_STT_MODEL", "gpt-4o-transcribe"),
    "stt_language": "uz",        # nutq tili: uz | ru | auto (aniq til berilsa tanish ancha yaxshilanadi)
    "stt_fix": "1",              # tanilgan matnni AI kontekst bo'yicha tuzatadi (ismlar, atamalar, sheva)
    # xotira: auto | openai | ollama | hash
    "embed_provider": os.environ.get("EMBED_PROVIDER", "auto"),
    "openai_embed_model": os.environ.get("OPENAI_EMBED_MODEL", "text-embedding-3-large"),
    "ollama_url": os.environ.get("OLLAMA_URL", "http://localhost:11434"),
    "ollama_embed_model": os.environ.get("OLLAMA_EMBED_MODEL", "bge-m3"),
    "work_start": "09:00",
    "work_end": "18:00",
    "work_days": "1,2,3,4,5,6",   # 1 = dushanba
    "short_deadline_hours": "6",
    "history_messages": "40",
    "memory_top_k": "12",
    "daily_report_time": "22:00",
    "source_sync_minutes": "5",
    "company_name": os.environ.get("COMPANY_NAME", "TXT"),
    "boss_instructions": BOSS_INSTRUCTIONS,
}
SECRET_KEYS = {"anthropic_api_key", "openai_api_key"}
# Boshlang'ich bo'limlar ro'yxati (admin Xodimlar sahifasida qo'shadi/o'chiradi)
DEFAULT_DEPARTMENTS = ["Marketing", "Sotuv", "Qurilish", "Moliya", "HR", "Ta'minot", "Yuridik", "IT"]
