import os
from dotenv import load_dotenv

load_dotenv()

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin123")
DB_PATH = os.getenv("DB_PATH", "events.db")

# ── VK-бот ───────────────────────────────────────────────────────────────────
# Токен сообщества ВК (Управление → Работа с API → Ключи доступа)
VK_TOKEN = os.getenv("VK_TOKEN", "")

# ID администраторов через запятую, напр.: ADMIN_VK_IDS=123456,789012
_admin_raw = os.getenv("ADMIN_VK_IDS", "")
ADMIN_VK_IDS = {
    int(x) for x in _admin_raw.replace(" ", "").split(",")
    if x.strip().lstrip("-").isdigit()
}

# Дайджест записей админу: раз в N секунд одна сводка (0 — выключить).
# Защищает от flood control при массовых одновременных записях.
DIGEST_INTERVAL = int(os.getenv("DIGEST_INTERVAL", "60"))
