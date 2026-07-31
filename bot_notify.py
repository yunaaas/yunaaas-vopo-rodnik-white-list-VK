"""Дайджест записей админу: копим события в памяти и раз в интервал шлём сводку.

Так при 300–400 одновременных записях админ получает ≤1 сообщение в интервал,
а не сотни — flood control ВК не срабатывает.
"""
import asyncio
from collections import defaultdict

import config
from bot_common import bot

_buffer = []  # список dict: kind, event, target, name, group


def enabled() -> bool:
    return config.DIGEST_INTERVAL > 0 and bool(config.ADMIN_VK_IDS)


def record(kind: str, event: str, name: str, group: str, target: str = ""):
    """Зафиксировать участие. kind: workshop | vote | open_vote."""
    if not enabled():
        return
    _buffer.append({"kind": kind, "event": event, "target": target,
                    "name": name, "group": group})


def _build(items) -> str:
    ws = [i for i in items if i["kind"] == "workshop"]
    vt = [i for i in items if i["kind"] == "vote"]
    ov = [i for i in items if i["kind"] == "open_vote"]
    lines = [f"📥 Новых записей за период: {len(items)}"]

    if ws:
        lines.append("\n🎨 Мастер-классы:")
        g = defaultdict(list)
        for i in ws:
            g[i["target"] or i["event"]].append(f'{i["name"]} ({i["group"]})')
        for target, names in g.items():
            shown = ", ".join(names[:8])
            more = f" …+{len(names) - 8}" if len(names) > 8 else ""
            lines.append(f"• {target} — {len(names)}: {shown}{more}")

    if vt:
        lines.append("\n🗳 Голосования:")
        g = defaultdict(int)
        for i in vt:
            g[i["event"]] += 1
        for event, n in g.items():
            lines.append(f"• {event}: +{n}")

    if ov:
        lines.append("\n✍️ Опросы:")
        g = defaultdict(int)
        for i in ov:
            g[i["event"]] += 1
        for event, n in g.items():
            lines.append(f"• {event}: +{n}")

    return "\n".join(lines)


async def _flush():
    if not _buffer:
        return
    items = _buffer[:]
    _buffer.clear()
    text = _build(items)[:4000]
    for admin_id in config.ADMIN_VK_IDS:
        try:
            await bot.api.messages.send(peer_id=admin_id, message=text, random_id=0)
        except Exception:
            pass  # один плохой получатель не должен ронять рассылку


async def digest_worker():
    """Фоновая задача: раз в DIGEST_INTERVAL секунд отправляет сводку."""
    while True:
        await asyncio.sleep(config.DIGEST_INTERVAL)
        await _flush()
