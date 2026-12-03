import secrets
import string
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import aiosqlite


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path

    @asynccontextmanager
    async def connect(self):
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.path, timeout=30) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("PRAGMA foreign_keys = ON")
            await db.execute("PRAGMA journal_mode = WAL")
            await db.execute("PRAGMA busy_timeout = 5000")
            yield db

    @staticmethod
    async def one(db, sql: str, args=()):
        async with db.execute(sql, args) as cur:
            return await cur.fetchone()

    async def init(self):
        async with self.connect() as db:
            await db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                user_name TEXT,
                username TEXT,
                registered_at TEXT NOT NULL,
                link_token TEXT NOT NULL UNIQUE,
                received_messages INTEGER NOT NULL DEFAULT 0,
                sent_messages INTEGER NOT NULL DEFAULT 0,
                invited_users INTEGER NOT NULL DEFAULT 0,
                referral_user_id INTEGER,
                balance INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS premium (
                user_id INTEGER PRIMARY KEY,
                started_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL,
                question_message_id INTEGER,
                sender_message_id INTEGER,
                notice_message_id INTEGER,
                content_type TEXT,
                text_content TEXT,
                file_id TEXT,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_users_registered ON users(registered_at);
            CREATE INDEX IF NOT EXISTS idx_users_token ON users(link_token);
            """)

            async with db.execute("PRAGMA table_info(users)") as cur:
                user_cols = {r["name"] for r in await cur.fetchall()}
            if "balance" not in user_cols:
                await db.execute("ALTER TABLE users ADD COLUMN balance INTEGER NOT NULL DEFAULT 0")

            async with db.execute("PRAGMA table_info(messages)") as cur:
                msg_cols = {r["name"] for r in await cur.fetchall()}
            for col_name, col_def in (
                ("sender_message_id", "INTEGER"),
                ("notice_message_id", "INTEGER"),
                ("content_type", "TEXT"),
                ("text_content", "TEXT"),
                ("file_id", "TEXT"),
                ("is_deleted", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in msg_cols:
                    await db.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")

            await db.commit()

    async def unique_token(self, db, length: int = 5) -> str:
        alphabet = string.ascii_letters + string.digits
        while True:
            token = "".join(secrets.choice(alphabet) for _ in range(length))
            if not await self.one(db, "SELECT 1 FROM users WHERE link_token=?", (token,)):
                return token

    async def token_exists(self, db, token: str) -> bool:
        row = await self.one(db, "SELECT 1 FROM users WHERE link_token=?", (token,))
        return row is not None

    async def get_or_create_user(self, user_id: int, user_name: str, username: str, referral_token: str = None):
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT * FROM users WHERE user_id=?", (user_id,))
            if row:
                await db.execute(
                    "UPDATE users SET user_name=?, username=? WHERE user_id=?",
                    (user_name, username, user_id),
                )
                await db.commit()
                return False, row["link_token"]

            ref_id = None
            if referral_token:
                ref = await self.one(db, "SELECT user_id FROM users WHERE link_token=?", (referral_token,))
                if ref and ref["user_id"] != user_id:
                    ref_id = ref["user_id"]

            token = await self.unique_token(db, length=5)
            await db.execute("""
                INSERT INTO users (user_id, user_name, username, registered_at, link_token, referral_user_id)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (user_id, user_name, username, now_iso(), token, ref_id))

            if ref_id:
                await db.execute("UPDATE users SET invited_users = invited_users + 1 WHERE user_id=?", (ref_id,))

            await db.commit()
            return True, token

    async def get_user(self, uid: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM users WHERE user_id=?", (uid,))

    async def get_user_by_token(self, token: str):
        if not token:
            return None
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM users WHERE link_token=?", (token,))

    async def set_custom_token(self, uid: int, token: str) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            if await self.token_exists(db, token):
                return False
            await db.execute("UPDATE users SET link_token=? WHERE user_id=?", (token, uid))
            await db.commit()
            return True

    async def change_token(self, uid: int) -> str:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            token = await self.unique_token(db, length=5)
            await db.execute("UPDATE users SET link_token=? WHERE user_id=?", (token, uid))
            await db.commit()
            return token

    async def add_delivered_question(
        self,
        sender_id: int,
        recipient_id: int,
        sender_message_id: int,
        question_message_id: int,
        notice_message_id: int = None,
        content_type: str = None,
        text_content: str = None,
        file_id: str = None,
    ) -> int:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            cur = await db.execute("""
                INSERT INTO messages (
                    sender_id, recipient_id, sender_message_id,
                    question_message_id, notice_message_id,
                    content_type, text_content, file_id,
                    is_deleted, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """, (
                sender_id,
                recipient_id,
                sender_message_id,
                question_message_id,
                notice_message_id,
                content_type,
                text_content,
                file_id,
                now_iso(),
            ))
            qid = cur.lastrowid
            await cur.close()

            await db.execute("UPDATE users SET sent_messages = sent_messages + 1 WHERE user_id=?", (sender_id,))
            await db.execute("UPDATE users SET received_messages = received_messages + 1 WHERE user_id=?", (recipient_id,))
            await db.commit()
            return qid

    async def update_sender_message_id(self, qid: int, sender_message_id: int):
        async with self.connect() as db:
            await db.execute(
                "UPDATE messages SET sender_message_id=? WHERE id=?",
                (sender_message_id, qid),
            )
            await db.commit()

    async def mark_deleted(self, qid: int):
        async with self.connect() as db:
            await db.execute(
                "UPDATE messages SET is_deleted=1 WHERE id=?",
                (qid,),
            )
            await db.commit()

    async def mark_restored(self, qid: int, question_message_id: int, notice_message_id: int = None):
        async with self.connect() as db:
            await db.execute(
                "UPDATE messages SET is_deleted=0, question_message_id=?, notice_message_id=? WHERE id=?",
                (question_message_id, notice_message_id, qid),
            )
            await db.commit()

    async def get_message(self, qid: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM messages WHERE id=?", (qid,))

    async def get_premium_info(self, uid: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM premium WHERE user_id=?", (uid,))

    async def is_premium(self, uid: int) -> bool:
        row = await self.get_premium_info(uid)
        if not row:
            return False
        try:
            start = datetime.fromisoformat(row["started_at"])
            end = datetime.fromisoformat(row["expires_at"])
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            return start <= datetime.now(timezone.utc) < end
        except (ValueError, TypeError):
            return False

    async def grant_premium(self, uid: int, days: int):
        if days <= 0:
            raise ValueError("Число дней должно быть положительным.")
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            if not await self.one(db, "SELECT 1 FROM users WHERE user_id=?", (uid,)):
                raise ValueError("Пользователь ещё не зарегистрирован в боте.")

            old_row = await self.one(db, "SELECT expires_at FROM premium WHERE user_id=?", (uid,))
            now = datetime.now(timezone.utc)
            end = now
            if old_row:
                try:
                    old = datetime.fromisoformat(old_row["expires_at"])
                    if old.tzinfo is None:
                        old = old.replace(tzinfo=timezone.utc)
                    end = max(now, old)
                except ValueError:
                    end = now
            end += timedelta(days=days)

            await db.execute("""
                INSERT INTO premium(user_id, started_at, expires_at) VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET started_at=excluded.started_at, expires_at=excluded.expires_at
            """, (uid, now.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")))
            await db.commit()

    async def revoke_premium(self, uid: int):
        async with self.connect() as db:
            await db.execute("DELETE FROM premium WHERE user_id=?", (uid,))
            await db.commit()

    async def stats(self):
        now = datetime.now(timezone.utc)
        times = (
            now.replace(hour=0, minute=0, second=0, microsecond=0),
            now - timedelta(days=7),
            now - timedelta(days=30),
        )
        async with self.connect() as db:
            row = await self.one(db, """
                SELECT 
                    COUNT(*) AS total,
                    COALESCE(SUM(registered_at >= ?), 0) AS today,
                    COALESCE(SUM(registered_at >= ?), 0) AS week,
                    COALESCE(SUM(registered_at >= ?), 0) AS month 
                FROM users
            """, tuple(t.isoformat(timespec="seconds") for t in times))
            return dict(row)

    async def all_user_ids(self):
        async with self.connect() as db:
            async with db.execute("SELECT user_id FROM users") as cur:
                return [r["user_id"] for r in await cur.fetchall()]
