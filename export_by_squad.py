"""Разбор базы бота по отрядам → Word-документы (один файл на отряд).

В каждом файле: отряд, затем по каждому ребёнку — ФИ и его ответы на все вопросы.

Запуск:
    python export_by_squad.py "путь\\к\\events.db" [папка_вывода]

По умолчанию база — events.db, вывод — папка «по_отрядам».
"""
import os
import re
import sys
from collections import defaultdict

import sqlite3
from docx import Document
from docx.shared import Pt, RGBColor


def q_number(name: str) -> int:
    """Номер вопроса из названия «3. ...» для правильного порядка."""
    m = re.match(r"\s*(\d+)", name or "")
    return int(m.group(1)) if m else 9999


def squad_key(g: str):
    return (0, int(g)) if str(g).isdigit() else (1, str(g))


def main():
    db_path = sys.argv[1] if len(sys.argv) > 1 else "events.db"
    out_dir = sys.argv[2] if len(sys.argv) > 2 else "по_отрядам"
    if not os.path.exists(db_path):
        print(f"Файл базы не найден: {db_path}")
        return
    os.makedirs(out_dir, exist_ok=True)

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    c = con.cursor()

    # Вопросы (голосования и свободные ответы), по номеру в названии
    questions = [dict(r) for r in c.execute(
        "SELECT event_id, event_name, event_type FROM events WHERE event_type IN ('vote','open_vote')"
    )]
    questions.sort(key=lambda q: (q_number(q["event_name"]), q["event_id"]))

    users = {r["vk_id"]: dict(r) for r in c.execute("SELECT vk_id, name, group_number FROM users")}
    options = {r["option_id"]: r["option_text"] for r in c.execute("SELECT option_id, option_text FROM event_options")}

    # Собираем детей и их ответы
    children = {}  # ключ -> {name, group, answers:{event_id: text}}
    for r in c.execute("SELECT * FROM responses"):
        vk = r["vk_id"]
        key = vk if vk is not None else f"name:{r['user_name']}"
        if key not in children:
            u = users.get(vk)
            name = (u["name"] if u else None) or r["user_name"] or "Без имени"
            group = str((u["group_number"] if u else None) or r["group_number"] or "—")
            children[key] = {"name": name, "group": group, "answers": {}}
        answer = r["custom_text"] if r["custom_text"] is not None else options.get(r["option_id"], "")
        answer = (answer or "").strip()
        if answer:
            children[key]["answers"][r["event_id"]] = answer

    # Группируем по отрядам
    squads = defaultdict(list)
    for ch in children.values():
        squads[ch["group"]].append(ch)

    con.close()

    made = 0
    for group in sorted(squads.keys(), key=squad_key):
        kids = sorted(squads[group], key=lambda x: x["name"].lower())
        doc = Document()
        doc.add_heading(f"Отряд {group}", level=0)
        doc.add_paragraph(f"Детей: {len(kids)}")

        for ch in kids:
            doc.add_heading(ch["name"], level=2)
            for q in questions:
                ans = ch["answers"].get(q["event_id"], "—")
                p = doc.add_paragraph()
                run_q = p.add_run(q["event_name"] + "  ")
                run_q.italic = True
                run_q.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
                p.add_run(ans).bold = True

        gpad = group.zfill(2) if group.isdigit() else group
        path = os.path.join(out_dir, f"Отряд {gpad}.docx")
        doc.save(path)
        made += 1
        print(f"  {path}  — {len(kids)} детей")

    print(f"Готово: {made} документ(ов) в папке «{out_dir}».")


if __name__ == "__main__":
    main()
