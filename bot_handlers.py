"""Обработчики VK-бота.

Порядок регистрации важен (vkbottle берёт первый подходящий обработчик):
  1) команды-кнопки (CmdRule)  — чтобы нажатие кнопки всегда перебивало ввод текста;
  2) обработчики состояний (FSM) — ловят свободный текст внутри диалога;
  3) фолбэк — на всё остальное (первое сообщение, случайный текст).
"""
import asyncio
import csv
import io
from collections import Counter, defaultdict

from vkbottle.bot import Message

import bot_keyboards as kb
import bot_tables
import bot_notify
import bot_charts
from bot_common import bot, db, is_admin, clear_state, fetch_vk_name, CmdRule, TextIn
from bot_states import Reg, OpenVote, AdminCreate, AdminUpload, EditUser

ICON = {"vote": "🗳", "open_vote": "✍️", "workshop": "🎨"}
SEP = "━━━━━━━━━━━━━━━"
MSG_LIMIT = 4000  # безопасный предел ниже лимита ВК (~4096)


# ── Хелперы ──────────────────────────────────────────────────────────────────

async def ensure_user(message: Message):
    """Вернуть профиль пользователя; если его нет — запустить онбординг и вернуть None."""
    user = await db.get_user(message.from_id)
    if user:
        return user
    name = await fetch_vk_name(message.from_id)
    if name:
        await bot.state_dispenser.set(message.peer_id, Reg.GROUP, name=name)
        await message.answer(
            f"Здравствуйте, {name}! 👋\n"
            "Это бот смены «Искатель» педотряда «Родник».\n\n"
            "Укажите, пожалуйста, номер вашего отряда (только цифры):",
            keyboard=kb.cancel(),
        )
    else:
        await bot.state_dispenser.set(message.peer_id, Reg.NAME)
        await message.answer(
            "Здравствуйте! 👋\n"
            "Это бот смены «Искатель» педотряда «Родник».\n\n"
            "Как вас зовут? Напишите, пожалуйста, фамилию и имя:",
            keyboard=kb.cancel(),
        )
    return None


async def send_menu(message: Message, user=None):
    await clear_state(message.peer_id)
    await message.answer(
        "📋 Главное меню\nВыберите раздел:",
        keyboard=kb.main_menu(is_admin(message.from_id)),
    )


async def answer_with_suggestions(message: Message, success_text: str):
    """Подтверждение + предложение других событий (одним сообщением)."""
    remaining = await db.get_unparticipated_events(message.from_id)
    if remaining:
        names = "\n".join(f'{ICON.get(ev["event_type"], "📌")} {ev["event_name"]}'
                          for ev in remaining[:10])
        text = f"{success_text}\n\n✨ Примите участие ещё в этих блоках:\n{names}"
        await message.answer(text[:4096], keyboard=kb.events_list(remaining))
    else:
        text = f"{success_text}\n\n🎉 Вы приняли участие во всех образовательных блоках смены!"
        await message.answer(text[:4096], keyboard=kb.main_menu(is_admin(message.from_id)))


def _get_doc(message: Message):
    """Достать прикреплённый документ (.xlsx/.csv) из сообщения."""
    for att in (message.attachments or []):
        if getattr(att, "doc", None):
            return att.doc
    return None


async def send_csv(message: Message, filename: str, header, rows, keyboard=None) -> bool:
    """Собрать CSV (с BOM для Excel) и отправить документом. False — если не вышло."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    data = ("﻿" + buf.getvalue()).encode("utf-8")
    try:
        from vkbottle import DocMessagesUploader
        uploader = DocMessagesUploader(bot.api)
        doc = await uploader.upload(file_source=data, peer_id=message.peer_id, title=filename)
        await message.answer("📄 Готово:", attachment=doc, keyboard=keyboard or kb.admin_menu())
        return True
    except Exception:
        return False


async def send_image(message: Message, png: bytes, caption: str, keyboard) -> bool:
    """Отправить картинку: сначала как фото, при отказе — как документ. False — не вышло."""
    from vkbottle import PhotoMessageUploader, DocMessagesUploader
    try:  # как фото (нужно право «Фотографии»)
        photo = await PhotoMessageUploader(bot.api).upload(file_source=png, peer_id=message.peer_id)
        await message.answer(caption[:4096], attachment=photo, keyboard=keyboard)
        return True
    except Exception:
        pass
    try:  # как документ-картинку (нужно право «Документы»)
        doc = await DocMessagesUploader(bot.api).upload(
            file_source=png, peer_id=message.peer_id, title="результаты.png")
        await message.answer(caption[:4096], attachment=doc, keyboard=keyboard)
        return True
    except Exception:
        return False


def _split_lines(lines, limit=MSG_LIMIT):
    """Разбить строки на группы, чтобы каждое сообщение было ≤ limit символов."""
    chunks, cur, cur_len = [], [], 0
    for ln in lines:
        add = len(ln) + 1
        if cur and cur_len + add > limit:
            chunks.append(cur)
            cur, cur_len = [], 0
        cur.append(ln)
        cur_len += add
    if cur:
        chunks.append(cur)
    return chunks or [[]]


async def send_blocks(message: Message, blocks, final_keyboard, note=None):
    """Отправить несколько сообщений по очереди (с паузой — защита от flood control).
    Клавиатура вешается на последнее сообщение (или на note, если он задан)."""
    if not blocks:
        blocks = ["(пусто)"]
    for i, b in enumerate(blocks):
        last = i == len(blocks) - 1
        if last and note is None:
            await message.answer(b[:4096], keyboard=final_keyboard)
        else:
            await message.answer(b[:4096])
            await asyncio.sleep(0.35)
    if note is not None:
        await message.answer(note, keyboard=final_keyboard)


def open_vote_report(title: str, answers) -> list:
    """Текст-отчёт по свободным ответам: самый популярный + топ по частоте."""
    counter, sample = Counter(), {}
    for a in answers:
        key = " ".join((a or "").split()).lower()
        if not key:
            continue
        counter[key] += 1
        sample.setdefault(key, " ".join(a.split()))
    total = sum(counter.values())
    lines = [f"📝 {title.upper()}", f"Всего ответов: {total}", ""]
    if not counter:
        lines.append("Пока нет ответов.")
        return lines
    top_key, top_n = counter.most_common(1)[0]
    if top_n > 1:
        lines += ["🏆 САМЫЙ ПОПУЛЯРНЫЙ ОТВЕТ:", f'«{sample[top_key]}» — {top_n} раз', ""]
    else:
        lines += ["ℹ️ Ответы почти не повторяются. По частоте:", ""]
    lines.append("Топ ответов:")
    for i, (k, n) in enumerate(counter.most_common(20), 1):
        lines.append(f'{i}. «{sample[k]}» — {n}')
    return lines


# ══════════════════════════════════════════════════════════════════════════════
# 1. КОМАНДЫ-КНОПКИ
# ══════════════════════════════════════════════════════════════════════════════

@bot.on.message(TextIn({"reset", "сброс", "ресет"}))
async def h_reset(message: Message):
    """Аварийный сброс: снять любое застрявшее состояние диалога."""
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    await message.answer("🔄 Готово, всё сброшено.")
    await send_menu(message, user)


@bot.on.message(TextIn({"start", "старт", "начать", "menu", "меню"}))
async def h_start(message: Message):
    """Вызов главного меню командой."""
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    await send_menu(message, user)


@bot.on.message(CmdRule("menu"))
async def h_menu(message: Message, payload=None):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    await send_menu(message, user)


@bot.on.message(CmdRule("events"))
async def h_events(message: Message, payload=None):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    events = await db.get_all_events()
    if not events:
        await message.answer("Пока блоков нет — загляните позже 🙂", keyboard=kb.back_menu())
        return
    lines = ["📚 Образовательные блоки смены:\n"]
    for ev in events:
        lines.append(f'{ICON.get(ev["event_type"], "📌")} {ev["event_name"]}')
    lines.append("\n🔒 Голосования и опросы — анонимные.\nВыберите блок кнопкой ниже 👇")
    await message.answer("\n".join(lines), keyboard=kb.events_list(events))


@bot.on.message(CmdRule("open_event"))
async def h_open_event(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid = payload["id"]
    ev = await db.get_event_by_id(eid)
    if not ev:
        await message.answer("Событие не найдено 🤔", keyboard=kb.back_menu())
        return

    et = ev["event_type"]
    if et in ("vote", "open_vote"):
        done = await db.has_user_voted_vk(eid, message.from_id)
    else:
        done = await db.is_registered_for_event_vk(eid, message.from_id)

    header = f'{ev["event_name"]}\n\n{ev["event_description"]}'
    if done:
        await message.answer(header + "\n\n✅ Вы уже приняли участие в этом блоке.",
                             keyboard=kb.back_menu())
        return

    if et == "vote":
        opts = await db.get_event_options(eid)
        await message.answer(header + "\n\n🔒 Голосование анонимное.\nВыберите вариант:",
                             keyboard=kb.vote_options(eid, opts))
    elif et == "open_vote":
        await bot.state_dispenser.set(message.peer_id, OpenVote.ANSWER, event_id=eid)
        await message.answer(header + "\n\n🔒 Ответ анонимный.\n✍️ Напишите свой ответ одним сообщением:",
                             keyboard=kb.cancel())
    elif et == "workshop":
        wss = await db.get_workshops_with_slots(eid)
        await message.answer(header + "\n\nВыберите мастер-класс:", keyboard=kb.workshops(eid, wss))


@bot.on.message(CmdRule("vote"))
async def h_vote(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid, oid = payload["eid"], payload["oid"]
    if await db.has_user_voted_vk(eid, message.from_id):
        await message.answer("Вы уже голосовали в этом событии 🙂", keyboard=kb.back_menu())
        return
    await db.add_vote_response_vk(eid, message.from_id, user["name"], user["group_number"], oid)
    ev = await db.get_event_by_id(eid)
    bot_notify.record("vote", ev["event_name"] if ev else "", user["name"], user["group_number"])
    await answer_with_suggestions(message, "✅ Ваш голос принят анонимно. Спасибо за участие!")


@bot.on.message(CmdRule("reg"))
async def h_reg(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid, wid = payload["eid"], payload["wid"]
    if await db.is_registered_for_event_vk(eid, message.from_id):
        await message.answer("Вы уже записаны на мастер-класс в этом событии 🙂", keyboard=kb.back_menu())
        return
    ok = await db.register_for_workshop_vk(wid, message.from_id, user["name"], user["group_number"])
    if not ok:
        wss = await db.get_workshops_with_slots(eid)
        await message.answer("К сожалению, свободных мест не осталось 😔 Выберите другой:",
                             keyboard=kb.workshops(eid, wss))
        return
    ws = await db.get_workshop(wid)
    bot_notify.record("workshop", ws["event_name"] if ws else "", user["name"],
                      user["group_number"], target=ws["workshop_name"] if ws else "")
    await answer_with_suggestions(message, "✅ Вы записаны на мастер-класс! 🎉")


@bot.on.message(CmdRule("ws_info"))
async def h_ws_info(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid, wid = payload["eid"], payload["wid"]
    w = await db.get_workshop(wid)
    if not w:
        await message.answer("Мастер-класс не найден 🤔", keyboard=kb.back_menu())
        return
    avail = w["max_participants"] - w["current_participants"]
    already = await db.is_registered_for_event_vk(eid, message.from_id)

    lines = [f'🎨 {w["workshop_name"]}']
    if w["workshop_description"]:
        lines += ["", w["workshop_description"]]
    lines += ["", f'👤 Ведущий: {w["instructor"]}',
              f'🎟 Свободно мест: {max(avail, 0)}/{w["max_participants"]}']

    if already:
        lines.append("\n✅ Вы уже записаны на мастер-класс в этом событии.")
        can = False
    elif avail <= 0:
        lines.append("\n😔 Свободных мест не осталось.")
        can = False
    else:
        can = True

    await message.answer("\n".join(lines), keyboard=kb.workshop_detail(eid, wid, can))


@bot.on.message(CmdRule("my"))
async def h_my(message: Message, payload=None):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    regs = await db.get_user_registrations_vk(message.from_id)
    if not regs:
        await message.answer("Вы пока не записаны ни на один мастер-класс. Загляните в «События» 🎨",
                             keyboard=kb.back_menu())
        return
    lines = ["🎯 Ваши мастер-классы:\n"]
    for r in regs:
        block = f'🎨 {r["workshop_name"]} — {r["event_name"]}\n   👤 Ведущий: {r["instructor"]}'
        if r["workshop_description"]:
            block += f'\n   📝 {r["workshop_description"]}'
        lines.append(block)
    await message.answer("\n".join(lines)[:4000], keyboard=kb.back_menu())


# ── Пагинация списков ─────────────────────────────────────────────────────────

@bot.on.message(CmdRule("pg_events"))
async def h_pg_events(message: Message, payload):
    await clear_state(message.peer_id)
    pick = payload.get("pick", "open_event")
    page = payload.get("page", 0)
    if pick in ("adm_res_pick", "adm_del_pick"):
        if not is_admin(message.from_id):
            return
    else:
        user = await ensure_user(message)
        if user is None:
            return
    events = await db.get_all_events()
    if not events:
        await message.answer("Пусто.", keyboard=kb.back_menu())
        return
    tp = kb.total_pages(len(events))
    page = max(0, min(page, tp - 1))
    await message.answer(f"📋 Список (стр. {page + 1}/{tp}):",
                         keyboard=kb.events_list(events, cmd=pick, page=page))


@bot.on.message(CmdRule("pg_vote"))
async def h_pg_vote(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid, page = payload["eid"], payload.get("page", 0)
    ev = await db.get_event_by_id(eid)
    if not ev:
        await message.answer("Событие не найдено 🤔", keyboard=kb.back_menu())
        return
    opts = await db.get_event_options(eid)
    tp = kb.total_pages(len(opts))
    page = max(0, min(page, tp - 1))
    await message.answer(f"Выберите вариант (стр. {page + 1}/{tp}):",
                         keyboard=kb.vote_options(eid, opts, page=page))


@bot.on.message(CmdRule("pg_ws"))
async def h_pg_ws(message: Message, payload):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    eid, page = payload["eid"], payload.get("page", 0)
    wss = await db.get_workshops_with_slots(eid)
    tp = kb.total_pages(len(wss))
    page = max(0, min(page, tp - 1))
    await message.answer(f"Выберите мастер-класс (стр. {page + 1}/{tp}):",
                         keyboard=kb.workshops(eid, wss, page=page))


# ── Админ: главное меню и разделы ─────────────────────────────────────────────

@bot.on.message(CmdRule("admin"))
async def h_admin(message: Message, payload=None):
    if not is_admin(message.from_id):
        await message.answer("Этот раздел доступен только организаторам 🙃", keyboard=kb.back_menu())
        return
    await clear_state(message.peer_id)
    await message.answer("🛠 Панель организатора:", keyboard=kb.admin_menu())


@bot.on.message(CmdRule("adm_events_menu"))
async def h_adm_events_menu(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer("📅 События — что сделать?", keyboard=kb.admin_events_menu())


@bot.on.message(CmdRule("adm_reports"))
async def h_adm_reports(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer("📊 Отчёты:", keyboard=kb.admin_reports_menu())


@bot.on.message(CmdRule("adm_users"))
async def h_adm_users(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer("👤 Участники:", keyboard=kb.admin_users_menu())


# ── Админ: создание события ───────────────────────────────────────────────────

@bot.on.message(CmdRule("adm_create"))
async def h_adm_create(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer("Какого типа событие создаём?", keyboard=kb.admin_types())


@bot.on.message(CmdRule("adm_type"))
async def h_adm_type(message: Message, payload):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await bot.state_dispenser.set(message.peer_id, AdminCreate.NAME, etype=payload["t"])
    await message.answer("Введите название события:", keyboard=kb.cancel())


@bot.on.message(CmdRule("adm_upload"))
async def h_adm_upload(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer(
        "📥 Загрузка из таблицы (.xlsx или .csv). Что загружаем?",
        keyboard=kb.admin_upload_menu(),
    )


@bot.on.message(CmdRule("adm_up_ws"))
async def h_adm_up_ws(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await bot.state_dispenser.set(message.peer_id, AdminUpload.WS_NAME)
    await message.answer("Введите название события, в которое попадут мастер-классы:", keyboard=kb.cancel())


@bot.on.message(CmdRule("adm_up_poll"))
async def h_adm_up_poll(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await bot.state_dispenser.set(message.peer_id, AdminUpload.POLL_FILE)
    await message.answer(
        "Пришлите файл .xlsx/.csv с опросами.\n"
        "Формат строки: 1-я ячейка — вопрос, дальше — варианты ответа.\n"
        "Каждая строка = отдельное голосование.",
        keyboard=kb.cancel(),
    )


@bot.on.message(CmdRule("adm_delete"))
async def h_adm_delete(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    events = await db.get_all_events()
    if not events:
        await message.answer("Событий нет.", keyboard=kb.admin_events_menu())
        return
    await message.answer("Какое событие удалить?", keyboard=kb.events_list(events, cmd="adm_del_pick"))


@bot.on.message(CmdRule("adm_del_pick"))
async def h_adm_del_pick(message: Message, payload):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    ev = await db.get_event_by_id(payload["id"])
    if not ev:
        await message.answer("Не найдено.", keyboard=kb.admin_events_menu())
        return
    await message.answer(
        f'Удалить «{ev["event_name"]}»? Это сотрёт все голоса и записи по нему.',
        keyboard=kb.confirm_delete(payload["id"]),
    )


@bot.on.message(CmdRule("adm_del_yes"))
async def h_adm_del_yes(message: Message, payload):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await db.delete_event(payload["id"])
    await message.answer("🗑 Событие удалено.", keyboard=kb.admin_events_menu())


# ── Админ: мастер-классы (выгрузки и места) ──────────────────────────────────

@bot.on.message(CmdRule("adm_ws"))
async def h_adm_ws(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    await message.answer("🎨 Мастер-классы:", keyboard=kb.admin_ws_menu())


@bot.on.message(CmdRule("adm_ws_by_squad"))
async def h_adm_ws_by_squad(message: Message, payload=None):
    """Одно сообщение на отряд — удобно пересылать комиссарам."""
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    regs = await db.get_all_registrations()
    if not regs:
        await message.answer("Записей на мастер-классы пока нет.", keyboard=kb.admin_ws_menu())
        return
    groups = defaultdict(list)
    for r in regs:
        groups[r["group_number"]].append(r)
    order = sorted(groups, key=lambda g: int(g) if str(g).isdigit() else 9999)

    blocks = []
    for g in order:
        rows = sorted(groups[g], key=lambda r: r["user_name"])
        lines = [f'• {r["user_name"]} → 🎨 {r["workshop_name"]} ({r["instructor"]})' for r in rows]
        chunks = _split_lines(lines)
        for idx, chunk in enumerate(chunks):
            suffix = f" · часть {idx + 1}/{len(chunks)}" if len(chunks) > 1 else ""
            header = f"👥 ОТРЯД {g}{suffix}\n{SEP}\nЗаписи на мастер-классы — {len(rows)} чел.\n"
            blocks.append(header + "\n".join(chunk))
    await send_blocks(message, blocks, kb.admin_ws_menu(),
                      note="✅ Готово. Сообщения выше можно переслать в чат комиссаров.")


@bot.on.message(CmdRule("adm_ws_by_ws"))
async def h_adm_ws_by_ws(message: Message, payload=None):
    """Одно сообщение на мастер-класс — для ведущих."""
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    wss = await db.get_all_workshops()
    if not wss:
        await message.answer("Мастер-классов пока нет.", keyboard=kb.admin_ws_menu())
        return

    blocks = []
    for w in wss:
        parts = await db.get_workshop_participants(w["workshop_id"])
        parts = sorted(parts, key=lambda p: (
            int(p["group_number"]) if str(p["group_number"]).isdigit() else 9999, p["user_name"]))
        lines = [f'{i + 1}. {p["user_name"]} — {p["group_number"]} отр.' for i, p in enumerate(parts)]
        if not lines:
            lines = ["(пока никто не записан)"]
        chunks = _split_lines(lines)
        for idx, chunk in enumerate(chunks):
            suffix = f" · часть {idx + 1}/{len(chunks)}" if len(chunks) > 1 else ""
            header = (f'🎨 {w["workshop_name"].upper()}{suffix}\n'
                      f'👤 Ведущий: {w["instructor"]}\n'
                      f'🎟 Записано: {w["current_participants"]}/{w["max_participants"]}\n'
                      f'📅 {w["event_name"]}\n{SEP}')
            blocks.append(header + "\n" + "\n".join(chunk))
    await send_blocks(message, blocks, kb.admin_ws_menu(),
                      note="✅ Готово. Сообщения выше можно переслать ведущим.")


@bot.on.message(CmdRule("adm_ws_slots"))
async def h_adm_ws_slots(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    wss = await db.get_all_workshops()
    if not wss:
        await message.answer("Мастер-классов пока нет.", keyboard=kb.admin_ws_menu())
        return
    total_max = sum(w["max_participants"] for w in wss)
    taken = sum(w["current_participants"] for w in wss)
    lines = [
        "🔢 Мастер-классы лагеря\n",
        f"Всего мастер-классов: {len(wss)}",
        f"Мест при полной загрузке: {total_max}",
        f"Записалось сейчас: {taken}",
        f"Свободно сейчас: {total_max - taken}",
        "\nПо каждому (свободно/всего):",
    ]
    for w in wss:
        lines.append(f'• {w["workshop_name"]} ({w["event_name"]}) — '
                     f'{w["available_slots"]}/{w["max_participants"]}')
    await message.answer("\n".join(lines)[:4000], keyboard=kb.admin_ws_menu())


@bot.on.message(CmdRule("adm_regs"))
async def h_adm_regs(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    regs = await db.get_all_registrations()
    if not regs:
        await message.answer("Записей на мастер-классы пока нет.", keyboard=kb.admin_ws_menu())
        return
    rows = [[r["group_number"], r["user_name"], r["event_name"],
             r["workshop_name"], r["instructor"], r["registration_time"]] for r in regs]
    ok = await send_csv(message, "все_записи.csv",
                        ["Отряд", "Имя", "Событие", "Мастер-класс", "Ведущий", "Время"],
                        rows, keyboard=kb.admin_ws_menu())
    if not ok:
        text = "\n".join(f'{r[0]} · {r[1]} · {r[3]}' for r in rows)
        await message.answer("📋 Все записи:\n\n" + text[:3800], keyboard=kb.admin_ws_menu())


# ── Админ: отчёты ─────────────────────────────────────────────────────────────

@bot.on.message(CmdRule("adm_results"))
async def h_adm_results(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    events = await db.get_all_events()
    if not events:
        await message.answer("Событий нет.", keyboard=kb.admin_reports_menu())
        return
    await message.answer("Выберите событие для результатов:",
                         keyboard=kb.events_list(events, cmd="adm_res_pick"))


@bot.on.message(CmdRule("adm_res_pick"))
async def h_adm_res_pick(message: Message, payload):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    eid = payload["id"]
    ev = await db.get_event_by_id(eid)
    if not ev:
        await message.answer("Не найдено.", keyboard=kb.admin_reports_menu())
        return

    et = ev["event_type"]

    if et == "vote":
        summary = await db.get_vote_results(eid)
        total = await db.get_total_voters(eid)
        labels = [s["option_text"] for s in summary]
        values = [s["vote_count"] for s in summary]
        caption = f'📊 {ev["event_name"]}\nВсего голосов: {total}'
        if values:
            try:
                png = bot_charts.poll_bar_chart(ev["event_name"], labels, values)
                await send_image(message, png, caption, None)
            except Exception:
                pass
        # Для админа — НЕ анонимно: кто за какой вариант проголосовал
        detail = await db.get_vote_responses_detail(eid)
        by_opt = {s["option_text"]: [] for s in summary}
        for d in detail:
            by_opt.setdefault(d["option_text"] or "—", []).append(
                f'{d["user_name"]} ({d["group_number"]} отр.)')
        lines = [f'🗳 {ev["event_name"]}', f'Всего голосов: {total}', "", "Кто как проголосовал:", ""]
        for opt, voters in by_opt.items():
            lines.append(f'▸ {opt} — {len(voters)}')
            lines += [f'   • {v}' for v in voters]
            lines.append("")
        blocks = ["\n".join(c) for c in _split_lines(lines)]
        await send_blocks(message, blocks, kb.admin_reports_menu())
        return

    if et == "open_vote":
        resp = await db.get_open_vote_responses(eid)
        lines = open_vote_report(ev["event_name"], [r["custom_text"] for r in resp])
        if resp:
            # Для админа — НЕ анонимно: кто что написал
            lines += ["", "Все ответы (кто написал):", ""]
            for r in resp:
                lines.append(f'• {r["user_name"]} ({r["group_number"]} отр.): {r["custom_text"]}')
        blocks = ["\n".join(c) for c in _split_lines(lines)]
        await send_blocks(message, blocks, kb.admin_reports_menu())
        return

    # workshop
    wss = await db.get_workshops_by_event(eid)
    lines = [f'📊 {ev["event_name"]}', ""]
    for w in wss:
        parts = await db.get_workshop_participants(w["workshop_id"])
        lines.append(f'🎨 {w["workshop_name"]} — {len(parts)}/{w["max_participants"]}')
        for p in parts:
            lines.append(f'   – {p["user_name"]} ({p["group_number"]} отр.)')
        lines.append("")
    blocks = ["\n".join(c) for c in _split_lines(lines)]
    await send_blocks(message, blocks, kb.admin_reports_menu())


@bot.on.message(CmdRule("adm_stats"))
async def h_adm_stats(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    c = await db.get_counts()
    squads = await db.get_squad_counts()
    parts = await db.get_event_participation()
    bt = c["events_by_type"]
    lines = [
        "📈 Статистика смены\n",
        f'👤 Участников (профилей): {c["users"]}',
        f'📅 Событий: {c["events"]}  (🗳 {bt.get("vote", 0)} · ✍️ {bt.get("open_vote", 0)} · 🎨 {bt.get("workshop", 0)})',
        f'🗳 Голосов отдано: {c["votes"]}',
        f'✍️ Свободных ответов: {c["open_answers"]}',
        f'🎨 Мастер-классов: {c["workshops"]}, записей: {c["registrations"]}',
        "\nПо отрядам:",
    ]
    for s in squads:
        lines.append(f'• {s["group_number"]} отряд — {s["cnt"]} чел.')
    lines.append("\nУчастие по событиям:")
    for ev in parts:
        lines.append(f'{ICON.get(ev["event_type"], "📌")} {ev["event_name"]} — {ev["participants"]}')
    await message.answer("\n".join(lines)[:4000], keyboard=kb.admin_reports_menu())


@bot.on.message(CmdRule("adm_dump_db"))
async def h_adm_dump_db(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    import os
    path = db.db_path
    if not os.path.exists(path):
        await message.answer("Файл базы не найден.", keyboard=kb.admin_reports_menu())
        return
    try:
        with open(path, "rb") as f:
            data = f.read()
        from vkbottle import DocMessagesUploader
        doc = await DocMessagesUploader(bot.api).upload(
            file_source=data, peer_id=message.peer_id, title="events.db")
        await message.answer(f"💾 База данных ({len(data) // 1024 or 1} КБ) во вложении.",
                             attachment=doc, keyboard=kb.admin_reports_menu())
    except Exception as e:  # noqa: BLE001
        await message.answer(
            f"Не удалось отправить базу: {e}\n"
            "Возможно, у токена нет права «Документы» — добавьте его и пересоздайте токен.",
            keyboard=kb.admin_reports_menu())


# ── Админ: участники (смена отряда / имени) ──────────────────────────────────

@bot.on.message(CmdRule("adm_setgroup"))
async def h_adm_setgroup(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await bot.state_dispenser.set(message.peer_id, EditUser.SEARCH, mode="group")
    await message.answer("Введите имя (или его часть) участника, которому меняем отряд:",
                         keyboard=kb.cancel())


@bot.on.message(CmdRule("adm_setname"))
async def h_adm_setname(message: Message, payload=None):
    if not is_admin(message.from_id):
        return
    await bot.state_dispenser.set(message.peer_id, EditUser.SEARCH, mode="name")
    await message.answer("Введите имя (или его часть) участника, которому исправляем имя:",
                         keyboard=kb.cancel())


@bot.on.message(CmdRule("adm_eu_pick"))
async def h_adm_eu_pick(message: Message, payload):
    if not is_admin(message.from_id):
        return
    await clear_state(message.peer_id)
    u = await db.get_user(payload["vk_id"])
    if not u:
        await message.answer("Участник не найден.", keyboard=kb.admin_users_menu())
        return
    if payload.get("mode") == "name":
        await bot.state_dispenser.set(message.peer_id, EditUser.NAME, vk_id=u["vk_id"], name=u["name"])
        await message.answer(f'Текущее имя: {u["name"]}.\nВведите новое имя (фамилия и имя):',
                             keyboard=kb.cancel())
    else:
        await bot.state_dispenser.set(message.peer_id, EditUser.GROUP, vk_id=u["vk_id"], name=u["name"])
        await message.answer(f'{u["name"]} — сейчас {u["group_number"]} отряд.\nВведите новый номер отряда:',
                             keyboard=kb.cancel())


# ══════════════════════════════════════════════════════════════════════════════
# 2. СОСТОЯНИЯ ДИАЛОГОВ (FSM)
# ══════════════════════════════════════════════════════════════════════════════

@bot.on.message(state=Reg.NAME)
async def s_reg_name(message: Message):
    name = (message.text or "").strip()
    if len(name) < 2 or not any(ch.isalpha() for ch in name):
        await message.answer("Пожалуйста, напишите имя и фамилию буквами:", keyboard=kb.cancel())
        return
    await bot.state_dispenser.set(message.peer_id, Reg.GROUP, name=name)
    await message.answer("Приятно познакомиться! 👋\n"
                         "Теперь укажите номер вашего отряда (только цифры):", keyboard=kb.cancel())


@bot.on.message(state=Reg.GROUP)
async def s_group(message: Message):
    group = (message.text or "").strip()
    if not group.isdigit():
        await message.answer("Номер отряда — только цифры. Попробуйте ещё раз:", keyboard=kb.cancel())
        return
    name = message.state_peer.payload["name"]
    await db.upsert_user(message.from_id, name, group)
    await clear_state(message.peer_id)
    await message.answer(f"Готово, {name}! Ваш отряд — {group}. Добро пожаловать в смену! 🎉")
    await send_menu(message)


@bot.on.message(state=OpenVote.ANSWER)
async def s_open_answer(message: Message):
    text = (message.text or "").strip()
    if not text:
        await message.answer("Пожалуйста, напишите текст ответа 🙂", keyboard=kb.cancel())
        return
    eid = message.state_peer.payload["event_id"]
    user = await db.get_user(message.from_id)
    await clear_state(message.peer_id)
    if await db.has_user_voted_vk(eid, message.from_id):
        await message.answer("Вы уже отвечали в этом событии 🙂", keyboard=kb.back_menu())
        return
    await db.add_open_vote_response_vk(eid, message.from_id, user["name"], user["group_number"], text)
    ev = await db.get_event_by_id(eid)
    bot_notify.record("open_vote", ev["event_name"] if ev else "", user["name"], user["group_number"])
    await answer_with_suggestions(message, "✅ Ваш ответ записан анонимно. Спасибо за мнение! 💙")


@bot.on.message(state=AdminCreate.NAME)
async def s_adm_name(message: Message):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Название не может быть пустым:", keyboard=kb.cancel())
        return
    etype = message.state_peer.payload["etype"]
    await bot.state_dispenser.set(message.peer_id, AdminCreate.DESC, etype=etype, name=name)
    await message.answer("Введите описание события (или «-», если без описания):", keyboard=kb.cancel())


@bot.on.message(state=AdminCreate.DESC)
async def s_adm_desc(message: Message):
    desc = (message.text or "").strip()
    if desc == "-":
        desc = ""
    p = message.state_peer.payload
    etype, name = p["etype"], p["name"]

    if etype == "open_vote":
        await db.add_event(name, desc, etype)
        await clear_state(message.peer_id)
        await message.answer(f"✅ Событие «{name}» создано!", keyboard=kb.admin_events_menu())
    elif etype == "vote":
        await bot.state_dispenser.set(message.peer_id, AdminCreate.OPTIONS, etype=etype, name=name, desc=desc)
        await message.answer("Введите варианты голосования — каждый с новой строки (минимум 2):",
                             keyboard=kb.cancel())
    elif etype == "workshop":
        await bot.state_dispenser.set(message.peer_id, AdminCreate.WORKSHOPS, etype=etype, name=name, desc=desc)
        await message.answer(
            "Введите мастер-классы, каждый с новой строки в формате:\n\n"
            "Название | Ведущий | Мест | Описание(необязательно)\n\n"
            "Пример:\n"
            "Лепка | Мария | 12 | Работа с глиной\n"
            "Роспись | Иван | 10",
            keyboard=kb.cancel(),
        )


@bot.on.message(state=AdminCreate.OPTIONS)
async def s_adm_options(message: Message):
    lines = [l.strip() for l in (message.text or "").splitlines() if l.strip()]
    if len(lines) < 2:
        await message.answer("Нужно минимум 2 варианта, каждый с новой строки:", keyboard=kb.cancel())
        return
    p = message.state_peer.payload
    eid = await db.add_event(p["name"], p["desc"], "vote")
    for opt in lines:
        await db.add_event_option(eid, opt)
    await clear_state(message.peer_id)
    await message.answer(f'✅ Голосование «{p["name"]}» создано с {len(lines)} вариантами!',
                         keyboard=kb.admin_events_menu())


@bot.on.message(state=AdminCreate.WORKSHOPS)
async def s_adm_workshops(message: Message):
    rows = [l.strip() for l in (message.text or "").splitlines() if l.strip()]
    parsed = []
    for row in rows:
        parts = [x.strip() for x in row.split("|")]
        if len(parts) < 3 or not parts[2].isdigit():
            await message.answer(
                f"Строка неверная: «{row}»\nФормат: Название | Ведущий | Мест | Описание",
                keyboard=kb.cancel(),
            )
            return
        wname, instr, mx = parts[0], parts[1], int(parts[2])
        wdesc = parts[3] if len(parts) > 3 else ""
        parsed.append((wname, wdesc, instr, mx))

    if not parsed:
        await message.answer("Добавьте хотя бы один мастер-класс:", keyboard=kb.cancel())
        return

    p = message.state_peer.payload
    eid = await db.add_event(p["name"], p["desc"], "workshop")
    for wname, wdesc, instr, mx in parsed:
        await db.add_workshop(eid, wname, wdesc, instr, mx)
    await clear_state(message.peer_id)
    await message.answer(f'✅ Событие «{p["name"]}» с {len(parsed)} мастер-классами создано!',
                         keyboard=kb.admin_events_menu())


@bot.on.message(state=AdminUpload.WS_NAME)
async def s_up_ws_name(message: Message):
    name = (message.text or "").strip()
    if not name:
        await message.answer("Название не может быть пустым:", keyboard=kb.cancel())
        return
    await bot.state_dispenser.set(message.peer_id, AdminUpload.WS_DESC, name=name)
    await message.answer(
        "Введите описание события — этот текст увидят при открытии события "
        "(например: «Выберите один из мастер-классов»). Или «-», если без описания:",
        keyboard=kb.cancel(),
    )


@bot.on.message(state=AdminUpload.WS_DESC)
async def s_up_ws_desc(message: Message):
    desc = (message.text or "").strip()
    if desc == "-":
        desc = ""
    name = message.state_peer.payload["name"]
    await bot.state_dispenser.set(message.peer_id, AdminUpload.WS_FILE, name=name, desc=desc)
    await message.answer(
        "Теперь пришлите файл .xlsx или .csv с мастер-классами.\n"
        "Столбцы: Название, Ведущий, Мест, Описание (порядок любой, описание необязательно).",
        keyboard=kb.cancel(),
    )


@bot.on.message(state=AdminUpload.WS_FILE)
async def s_up_ws_file(message: Message):
    doc = _get_doc(message)
    if not doc:
        await message.answer("Пришлите файл .xlsx или .csv вложением 📎", keyboard=kb.cancel())
        return
    p = message.state_peer.payload
    name, desc = p["name"], p.get("desc", "")
    await clear_state(message.peer_id)
    try:
        data = await bot_tables.download(doc.url)
        workshops, errors = bot_tables.parse_workshops(data, getattr(doc, "ext", "") or doc.title)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не удалось прочитать файл: {e}", keyboard=kb.admin_events_menu())
        return
    if not workshops:
        tail = ("\n\nПроблемные строки:\n" + "\n".join(errors[:10])) if errors else ""
        await message.answer("В файле не нашлось корректных мастер-классов." + tail,
                             keyboard=kb.admin_events_menu())
        return
    eid = await db.add_event(name, desc, "workshop")
    for wname, wdesc, instr, mx in workshops:
        await db.add_workshop(eid, wname, wdesc, instr, mx)
    msg = f'✅ Событие «{name}»: добавлено {len(workshops)} мастер-классов.'
    if errors:
        msg += "\n\n⚠️ Пропущены:\n" + "\n".join(errors[:10])
    await message.answer(msg, keyboard=kb.admin_events_menu())


@bot.on.message(state=AdminUpload.POLL_FILE)
async def s_up_poll_file(message: Message):
    doc = _get_doc(message)
    if not doc:
        await message.answer("Пришлите файл .xlsx или .csv вложением 📎", keyboard=kb.cancel())
        return
    await clear_state(message.peer_id)
    try:
        data = await bot_tables.download(doc.url)
        polls, errors = bot_tables.parse_polls(data, getattr(doc, "ext", "") or doc.title)
    except Exception as e:  # noqa: BLE001
        await message.answer(f"Не удалось прочитать файл: {e}", keyboard=kb.admin_events_menu())
        return
    if not polls:
        tail = ("\n\nПроблемные строки:\n" + "\n".join(errors[:10])) if errors else ""
        await message.answer("В файле не нашлось корректных опросов." + tail,
                             keyboard=kb.admin_events_menu())
        return
    for question, options in polls:
        eid = await db.add_event(question, "", "vote")
        for opt in options:
            await db.add_event_option(eid, opt)
    msg = f"✅ Создано голосований: {len(polls)}."
    if errors:
        msg += "\n\n⚠️ Пропущены:\n" + "\n".join(errors[:10])
    await message.answer(msg, keyboard=kb.admin_events_menu())


@bot.on.message(state=EditUser.SEARCH)
async def s_eu_search(message: Message):
    query = (message.text or "").strip()
    if len(query) < 2:
        await message.answer("Введите хотя бы 2 буквы имени:", keyboard=kb.cancel())
        return
    mode = message.state_peer.payload.get("mode", "group")
    users = await db.search_users(query)
    if not users:
        await message.answer("Никого не нашли с таким именем. Попробуйте иначе:", keyboard=kb.cancel())
        return
    await clear_state(message.peer_id)
    note = "" if len(users) <= 10 else f"\n(показаны первые 10 из {len(users)})"
    prompt = "Кому меняем отряд?" if mode == "group" else "Кому исправляем имя?"
    await message.answer(prompt + note, keyboard=kb.users_pick(users, mode))


@bot.on.message(state=EditUser.GROUP)
async def s_eu_group(message: Message):
    group = (message.text or "").strip()
    if not group.isdigit():
        await message.answer("Номер отряда — только цифры. Попробуйте ещё раз:", keyboard=kb.cancel())
        return
    p = message.state_peer.payload
    await db.update_user_group(p["vk_id"], group)
    await clear_state(message.peer_id)
    await message.answer(f'✅ {p["name"]}: отряд изменён на {group}.', keyboard=kb.admin_users_menu())


@bot.on.message(state=EditUser.NAME)
async def s_eu_name(message: Message):
    name = (message.text or "").strip()
    if len(name) < 2 or not any(ch.isalpha() for ch in name):
        await message.answer("Напишите имя и фамилию буквами:", keyboard=kb.cancel())
        return
    p = message.state_peer.payload
    await db.update_user_name(p["vk_id"], name)
    await clear_state(message.peer_id)
    await message.answer(f'✅ Имя изменено: {p["name"]} → {name}.', keyboard=kb.admin_users_menu())


# ══════════════════════════════════════════════════════════════════════════════
# 3. ФОЛБЭК — всё остальное (первое сообщение, «Начать», случайный текст)
# ══════════════════════════════════════════════════════════════════════════════

@bot.on.message()
async def h_fallback(message: Message):
    await clear_state(message.peer_id)
    user = await ensure_user(message)
    if user is None:
        return
    await send_menu(message, user)
