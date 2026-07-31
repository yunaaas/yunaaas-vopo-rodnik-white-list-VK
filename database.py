import aiosqlite
from typing import Optional


class EventDatabase:
    def __init__(self, db_path: str):
        self.db_path = db_path

    async def init_db(self):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    event_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_name TEXT NOT NULL,
                    event_description TEXT NOT NULL,
                    event_type TEXT NOT NULL
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS event_options (
                    option_id  INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id   INTEGER,
                    option_text TEXT NOT NULL,
                    FOREIGN KEY(event_id) REFERENCES events(event_id)
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS workshops (
                    workshop_id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id             INTEGER,
                    workshop_name        TEXT NOT NULL,
                    workshop_description TEXT NOT NULL,
                    instructor           TEXT NOT NULL,
                    max_participants     INTEGER NOT NULL,
                    current_participants INTEGER DEFAULT 0,
                    FOREIGN KEY(event_id) REFERENCES events(event_id)
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS responses (
                    response_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id      INTEGER,
                    user_name     TEXT,
                    group_number  TEXT,
                    option_id     INTEGER,
                    custom_text   TEXT,
                    response_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(event_id) REFERENCES events(event_id),
                    FOREIGN KEY(option_id) REFERENCES event_options(option_id)
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS workshop_registrations (
                    registration_id   INTEGER PRIMARY KEY AUTOINCREMENT,
                    workshop_id       INTEGER,
                    user_name         TEXT,
                    group_number      TEXT,
                    registration_time DATETIME DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(workshop_id) REFERENCES workshops(workshop_id)
                )
            """)

            # ── Миграция под VK-бота: таблица пользователей и колонки vk_id ──
            await db.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    vk_id        INTEGER PRIMARY KEY,
                    name         TEXT NOT NULL,
                    group_number TEXT NOT NULL
                )
            """)
            for table in ("responses", "workshop_registrations"):
                cur = await db.execute(f"PRAGMA table_info({table})")
                cols = [r[1] for r in await cur.fetchall()]
                if "vk_id" not in cols:
                    await db.execute(f"ALTER TABLE {table} ADD COLUMN vk_id INTEGER")

            await db.commit()

    # ── Events ──────────────────────────────────────────────────────────────

    async def add_event(self, name: str, description: str, event_type: str) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "INSERT INTO events (event_name, event_description, event_type) VALUES (?,?,?)",
                (name, description, event_type),
            )
            await db.commit()
            return cur.lastrowid

    async def get_all_events(self) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM events ORDER BY event_id DESC")
            return [dict(r) for r in await cur.fetchall()]

    async def get_unparticipated_events(self, vk_id: int) -> list:
        """События, в которых пользователь ещё НЕ участвовал (голос/ответ/запись)."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT * FROM events e
                   WHERE NOT EXISTS (
                       SELECT 1 FROM responses r
                       WHERE r.event_id = e.event_id AND r.vk_id = ?
                   )
                   AND NOT EXISTS (
                       SELECT 1 FROM workshop_registrations wr
                       JOIN workshops w ON wr.workshop_id = w.workshop_id
                       WHERE w.event_id = e.event_id AND wr.vk_id = ?
                   )
                   ORDER BY e.event_id DESC""",
                (vk_id, vk_id),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_event_by_id(self, event_id: int) -> Optional[dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM events WHERE event_id=?", (event_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def delete_event(self, event_id: int):
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("SELECT workshop_id FROM workshops WHERE event_id=?", (event_id,))
            ws_ids = [r[0] for r in await cur.fetchall()]
            for wid in ws_ids:
                await db.execute("DELETE FROM workshop_registrations WHERE workshop_id=?", (wid,))
            await db.execute("DELETE FROM workshops WHERE event_id=?", (event_id,))
            await db.execute("DELETE FROM responses WHERE event_id=?", (event_id,))
            await db.execute("DELETE FROM event_options WHERE event_id=?", (event_id,))
            await db.execute("DELETE FROM events WHERE event_id=?", (event_id,))
            await db.commit()

    # ── Options ─────────────────────────────────────────────────────────────

    async def add_event_option(self, event_id: int, option_text: str) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "INSERT INTO event_options (event_id, option_text) VALUES (?,?)",
                (event_id, option_text),
            )
            await db.commit()
            return cur.lastrowid

    async def get_event_options(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM event_options WHERE event_id=?", (event_id,)
            )
            return [dict(r) for r in await cur.fetchall()]

    # ── Workshops ────────────────────────────────────────────────────────────

    async def add_workshop(
        self, event_id: int, name: str, description: str, instructor: str, max_participants: int
    ) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                """INSERT INTO workshops
                   (event_id, workshop_name, workshop_description, instructor, max_participants)
                   VALUES (?,?,?,?,?)""",
                (event_id, name, description, instructor, max_participants),
            )
            await db.commit()
            return cur.lastrowid

    async def get_workshops_by_event(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM workshops WHERE event_id=?", (event_id,))
            return [dict(r) for r in await cur.fetchall()]

    async def get_workshop(self, workshop_id: int) -> Optional[dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT w.*, e.event_name FROM workshops w
                   JOIN events e ON w.event_id = e.event_id
                   WHERE w.workshop_id=?""",
                (workshop_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_workshops_with_slots(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT *, (max_participants - current_participants) AS available_slots
                   FROM workshops WHERE event_id=?""",
                (event_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def is_registered_for_workshop(self, workshop_id: int, user_name: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT 1 FROM workshop_registrations WHERE workshop_id=? AND user_name=?",
                (workshop_id, user_name),
            )
            return await cur.fetchone() is not None

    async def is_registered_for_event(self, event_id: int, user_name: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                """SELECT 1 FROM workshop_registrations wr
                   JOIN workshops w ON wr.workshop_id = w.workshop_id
                   WHERE w.event_id=? AND wr.user_name=?""",
                (event_id, user_name),
            )
            return await cur.fetchone() is not None

    async def register_for_workshop(self, workshop_id: int, user_name: str, group_number: str) -> bool:
        # Атомарно: место занимается ТОЛЬКО если current < max — без гонки «13 из 12».
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                """UPDATE workshops SET current_participants = current_participants + 1
                   WHERE workshop_id=? AND current_participants < max_participants""",
                (workshop_id,),
            )
            if cur.rowcount == 0:
                await db.commit()
                return False
            await db.execute(
                "INSERT INTO workshop_registrations (workshop_id, user_name, group_number) VALUES (?,?,?)",
                (workshop_id, user_name, group_number),
            )
            await db.commit()
            return True

    async def get_workshop_participants(self, workshop_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM workshop_registrations WHERE workshop_id=? ORDER BY registration_time",
                (workshop_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    # ── Voting ───────────────────────────────────────────────────────────────

    async def has_user_voted(self, event_id: int, user_name: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT 1 FROM responses WHERE event_id=? AND user_name=?",
                (event_id, user_name),
            )
            return await cur.fetchone() is not None

    async def add_vote_response(
        self, event_id: int, user_name: str, group_number: str, option_id: int
    ):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO responses (event_id, user_name, group_number, option_id) VALUES (?,?,?,?)",
                (event_id, user_name, group_number, option_id),
            )
            await db.commit()

    async def add_open_vote_response(
        self, event_id: int, user_name: str, group_number: str, custom_text: str
    ):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO responses (event_id, user_name, group_number, custom_text) VALUES (?,?,?,?)",
                (event_id, user_name, group_number, custom_text),
            )
            await db.commit()

    async def get_vote_results(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT eo.option_text, COUNT(r.response_id) AS vote_count
                   FROM event_options eo
                   LEFT JOIN responses r ON eo.option_id = r.option_id
                   WHERE eo.event_id=?
                   GROUP BY eo.option_id, eo.option_text
                   ORDER BY vote_count DESC""",
                (event_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_vote_responses_detail(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT r.user_name, r.group_number, eo.option_text, r.response_time
                   FROM responses r
                   LEFT JOIN event_options eo ON r.option_id = eo.option_id
                   WHERE r.event_id=?
                   ORDER BY r.response_time""",
                (event_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_open_vote_responses(self, event_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT user_name, group_number, custom_text, response_time
                   FROM responses WHERE event_id=? ORDER BY response_time""",
                (event_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_total_voters(self, event_id: int) -> int:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT COUNT(*) FROM responses WHERE event_id=?", (event_id,)
            )
            row = await cur.fetchone()
            return row[0] if row else 0

    async def get_user_registrations(self, user_name: str) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT wr.registration_time, w.workshop_name, w.instructor,
                          e.event_name, e.event_id, w.workshop_id
                   FROM workshop_registrations wr
                   JOIN workshops w ON wr.workshop_id = w.workshop_id
                   JOIN events    e ON w.event_id     = e.event_id
                   WHERE wr.user_name = ?
                   ORDER BY wr.registration_time DESC""",
                (user_name,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_user_votes(self, user_name: str) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT r.response_time, r.custom_text, e.event_name, e.event_id, e.event_type,
                          eo.option_text
                   FROM responses r
                   JOIN events e ON r.event_id = e.event_id
                   LEFT JOIN event_options eo ON r.option_id = eo.option_id
                   WHERE r.user_name = ?
                   ORDER BY r.response_time DESC""",
                (user_name,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_all_registrations(self) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT
                       wr.user_name,
                       wr.group_number,
                       wr.registration_time,
                       w.workshop_name,
                       w.instructor,
                       w.max_participants,
                       w.current_participants,
                       e.event_name,
                       e.event_id,
                       w.workshop_id
                   FROM workshop_registrations wr
                   JOIN workshops w  ON wr.workshop_id = w.workshop_id
                   JOIN events    e  ON w.event_id     = e.event_id
                   ORDER BY CAST(wr.group_number AS INTEGER), wr.user_name"""
            )
            return [dict(r) for r in await cur.fetchall()]

    # ── VK-бот: пользователи и участие с дедупликацией по vk_id ──────────────

    async def upsert_user(self, vk_id: int, name: str, group_number: str):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """INSERT INTO users (vk_id, name, group_number) VALUES (?,?,?)
                   ON CONFLICT(vk_id) DO UPDATE SET name=excluded.name,
                                                    group_number=excluded.group_number""",
                (vk_id, name, group_number),
            )
            await db.commit()

    async def get_user(self, vk_id: int) -> Optional[dict]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT * FROM users WHERE vk_id=?", (vk_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def has_user_voted_vk(self, event_id: int, vk_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT 1 FROM responses WHERE event_id=? AND vk_id=?", (event_id, vk_id)
            )
            return await cur.fetchone() is not None

    async def add_vote_response_vk(
        self, event_id: int, vk_id: int, user_name: str, group_number: str, option_id: int
    ):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO responses (event_id, vk_id, user_name, group_number, option_id) VALUES (?,?,?,?,?)",
                (event_id, vk_id, user_name, group_number, option_id),
            )
            await db.commit()

    async def add_open_vote_response_vk(
        self, event_id: int, vk_id: int, user_name: str, group_number: str, custom_text: str
    ):
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                "INSERT INTO responses (event_id, vk_id, user_name, group_number, custom_text) VALUES (?,?,?,?,?)",
                (event_id, vk_id, user_name, group_number, custom_text),
            )
            await db.commit()

    async def is_registered_for_workshop_vk(self, workshop_id: int, vk_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                "SELECT 1 FROM workshop_registrations WHERE workshop_id=? AND vk_id=?",
                (workshop_id, vk_id),
            )
            return await cur.fetchone() is not None

    async def is_registered_for_event_vk(self, event_id: int, vk_id: int) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                """SELECT 1 FROM workshop_registrations wr
                   JOIN workshops w ON wr.workshop_id = w.workshop_id
                   WHERE w.event_id=? AND wr.vk_id=?""",
                (event_id, vk_id),
            )
            return await cur.fetchone() is not None

    async def register_for_workshop_vk(
        self, workshop_id: int, vk_id: int, user_name: str, group_number: str
    ) -> bool:
        # Атомарно: место занимается ТОЛЬКО если current < max — без гонки «13 из 12».
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute(
                """UPDATE workshops SET current_participants = current_participants + 1
                   WHERE workshop_id=? AND current_participants < max_participants""",
                (workshop_id,),
            )
            if cur.rowcount == 0:  # мест нет — счётчик не тронут
                await db.commit()
                return False
            await db.execute(
                "INSERT INTO workshop_registrations (workshop_id, vk_id, user_name, group_number) VALUES (?,?,?,?)",
                (workshop_id, vk_id, user_name, group_number),
            )
            await db.commit()
            return True

    async def get_user_registrations_vk(self, vk_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT wr.registration_time, w.workshop_name, w.workshop_description,
                          w.instructor, e.event_name, e.event_id, w.workshop_id
                   FROM workshop_registrations wr
                   JOIN workshops w ON wr.workshop_id = w.workshop_id
                   JOIN events    e ON w.event_id     = e.event_id
                   WHERE wr.vk_id = ?
                   ORDER BY wr.registration_time DESC""",
                (vk_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_user_votes_vk(self, vk_id: int) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT r.response_time, r.custom_text, e.event_name, e.event_id, e.event_type,
                          eo.option_text
                   FROM responses r
                   JOIN events e ON r.event_id = e.event_id
                   LEFT JOIN event_options eo ON r.option_id = eo.option_id
                   WHERE r.vk_id = ?
                   ORDER BY r.response_time DESC""",
                (vk_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    # ── VK-бот: расширенная админка ─────────────────────────────────────────

    async def get_all_users(self) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM users ORDER BY CAST(group_number AS INTEGER), name"
            )
            return [dict(r) for r in await cur.fetchall()]

    async def search_users(self, query: str, limit: int = 30) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM users WHERE name LIKE ? ORDER BY name LIMIT ?",
                (f"%{query}%", limit),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def update_user_group(self, vk_id: int, group_number: str):
        """Сменить отряд в профиле и во всех прошлых записях/голосах пользователя."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("UPDATE users SET group_number=? WHERE vk_id=?", (group_number, vk_id))
            await db.execute("UPDATE responses SET group_number=? WHERE vk_id=?", (group_number, vk_id))
            await db.execute(
                "UPDATE workshop_registrations SET group_number=? WHERE vk_id=?", (group_number, vk_id)
            )
            await db.commit()

    async def update_user_name(self, vk_id: int, name: str):
        """Сменить имя в профиле и во всех прошлых записях/ответах пользователя."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("UPDATE users SET name=? WHERE vk_id=?", (name, vk_id))
            await db.execute("UPDATE responses SET user_name=? WHERE vk_id=?", (name, vk_id))
            await db.execute(
                "UPDATE workshop_registrations SET user_name=? WHERE vk_id=?", (name, vk_id)
            )
            await db.commit()

    async def get_all_workshops(self) -> list:
        """Все мастер-классы лагеря со свободными местами и названием события."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT w.workshop_id, w.workshop_name, w.instructor,
                          w.max_participants, w.current_participants,
                          (w.max_participants - w.current_participants) AS available_slots,
                          e.event_name, e.event_id
                   FROM workshops w
                   JOIN events e ON w.event_id = e.event_id
                   ORDER BY e.event_name, w.workshop_name"""
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_squad_counts(self) -> list:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """SELECT group_number, COUNT(*) AS cnt FROM users
                   GROUP BY group_number ORDER BY CAST(group_number AS INTEGER)"""
            )
            return [dict(r) for r in await cur.fetchall()]

    async def get_counts(self) -> dict:
        """Сводные счётчики для общей статистики."""
        async with aiosqlite.connect(self.db_path) as db:
            async def scalar(sql):
                cur = await db.execute(sql)
                row = await cur.fetchone()
                return row[0] if row else 0

            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT event_type, COUNT(*) AS c FROM events GROUP BY event_type")
            by_type = {r["event_type"]: r["c"] for r in await cur.fetchall()}

            return {
                "users": await scalar("SELECT COUNT(*) FROM users"),
                "events": await scalar("SELECT COUNT(*) FROM events"),
                "events_by_type": by_type,
                "votes": await scalar("SELECT COUNT(*) FROM responses WHERE option_id IS NOT NULL"),
                "open_answers": await scalar("SELECT COUNT(*) FROM responses WHERE custom_text IS NOT NULL"),
                "registrations": await scalar("SELECT COUNT(*) FROM workshop_registrations"),
                "workshops": await scalar("SELECT COUNT(*) FROM workshops"),
            }

    async def get_event_participation(self) -> list:
        """По каждому событию: тип и число участников (голоса/ответы/записи)."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT event_id, event_name, event_type FROM events ORDER BY event_id DESC")
            events = [dict(r) for r in await cur.fetchall()]
            for ev in events:
                if ev["event_type"] in ("vote", "open_vote"):
                    c = await db.execute("SELECT COUNT(*) FROM responses WHERE event_id=?", (ev["event_id"],))
                else:
                    c = await db.execute(
                        """SELECT COUNT(*) FROM workshop_registrations wr
                           JOIN workshops w ON wr.workshop_id=w.workshop_id
                           WHERE w.event_id=?""",
                        (ev["event_id"],),
                    )
                row = await c.fetchone()
                ev["participants"] = row[0] if row else 0
            return events
