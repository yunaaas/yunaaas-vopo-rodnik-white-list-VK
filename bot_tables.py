"""Чтение таблиц (.xlsx/.csv) для загрузки мастер-классов и опросов.

Мастер-классы понимаются при ЛЮБОМ порядке столбцов:
  • если есть строка-заголовок (Название/Ведущий/Мест/Описание в любом порядке) —
    берём порядок из неё;
  • иначе определяем автоматически: числовой столбец = «Мест»,
    самый длинный текст = «Описание», столбец с ФИО = «Ведущий», остаток = «Название».
"""
import csv
import io

import aiohttp


async def download(url: str) -> bytes:
    async with aiohttp.ClientSession() as s:
        async with s.get(url) as r:
            return await r.read()


def _rows(data: bytes, ext: str):
    """Строки таблицы как списки строковых ячеек."""
    ext = (ext or "").lower().lstrip(".")
    if ext in ("xlsx", "xlsm", "xltx"):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        for row in ws.iter_rows(values_only=True):
            yield ["" if c is None else str(c).strip() for c in row]
    else:  # csv / tsv
        text = data.decode("utf-8-sig", errors="replace")
        first = next((ln for ln in text.splitlines() if ln.strip()), "")
        delim = "\t" if "\t" in first else (";" if first.count(";") >= first.count(",") else ",")
        for row in csv.reader(io.StringIO(text), delimiter=delim):
            yield [c.strip() for c in row]


# ── Помощники распознавания ──────────────────────────────────────────────────

def _is_int(s: str) -> bool:
    s = s.strip()
    if s.endswith(".0"):
        s = s[:-2]
    return s.isdigit()


def _to_int(s: str) -> int:
    s = s.strip()
    if s.endswith(".0"):
        s = s[:-2]
    return int(s)


def _person_like(v: str) -> bool:
    """Похоже на ФИО: 2–3 слова, каждое с заглавной."""
    parts = v.split()
    return len(parts) in (2, 3) and all(p[:1].isupper() for p in parts if p)


# Ключевые слова заголовков (по вхождению подстроки)
_H_MAX = ("мест", "кол-во", "колич", "лимит", "вмест", "макс", "человек", "max")
_H_INSTR = ("ведущ", "педагог", "преподав", "автор", "фио")
_H_DESC = ("описан", "инфо", "подроб", "коммент", "детал")
_H_NAME = ("назв", "тема", "мастер-класс", "мастеркласс", "наименов")


def _header_field(cell: str):
    c = cell.strip().lower()
    if not c:
        return None
    if any(k in c for k in _H_MAX):
        return "max"
    if any(k in c for k in _H_INSTR):
        return "instr"
    if any(k in c for k in _H_DESC):
        return "desc"
    if any(k in c for k in _H_NAME):
        return "name"
    return None


def _detect_header(row):
    """Если строка — заголовок, вернуть {field: col_index}, иначе None."""
    cells = [c.strip() for c in row]
    if any(_is_int(c) for c in cells if c):  # в заголовке нет числовых ячеек
        return None
    m = {}
    for i, c in enumerate(cells):
        f = _header_field(c)
        if f and f not in m:
            m[f] = i
    return m if {"name", "instr", "max"} <= set(m) else None


def _detect_columns(rows):
    """Автоопределение столбцов без заголовка. Вернуть {field: col} или None."""
    ncols = max((len(r) for r in rows), default=0)
    if ncols < 3:
        return None
    grid = [[(r[i] if i < len(r) else "") for i in range(ncols)] for r in rows]

    def col_vals(i):
        return [g[i] for g in grid if g[i].strip()]

    def int_frac(i):
        vals = col_vals(i)
        return sum(_is_int(v) for v in vals) / len(vals) if vals else 0

    max_col = max(range(ncols), key=int_frac)
    if int_frac(max_col) < 0.5:
        return None

    text_cols = [i for i in range(ncols) if i != max_col]

    def avg_len(i):
        vals = col_vals(i)
        return sum(len(v) for v in vals) / len(vals) if vals else 0

    desc_col = max(text_cols, key=avg_len) if len(text_cols) >= 3 else None
    remaining = [i for i in text_cols if i != desc_col]

    def person_frac(i):
        vals = col_vals(i)
        return sum(_person_like(v) for v in vals) / len(vals) if vals else 0

    if len(remaining) >= 2:
        instr_col = max(remaining, key=person_frac)
        name_col = next(i for i in remaining if i != instr_col)
    else:
        return None

    m = {"name": name_col, "instr": instr_col, "max": max_col}
    if desc_col is not None:
        m["desc"] = desc_col
    return m


def _parse_by_map(indexed, m):
    """indexed: список (номер_строки, ячейки). m: {field: col}. → (result, errors)."""
    result, errors = [], []
    for idx, row in indexed:
        def cell(f):
            i = m.get(f)
            return row[i].strip() if (i is not None and i < len(row)) else ""

        name, instr, mx, desc = cell("name"), cell("instr"), cell("max"), cell("desc")
        if not any([name, instr, mx]):
            continue
        if not name or not instr or not _is_int(mx):
            errors.append(f'строка {idx}: «{" | ".join(row[:5])}»')
            continue
        result.append((name, desc, instr, _to_int(mx)))
    return result, errors


def parse_workshops(data: bytes, ext: str):
    """Строки → [(name, desc, instructor, max)]. Порядок столбцов любой."""
    raw = list(_rows(data, ext))
    indexed = [(i + 1, r) for i, r in enumerate(raw) if any(c.strip() for c in r)]
    if not indexed:
        return [], []

    header = _detect_header(indexed[0][1])
    if header:
        return _parse_by_map(indexed[1:], header)

    m = _detect_columns([r for _, r in indexed])
    if not m:
        return [], ["не удалось определить столбцы. Добавьте первой строкой заголовок: "
                    "Название | Ведущий | Мест | Описание"]
    return _parse_by_map(indexed, m)


def parse_polls(data: bytes, ext: str):
    """Строки → [(question, [options...])]. Формат: A=вопрос, B,C,D…=варианты."""
    result, errors = [], []
    for i, row in enumerate(_rows(data, ext), 1):
        cells = [c for c in row if c != ""]
        if not cells:
            continue
        # пропускаем строку-заголовок вида «Вопрос | Вариант | …»
        if i == 1 and cells[0].strip().lower() in ("вопрос", "question"):
            continue
        question, options = cells[0], cells[1:]
        if len(options) < 2:
            errors.append(f"строка {i}: у «{question[:30]}» меньше 2 вариантов")
            continue
        result.append((question, options))
    return result, errors
