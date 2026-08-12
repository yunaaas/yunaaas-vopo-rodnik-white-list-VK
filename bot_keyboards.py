"""Клавиатуры VK-бота. Кнопки несут payload {"cmd": ...} для маршрутизации."""
from vkbottle import Keyboard, Text, KeyboardButtonColor as Color


def _trim(s, n: int = 38) -> str:
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"


PAGE_SIZE = 8  # кнопок-элементов на страницу (плюс строка навигации = ≤10 строк)


def total_pages(n: int) -> int:
    return max(1, (n + PAGE_SIZE - 1) // PAGE_SIZE)


def _add_nav(kb, page: int, has_next: bool, nav_cmd: str, extra: dict):
    """Нижняя строка: ◀ Пред. · Меню · След. ▶ (стрелки — по необходимости)."""
    kb.row()
    if page > 0:
        kb.add(Text("◀ Пред.", {"cmd": nav_cmd, "page": page - 1, **extra}))
    kb.add(Text("◀️ Меню", {"cmd": "menu"}))
    if has_next:
        kb.add(Text("След. ▶", {"cmd": nav_cmd, "page": page + 1, **extra}))


def main_menu(is_adm: bool = False) -> str:
    kb = Keyboard()
    kb.add(Text("📚 Образовательные блоки", {"cmd": "events"}), color=Color.PRIMARY)
    kb.row()
    kb.add(Text("🎯 Мои участия", {"cmd": "my"}))
    if is_adm:
        kb.row()
        kb.add(Text("🛠 Админка", {"cmd": "admin"}), color=Color.SECONDARY)
    return kb.get_json()


def back_menu() -> str:
    kb = Keyboard()
    kb.add(Text("◀️ Меню", {"cmd": "menu"}))
    return kb.get_json()


def cancel() -> str:
    kb = Keyboard()
    kb.add(Text("✖️ Отмена", {"cmd": "menu"}), color=Color.NEGATIVE)
    return kb.get_json()


def events_list(events, cmd: str = "open_event", page: int = 0) -> str:
    """Список событий кнопками с пагинацией. `cmd` задаёт действие при нажатии."""
    kb = Keyboard()
    start = page * PAGE_SIZE
    window = events[start:start + PAGE_SIZE]
    for i, ev in enumerate(window):
        if i:
            kb.row()
        kb.add(Text(_trim(ev["event_name"]), {"cmd": cmd, "id": ev["event_id"]}))
    _add_nav(kb, page, start + PAGE_SIZE < len(events), "pg_events", {"pick": cmd})
    return kb.get_json()


def vote_options(event_id: int, options, page: int = 0) -> str:
    kb = Keyboard()
    start = page * PAGE_SIZE
    window = options[start:start + PAGE_SIZE]
    for i, o in enumerate(window):
        if i:
            kb.row()
        kb.add(
            Text(_trim(o["option_text"]), {"cmd": "vote", "eid": event_id, "oid": o["option_id"]}),
            color=Color.PRIMARY,
        )
    _add_nav(kb, page, start + PAGE_SIZE < len(options), "pg_vote", {"eid": event_id})
    return kb.get_json()


def workshops(event_id: int, wss, page: int = 0) -> str:
    """Список МК с пагинацией. Сортировка: сначала где больше свободных мест."""
    wss = sorted(wss, key=lambda w: (-w["available_slots"], w["workshop_name"]))
    kb = Keyboard()
    start = page * PAGE_SIZE
    window = wss[start:start + PAGE_SIZE]
    for i, w in enumerate(window):
        if i:
            kb.row()
        avail = w["available_slots"]
        # свободные места как n/k (свободно/всего)
        kb.add(
            Text(_trim(f'{w["workshop_name"]} · {max(avail, 0)}/{w["max_participants"]}'),
                 {"cmd": "ws_info", "eid": event_id, "wid": w["workshop_id"]}),
            color=Color.PRIMARY if avail > 0 else Color.SECONDARY,
        )
    _add_nav(kb, page, start + PAGE_SIZE < len(wss), "pg_ws", {"eid": event_id})
    return kb.get_json()


def workshop_detail(event_id: int, workshop_id: int, can_register: bool) -> str:
    """Карточка мастер-класса: запись (если можно) и возврат к списку."""
    kb = Keyboard()
    if can_register:
        kb.add(Text("✅ Записаться", {"cmd": "reg", "eid": event_id, "wid": workshop_id}),
               color=Color.POSITIVE)
        kb.row()
    kb.add(Text("◀️ Назад к списку", {"cmd": "open_event", "id": event_id}))
    return kb.get_json()


# ── Админ ────────────────────────────────────────────────────────────────────

def admin_menu() -> str:
    """Компактное главное меню: 4 раздела + выход."""
    kb = Keyboard()
    kb.add(Text("📅 События", {"cmd": "adm_events_menu"}), color=Color.PRIMARY)
    kb.row()
    kb.add(Text("🎨 Мастер-классы", {"cmd": "adm_ws"}))
    kb.row()
    kb.add(Text("📊 Отчёты", {"cmd": "adm_reports"}))
    kb.row()
    kb.add(Text("👤 Участники", {"cmd": "adm_users"}))
    kb.row()
    kb.add(Text("◀️ Меню", {"cmd": "menu"}))
    return kb.get_json()


def admin_events_menu() -> str:
    kb = Keyboard()
    kb.add(Text("➕ Создать вручную", {"cmd": "adm_create"}), color=Color.POSITIVE)
    kb.row()
    kb.add(Text("📥 Загрузить из таблицы", {"cmd": "adm_upload"}))
    kb.row()
    kb.add(Text("🗑 Удалить событие", {"cmd": "adm_delete"}), color=Color.NEGATIVE)
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "admin"}))
    return kb.get_json()


def admin_reports_menu() -> str:
    kb = Keyboard()
    kb.add(Text("📊 Результаты события", {"cmd": "adm_results"}))
    kb.row()
    kb.add(Text("📈 Общая статистика", {"cmd": "adm_stats"}))
    kb.row()
    kb.add(Text("💾 Выгрузить базу (.db)", {"cmd": "adm_dump_db"}))
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "admin"}))
    return kb.get_json()


def admin_users_menu() -> str:
    kb = Keyboard()
    kb.add(Text("🔢 Изменить отряд", {"cmd": "adm_setgroup"}))
    kb.row()
    kb.add(Text("✏️ Изменить имя", {"cmd": "adm_setname"}))
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "admin"}))
    return kb.get_json()


def admin_upload_menu() -> str:
    kb = Keyboard()
    kb.add(Text("🎨 Мастер-классы из файла", {"cmd": "adm_up_ws"}))
    kb.row()
    kb.add(Text("🗳 Опросы из файла", {"cmd": "adm_up_poll"}))
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "adm_events_menu"}))
    return kb.get_json()


def admin_ws_menu() -> str:
    kb = Keyboard()
    kb.add(Text("👥 Записи по отрядам (файл)", {"cmd": "adm_ws_by_squad"}))
    kb.row()
    kb.add(Text("🎨 Записи по МК (файл)", {"cmd": "adm_ws_by_ws"}))
    kb.row()
    kb.add(Text("🔢 Места и загрузка", {"cmd": "adm_ws_slots"}))
    kb.row()
    kb.add(Text("📋 Все записи (файл)", {"cmd": "adm_regs"}))
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "admin"}))
    return kb.get_json()


def users_pick(users, mode: str) -> str:
    """Список найденных участников. mode: group | name — что будем менять."""
    kb = Keyboard()
    for i, u in enumerate(users[:10]):
        if i:
            kb.row()
        kb.add(Text(_trim(f'{u["name"]} ({u["group_number"]} отр.)'),
                    {"cmd": "adm_eu_pick", "vk_id": u["vk_id"], "mode": mode}))
    kb.row()
    kb.add(Text("◀️ Назад", {"cmd": "adm_users"}))
    return kb.get_json()


def admin_types() -> str:
    kb = Keyboard()
    kb.add(Text("🗳 Голосование", {"cmd": "adm_type", "t": "vote"}))
    kb.row()
    kb.add(Text("✍️ Свободный ответ", {"cmd": "adm_type", "t": "open_vote"}))
    kb.row()
    kb.add(Text("🎨 Мастер-классы", {"cmd": "adm_type", "t": "workshop"}))
    kb.row()
    kb.add(Text("✖️ Отмена", {"cmd": "menu"}), color=Color.NEGATIVE)
    return kb.get_json()


def confirm_delete(event_id: int) -> str:
    kb = Keyboard()
    kb.add(Text("🗑 Да, удалить", {"cmd": "adm_del_yes", "id": event_id}), color=Color.NEGATIVE)
    kb.row()
    kb.add(Text("✖️ Отмена", {"cmd": "menu"}))
    return kb.get_json()
