"""Проверка токена и настроек Long Poll. Запуск: python diag_vk.py

Показывает, что именно не так, БЕЗ запуска бота:
  • валиден ли токен и это ли группа;
  • есть ли право «Управление» (нужно для Long Poll);
  • включён ли Long Poll и событие «Входящие сообщения».
"""
import asyncio
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # чтобы эмодзи не падали на cp1251
except Exception:
    pass

import config
from vkbottle import API
from vkbottle.exception_factory import VKAPIError

api = API(token=config.VK_TOKEN)


async def req(method, **params):
    try:
        return "OK", await api.request(method, params)
    except VKAPIError as e:
        return "ERR", e
    except Exception as e:  # noqa: BLE001
        return "ERR", e


async def main():
    if not config.VK_TOKEN or config.VK_TOKEN == "dummy":
        print("❌ VK_TOKEN не задан в .env")
        return

    print("Проверяю токен…\n")

    st, r = await req("groups.getById")
    if st != "OK":
        print(f"❌ Токен нерабочий или это не ключ сообщества: {r}")
        await api.http_client.close()
        return
    resp = r.get("response", r)
    groups = resp.get("groups") if isinstance(resp, dict) else resp
    g = groups[0]
    gid = g["id"]
    print(f"✅ Токен рабочий. Сообщество: «{g.get('name')}» (id {gid}, тип {g.get('type')})")
    if g.get("type") != "group":
        print("   ⚠️ Это НЕ группа. Боты и сообщения работают только в группе, не в публичной странице.")

    st, r = await req("groups.getLongPollSettings", group_id=gid)
    if st != "OK":
        code = getattr(r, "code", None)
        if code == 15:
            print("\n❌ Нет права «Управление» у токена (ошибка 15).")
            print("   → Пересоздай ключ, отметив ✅ «Сообщения сообщества» И ✅ «Управление».")
        else:
            print(f"\n❌ getLongPollSettings: {r}")
        await api.http_client.close()
        return

    settings = r.get("response", r)
    is_enabled = settings.get("is_enabled")
    events = settings.get("events", {})
    msg_new = events.get("message_new")
    print(f"✅ Право «Управление» есть.")
    print(f"{'✅' if is_enabled else '❌'} Long Poll включён: {bool(is_enabled)}")
    print(f"{'✅' if msg_new else '❌'} Событие «Входящие сообщения» (message_new): {bool(msg_new)}")

    st, r = await req("groups.getLongPollServer", group_id=gid)
    print(f"{'✅' if st == 'OK' else '❌'} getLongPollServer: {'сервер получен' if st == 'OK' else r}")

    # Права на вложения (для графиков результатов) — без отправки сообщений
    photo_ok = doc_ok = True
    if config.ADMIN_VK_IDS:
        admin = next(iter(config.ADMIN_VK_IDS))
        ps, pr = await req("photos.getMessagesUploadServer", peer_id=admin)
        photo_ok = ps == "OK"
        print(f"{'✅' if photo_ok else '❌'} Право «Фотографии» (график как фото): "
              f"{'есть' if photo_ok else pr}")
        ds, dr = await req("docs.getMessagesUploadServer", type="doc", peer_id=admin)
        doc_ok = ds == "OK"
        print(f"{'✅' if doc_ok else '❌'} Право «Документы» (файлы/график как документ): "
              f"{'есть' if doc_ok else dr}")

    ok = st == "OK" and is_enabled and msg_new
    print("\n" + ("🎉 ВСЁ ГОТОВО — можно запускать python run_bot.py"
                  if ok else "⬆️ Исправь пункты с ❌ выше и запусти проверку снова."))
    await api.http_client.close()


if __name__ == "__main__":
    asyncio.run(main())
