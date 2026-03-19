"""
Модуль для работы с базой данных SQLite.
Хранит историю отправок, подписчиков, списки постов и план публикаций.
"""

import json
import sqlite3
from datetime import date, datetime
from typing import Dict, List, Optional

from config import DATABASE_PATH, TIMEZONE, logger


class Database:
    """Класс для работы с базой данных."""

    def __init__(self, db_path: str = DATABASE_PATH):
        self.db_path = db_path
        self.init_database()

    def init_database(self):
        """Создание таблиц, если их нет."""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()

            # История отправок (legacy + аудит)
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS message_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id INTEGER,
                    message_title TEXT NOT NULL,
                    sent_date DATE NOT NULL,
                    sent_datetime TIMESTAMP NOT NULL,
                    channel_id INTEGER NOT NULL,
                    success BOOLEAN NOT NULL,
                    error_message TEXT
                )
                """
            )

            # Подписчики weekly-рассылки
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS subscribers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER UNIQUE NOT NULL,
                    username TEXT,
                    first_name TEXT,
                    last_name TEXT,
                    subscribed_at TIMESTAMP NOT NULL,
                    is_active BOOLEAN DEFAULT 1,
                    last_sent_schedule TIMESTAMP
                )
                """
            )

            # Списки контента
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS post_lists (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT UNIQUE NOT NULL,
                    posts_per_day INTEGER NOT NULL DEFAULT 3,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )

            # Элементы списка постов
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS post_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_list_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    markdown_text TEXT NOT NULL,
                    photo_name TEXT,
                    frequency_per_month INTEGER NOT NULL,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    FOREIGN KEY (post_list_id) REFERENCES post_lists(id)
                )
                """
            )

            # Привязка каналов к спискам
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS channel_bindings (
                    channel_id INTEGER PRIMARY KEY,
                    post_list_id INTEGER NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    FOREIGN KEY (post_list_id) REFERENCES post_lists(id)
                )
                """
            )

            # План публикаций (snapshot)
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS planned_schedule (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    post_list_id INTEGER NOT NULL,
                    schedule_date DATE NOT NULL,
                    schedule_time TEXT NOT NULL,
                    slot_index INTEGER NOT NULL,
                    post_item_id INTEGER,
                    post_title TEXT,
                    markdown_text TEXT,
                    photo_name TEXT,
                    status TEXT NOT NULL DEFAULT 'planned',
                    sent_at TIMESTAMP,
                    error_message TEXT,
                    created_at TIMESTAMP NOT NULL,
                    UNIQUE(channel_id, schedule_date, schedule_time),
                    FOREIGN KEY (post_list_id) REFERENCES post_lists(id),
                    FOREIGN KEY (post_item_id) REFERENCES post_items(id)
                )
                """
            )

            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_message_id
                ON message_history(message_id)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_sent_date
                ON message_history(sent_date)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_user_id
                ON subscribers(user_id)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_post_items_list
                ON post_items(post_list_id, is_active)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_planned_lookup
                ON planned_schedule(channel_id, schedule_date, schedule_time)
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_planned_week
                ON planned_schedule(post_list_id, schedule_date)
                """
            )

            conn.commit()
            logger.info("База данных инициализирована")

    def _now_str(self) -> str:
        return datetime.now(TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")

    # -----------------------------
    # Контент: списки и посты
    # -----------------------------
    def create_post_list(self, name: str, posts_per_day: int) -> int:
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO post_lists (name, posts_per_day, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), posts_per_day, now, now),
            )
            conn.commit()
            return cursor.lastrowid

    def get_post_list_by_name(self, name: str) -> Optional[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, name, posts_per_day, created_at, updated_at
                FROM post_lists
                WHERE name = ?
                """,
                (name.strip(),),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "name": row[1],
                "posts_per_day": row[2],
                "created_at": row[3],
                "updated_at": row[4],
            }

    def get_post_list_by_id(self, post_list_id: int) -> Optional[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, name, posts_per_day, created_at, updated_at
                FROM post_lists
                WHERE id = ?
                """,
                (post_list_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "name": row[1],
                "posts_per_day": row[2],
                "created_at": row[3],
                "updated_at": row[4],
            }

    def get_post_lists(self) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, name, posts_per_day, created_at, updated_at
                FROM post_lists
                ORDER BY name ASC
                """
            )
            rows = cursor.fetchall()
            return [
                {
                    "id": row[0],
                    "name": row[1],
                    "posts_per_day": row[2],
                    "created_at": row[3],
                    "updated_at": row[4],
                }
                for row in rows
            ]

    def upsert_post_list(self, name: str, posts_per_day: int) -> int:
        existing = self.get_post_list_by_name(name)
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            if existing:
                cursor.execute(
                    """
                    UPDATE post_lists
                    SET posts_per_day = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (posts_per_day, now, existing["id"]),
                )
                conn.commit()
                return existing["id"]
            cursor.execute(
                """
                INSERT INTO post_lists (name, posts_per_day, created_at, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), posts_per_day, now, now),
            )
            conn.commit()
            return cursor.lastrowid

    def replace_post_items(self, post_list_id: int, items: List[Dict]):
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM post_items WHERE post_list_id = ?",
                (post_list_id,),
            )
            for item in items:
                cursor.execute(
                    """
                    INSERT INTO post_items (
                        post_list_id, title, markdown_text, photo_name, frequency_per_month,
                        is_active, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?)
                    """,
                    (
                        post_list_id,
                        item["title"],
                        item["markdown_text"],
                        item.get("photo_name"),
                        int(item["frequency_per_month"]),
                        now,
                        now,
                    ),
                )
            cursor.execute(
                """
                UPDATE post_lists
                SET updated_at = ?
                WHERE id = ?
                """,
                (now, post_list_id),
            )
            conn.commit()

    def get_post_items(self, post_list_id: int, include_inactive: bool = False) -> List[Dict]:
        query = """
            SELECT id, post_list_id, title, markdown_text, photo_name, frequency_per_month, is_active
            FROM post_items
            WHERE post_list_id = ?
        """
        params: List = [post_list_id]
        if not include_inactive:
            query += " AND is_active = 1"
        query += " ORDER BY id ASC"

        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(query, params)
            rows = cursor.fetchall()
            return [
                {
                    "id": row[0],
                    "post_list_id": row[1],
                    "title": row[2],
                    "markdown_text": row[3],
                    "photo_name": row[4],
                    "frequency_per_month": row[5],
                    "is_active": bool(row[6]),
                }
                for row in rows
            ]

    # -----------------------------
    # Привязки каналов к спискам
    # -----------------------------
    def bind_channel_to_post_list(self, channel_id: int, post_list_id: int):
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO channel_bindings (channel_id, post_list_id, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(channel_id) DO UPDATE SET
                    post_list_id = excluded.post_list_id,
                    updated_at = excluded.updated_at
                """,
                (channel_id, post_list_id, now),
            )
            conn.commit()

    def get_channel_binding(self, channel_id: int) -> Optional[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT channel_id, post_list_id, updated_at
                FROM channel_bindings
                WHERE channel_id = ?
                """,
                (channel_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {"channel_id": row[0], "post_list_id": row[1], "updated_at": row[2]}

    def get_all_channel_bindings(self) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT channel_id, post_list_id, updated_at
                FROM channel_bindings
                ORDER BY channel_id ASC
                """
            )
            rows = cursor.fetchall()
            return [
                {"channel_id": row[0], "post_list_id": row[1], "updated_at": row[2]}
                for row in rows
            ]

    def get_channels_for_post_list(self, post_list_id: int) -> List[int]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT channel_id
                FROM channel_bindings
                WHERE post_list_id = ?
                ORDER BY channel_id ASC
                """,
                (post_list_id,),
            )
            return [row[0] for row in cursor.fetchall()]

    # -----------------------------
    # План публикаций (snapshot)
    # -----------------------------
    def clear_weekly_schedule(self, channel_id: int, week_start_date: date, week_end_date: date):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                DELETE FROM planned_schedule
                WHERE channel_id = ?
                  AND schedule_date >= ?
                  AND schedule_date <= ?
                """,
                (
                    channel_id,
                    week_start_date.strftime("%Y-%m-%d"),
                    week_end_date.strftime("%Y-%m-%d"),
                ),
            )
            conn.commit()

    def save_weekly_schedule_rows(self, rows: List[Dict]):
        """
        rows fields:
        channel_id, post_list_id, schedule_date (date), schedule_time (HH:MM),
        slot_index, post_item_id, post_title, markdown_text, photo_name
        """
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO planned_schedule (
                        channel_id, post_list_id, schedule_date, schedule_time, slot_index,
                        post_item_id, post_title, markdown_text, photo_name,
                        status, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned', ?)
                    ON CONFLICT(channel_id, schedule_date, schedule_time) DO UPDATE SET
                        post_list_id = excluded.post_list_id,
                        slot_index = excluded.slot_index,
                        post_item_id = excluded.post_item_id,
                        post_title = excluded.post_title,
                        markdown_text = excluded.markdown_text,
                        photo_name = excluded.photo_name,
                        status = 'planned',
                        sent_at = NULL,
                        error_message = NULL,
                        created_at = excluded.created_at
                    """,
                    (
                        row["channel_id"],
                        row["post_list_id"],
                        row["schedule_date"].strftime("%Y-%m-%d"),
                        row["schedule_time"],
                        row["slot_index"],
                        row.get("post_item_id"),
                        row.get("post_title"),
                        row.get("markdown_text"),
                        row.get("photo_name"),
                        now,
                    ),
                )
            conn.commit()

    def get_scheduled_post(self, channel_id: int, schedule_date: date, schedule_time: str) -> Optional[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, channel_id, post_list_id, schedule_date, schedule_time, slot_index,
                       post_item_id, post_title, markdown_text, photo_name, status
                FROM planned_schedule
                WHERE channel_id = ? AND schedule_date = ? AND schedule_time = ?
                """,
                (channel_id, schedule_date.strftime("%Y-%m-%d"), schedule_time),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "channel_id": row[1],
                "post_list_id": row[2],
                "schedule_date": row[3],
                "schedule_time": row[4],
                "slot_index": row[5],
                "post_item_id": row[6],
                "post_title": row[7],
                "markdown_text": row[8],
                "photo_name": row[9],
                "status": row[10],
            }

    def get_schedule_for_channel_week(self, channel_id: int, week_start_date: date, week_end_date: date) -> List[Dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT channel_id, post_list_id, schedule_date, schedule_time, slot_index,
                       post_item_id, post_title, markdown_text, photo_name, status
                FROM planned_schedule
                WHERE channel_id = ?
                  AND schedule_date >= ?
                  AND schedule_date <= ?
                ORDER BY schedule_date ASC, schedule_time ASC
                """,
                (
                    channel_id,
                    week_start_date.strftime("%Y-%m-%d"),
                    week_end_date.strftime("%Y-%m-%d"),
                ),
            )
            rows = cursor.fetchall()
            return [
                {
                    "channel_id": row[0],
                    "post_list_id": row[1],
                    "schedule_date": row[2],
                    "schedule_time": row[3],
                    "slot_index": row[4],
                    "post_item_id": row[5],
                    "post_title": row[6],
                    "markdown_text": row[7],
                    "photo_name": row[8],
                    "status": row[9],
                }
                for row in rows
            ]

    def get_month_planned_counts(
        self,
        channel_id: int,
        post_list_id: int,
        month_start_date: date,
        month_end_date: date,
    ) -> Dict[int, int]:
        """
        Получить количество планирований каждого post_item в текущем месяце.
        """
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT post_item_id, COUNT(*)
                FROM planned_schedule
                WHERE channel_id = ?
                  AND post_list_id = ?
                  AND post_item_id IS NOT NULL
                  AND schedule_date >= ?
                  AND schedule_date <= ?
                GROUP BY post_item_id
                """,
                (
                    channel_id,
                    post_list_id,
                    month_start_date.strftime("%Y-%m-%d"),
                    month_end_date.strftime("%Y-%m-%d"),
                ),
            )
            rows = cursor.fetchall()
            return {row[0]: row[1] for row in rows}

    def get_posted_counts_for_week(
        self,
        channel_id: int,
        post_list_id: int,
        week_start_date: date,
        week_end_date: date,
    ) -> Dict[int, int]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT post_item_id, COUNT(*)
                FROM planned_schedule
                WHERE channel_id = ?
                  AND post_list_id = ?
                  AND post_item_id IS NOT NULL
                  AND schedule_date >= ?
                  AND schedule_date <= ?
                GROUP BY post_item_id
                """,
                (
                    channel_id,
                    post_list_id,
                    week_start_date.strftime("%Y-%m-%d"),
                    week_end_date.strftime("%Y-%m-%d"),
                ),
            )
            rows = cursor.fetchall()
            return {row[0]: row[1] for row in rows}

    def mark_schedule_sent(self, schedule_id: int):
        now = self._now_str()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE planned_schedule
                SET status = 'sent', sent_at = ?, error_message = NULL
                WHERE id = ?
                """,
                (now, schedule_id),
            )
            conn.commit()

    def mark_schedule_failed(self, schedule_id: int, error_message: str):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE planned_schedule
                SET status = 'error', error_message = ?
                WHERE id = ?
                """,
                (error_message, schedule_id),
            )
            conn.commit()

    def get_scheduled_post_for_datetime(self, channel_id: int, schedule_dt: datetime) -> Optional[Dict]:
        schedule_date = schedule_dt.date().strftime("%Y-%m-%d")
        schedule_time = schedule_dt.strftime("%H:%M")
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, channel_id, post_list_id, schedule_date, schedule_time, slot_index,
                       post_item_id, post_title, markdown_text, photo_name, status
                FROM planned_schedule
                WHERE channel_id = ? AND schedule_date = ? AND schedule_time = ?
                """,
                (channel_id, schedule_date, schedule_time),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "id": row[0],
                "channel_id": row[1],
                "post_list_id": row[2],
                "schedule_date": row[3],
                "schedule_time": row[4],
                "slot_index": row[5],
                "post_item_id": row[6],
                "post_title": row[7],
                "markdown_text": row[8],
                "photo_name": row[9],
                "status": row[10],
            }

    # -----------------------------
    # Legacy история отправок
    # -----------------------------
    def get_last_sent_date(self, message_id: int) -> Optional[date]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT MAX(sent_date)
                FROM message_history
                WHERE message_id = ? AND success = 1
                """,
                (message_id,),
            )
            result = cursor.fetchone()
            if result and result[0]:
                return datetime.strptime(result[0], "%Y-%m-%d").date()
            return None

    def get_today_sent_messages(self) -> List[int]:
        today = datetime.now(TIMEZONE).date()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT DISTINCT message_id
                FROM message_history
                WHERE sent_date = ? AND success = 1
                """,
                (today.strftime("%Y-%m-%d"),),
            )
            return [row[0] for row in cursor.fetchall() if row[0] is not None]

    def log_message_sent(
        self,
        message_id: Optional[int],
        message_title: str,
        channel_id: int,
        success: bool = True,
        error_message: Optional[str] = None,
    ):
        now = datetime.now(TIMEZONE)
        today = now.date()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO message_history
                (message_id, message_title, sent_date, sent_datetime, channel_id, success, error_message)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    message_title,
                    today.strftime("%Y-%m-%d"),
                    now.strftime("%Y-%m-%d %H:%M:%S"),
                    channel_id,
                    success,
                    error_message,
                ),
            )
            conn.commit()

    def get_message_statistics(self, message_id: int) -> dict:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM message_history
                WHERE message_id = ? AND success = 1
                """,
                (message_id,),
            )
            total_sent = cursor.fetchone()[0]

            cursor.execute(
                """
                SELECT MAX(sent_date)
                FROM message_history
                WHERE message_id = ? AND success = 1
                """,
                (message_id,),
            )
            last_sent = cursor.fetchone()[0]

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM message_history
                WHERE message_id = ? AND success = 0
                """,
                (message_id,),
            )
            errors = cursor.fetchone()[0]

            return {"total_sent": total_sent, "last_sent": last_sent, "errors": errors}

    # -----------------------------
    # Подписчики
    # -----------------------------
    def add_subscriber(
        self,
        user_id: int,
        username: str = None,
        first_name: str = None,
        last_name: str = None,
    ) -> bool:
        now = datetime.now(TIMEZONE)
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """
                    INSERT INTO subscribers
                    (user_id, username, first_name, last_name, subscribed_at, is_active)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (user_id, username, first_name, last_name, now.strftime("%Y-%m-%d %H:%M:%S")),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                cursor.execute(
                    """
                    UPDATE subscribers
                    SET is_active = 1, username = ?, first_name = ?, last_name = ?
                    WHERE user_id = ?
                    """,
                    (username, first_name, last_name, user_id),
                )
                conn.commit()
                return True

    def remove_subscriber(self, user_id: int) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE subscribers
                SET is_active = 0
                WHERE user_id = ?
                """,
                (user_id,),
            )
            conn.commit()
            return cursor.rowcount > 0

    def is_subscribed(self, user_id: int) -> bool:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT is_active
                FROM subscribers
                WHERE user_id = ?
                """,
                (user_id,),
            )
            result = cursor.fetchone()
            return bool(result and result[0] == 1)

    def get_active_subscribers(self) -> List[dict]:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT user_id, username, first_name, last_name, subscribed_at
                FROM subscribers
                WHERE is_active = 1
                ORDER BY subscribed_at DESC
                """
            )
            return [
                {
                    "user_id": row[0],
                    "username": row[1],
                    "first_name": row[2],
                    "last_name": row[3],
                    "subscribed_at": row[4],
                }
                for row in cursor.fetchall()
            ]

    def update_last_sent_schedule(self, user_id: int):
        now = datetime.now(TIMEZONE)
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                UPDATE subscribers
                SET last_sent_schedule = ?
                WHERE user_id = ?
                """,
                (now.strftime("%Y-%m-%d %H:%M:%S"), user_id),
            )
            conn.commit()

    def get_subscribers_count(self) -> int:
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM subscribers
                WHERE is_active = 1
                """
            )
            return cursor.fetchone()[0]

    # -----------------------------
    # Legacy migration helper
    # -----------------------------
    def ensure_default_list_from_messages_json(self, messages_file_path: str) -> Optional[int]:
        """
        Создать дефолтный список из legacy messages.json, если списков еще нет.
        """
        if self.get_post_lists():
            default = self.get_post_list_by_name("default")
            return default["id"] if default else None

        try:
            with open(messages_file_path, "r", encoding="utf-8") as f:
                raw_messages = json.load(f)
        except Exception as exc:
            logger.warning(f"Не удалось загрузить legacy messages.json: {exc}")
            return None

        post_list_id = self.upsert_post_list("default", posts_per_day=3)
        items: List[Dict] = []
        for msg in raw_messages:
            photos = msg.get("photos", [])
            photo_name = photos[0] if photos else None
            frequency_days = int(msg.get("frequency_days", 30))
            frequency_per_month = max(1, round(30 / max(1, frequency_days)))
            items.append(
                {
                    "title": msg.get("title", "Без названия"),
                    "markdown_text": msg.get("text", ""),
                    "photo_name": photo_name,
                    "frequency_per_month": frequency_per_month,
                }
            )

        self.replace_post_items(post_list_id, items)
        logger.info("Создан дефолтный список постов из legacy messages.json")
        return post_list_id

    def close(self):
        """Для совместимости API."""
        return None


db = Database()
