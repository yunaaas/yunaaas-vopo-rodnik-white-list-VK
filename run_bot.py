"""Точка входа VK-бота. Запуск: python run_bot.py"""
import asyncio
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # чтобы эмодзи не падали на cp1251
except Exception:
    pass

from vkbottle.exception_factory import VKAPIError

import config
from bot_common import bot, db
import bot_handlers  # noqa: F401  — импорт регистрирует все обработчики
import bot_notify


SCOPE_HINT = """
❌ ВК не даёт боту слушать сообщения (ошибка доступа 15).
Код бота исправен — у токена не хватает прав на Long Poll.

ГЛАВНОЕ: пересоздай ключ доступа, отметив ОБЕ галки:
   ✅ «Сообщения сообщества»
   ✅ «Управление»   ← без неё getLongPollServer падает с ошибкой 15
(Настройки → Работа с API → Ключи доступа → Создать ключ.)
Новый ключ впиши в .env → VK_TOKEN.

Заодно проверь:
- Настройки → Сообщения → «Сообщения сообщества» = ВКЛЮЧЕНЫ;
- Настройки → Сообщения → Настройки для бота → «Возможности ботов» = ВКЛ;
- Работа с API → Long Poll API → ВКЛ, версия 5.199,
  «Типы событий» → «Входящие сообщения» = ВКЛ.
"""


async def main():
    await db.init_db()

    if not config.VK_TOKEN or config.VK_TOKEN == "dummy":
        print("❌ Не задан VK_TOKEN в .env — впиши ключ доступа сообщества.")
        return

    if bot_notify.enabled():
        asyncio.create_task(bot_notify.digest_worker())
        print(f"🔔 Дайджест записей админу — раз в {config.DIGEST_INTERVAL} сек.")

    print("✅ VK-бот запущен. Ожидаю сообщения… (Ctrl+C — выход)")
    try:
        await bot.run_polling()
    except VKAPIError as e:
        if getattr(e, "code", None) == 15:
            print(SCOPE_HINT)
        else:
            print(f"❌ Ошибка ВК API {getattr(e, 'code', '?')}: {getattr(e, 'description', e)}")


if __name__ == "__main__":
    asyncio.run(main())
