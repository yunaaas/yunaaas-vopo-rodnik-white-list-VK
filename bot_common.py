"""Общий модуль VK-бота: инстанс бота, БД, правила и хелперы."""
from vkbottle.bot import Bot, Message
from vkbottle.dispatch.rules.base import ABCRule

import config
from database import EventDatabase

bot = Bot(token=config.VK_TOKEN)
db = EventDatabase(config.DB_PATH)


def is_admin(user_id: int) -> bool:
    return user_id in config.ADMIN_VK_IDS


class CmdRule(ABCRule[Message]):
    """Срабатывает, когда payload нажатой кнопки содержит {"cmd": <cmd>}."""

    def __init__(self, cmd: str):
        self.cmd = cmd

    async def check(self, message: Message):
        payload = message.get_payload_json() or {}
        if isinstance(payload, dict) and payload.get("cmd") == self.cmd:
            return {"payload": payload}
        return False


class TextIn(ABCRule[Message]):
    """Срабатывает на введённый текст-команду (регистр и «/» не важны)."""

    def __init__(self, words: set):
        self.words = words

    async def check(self, message: Message):
        text = (message.text or "").strip().lower().lstrip("/")
        return text in self.words


async def clear_state(peer_id: int):
    """Безопасно сбросить состояние диалога, если оно было."""
    try:
        await bot.state_dispenser.delete(peer_id)
    except Exception:
        pass


async def fetch_vk_name(user_id: int) -> str:
    """Имя пользователя из ВК в формате «Фамилия Имя». Пустая строка, если не вышло."""
    try:
        users = await bot.api.users.get(user_ids=[user_id])
        u = users[0]
        return f"{u.last_name} {u.first_name}".strip()
    except Exception:
        return ""
