import secrets
import string
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
import aiosqlite


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _period_since(period: str) -> str | None:
    """Возвращает ISO-дату начала периода или None для 'all'."""
    now = datetime.now(timezone.utc)
    if period == "day":
        dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        dt = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "month":
        dt = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    elif period == "all":
        return None
    else:
        return None
    return dt.isoformat(timespec="seconds")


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
                balance REAL NOT NULL DEFAULT 0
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
            CREATE TABLE IF NOT EXISTS pending_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sender_id INTEGER NOT NULL,
                recipient_id INTEGER NOT NULL,
                sender_message_id INTEGER,
                content_type TEXT,
                text_content TEXT,
                file_id TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                days INTEGER NOT NULL,
                price REAL NOT NULL,
                method TEXT NOT NULL,
                status TEXT NOT NULL,
                invoice_id INTEGER,
                external_id TEXT,
                pay_url TEXT,
                receipt_file_id TEXT,
                receipt_type TEXT,
                comment TEXT,
                handled_by INTEGER,
                created_at TEXT NOT NULL,
                paid_at TEXT
            );
            CREATE TABLE IF NOT EXISTS referral_rewards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                buyer_id INTEGER NOT NULL,
                referrer_id INTEGER NOT NULL,
                level INTEGER NOT NULL,
                percent REAL NOT NULL,
                amount REAL NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_users_registered ON users(registered_at);
            CREATE INDEX IF NOT EXISTS idx_users_token ON users(link_token);
            CREATE INDEX IF NOT EXISTS idx_users_referral ON users(referral_user_id);
            CREATE INDEX IF NOT EXISTS idx_pending_recipient ON pending_messages(recipient_id);
            CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);
            CREATE INDEX IF NOT EXISTS idx_ref_rewards_referrer ON referral_rewards(referrer_id);
            """)

            async with db.execute("PRAGMA table_info(users)") as cur:
                user_cols = {r["name"] for r in await cur.fetchall()}
            if "balance" not in user_cols:
                await db.execute("ALTER TABLE users ADD COLUMN balance REAL NOT NULL DEFAULT 0")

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

            async with db.execute("PRAGMA table_info(orders)") as cur:
                order_cols = {r["name"] for r in await cur.fetchall()}
            if "external_id" not in order_cols:
                await db.execute("ALTER TABLE orders ADD COLUMN external_id TEXT")

            # --- Миграции: жалобы, блокировки, кредиты, рейтинг ---
            async with db.execute("PRAGMA table_info(users)") as cur:
                user_cols = {r["name"] for r in await cur.fetchall()}
            for col_name, col_def in (
                ("complaints_count", "INTEGER NOT NULL DEFAULT 0"),
                ("is_banned", "INTEGER NOT NULL DEFAULT 0"),
                ("replies_sent", "INTEGER NOT NULL DEFAULT 0"),
                ("reveal_credits", "INTEGER NOT NULL DEFAULT 0"),
                ("hide_from_rating", "INTEGER NOT NULL DEFAULT 0"),
                ("hide_exact", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in user_cols:
                    await db.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

            async with db.execute("PRAGMA table_info(messages)") as cur:
                msg_cols2 = {r["name"] for r in await cur.fetchall()}
            for col_name, col_def in (
                ("is_revealed", "INTEGER NOT NULL DEFAULT 0"),
                ("revealed_by", "INTEGER"),
            ):
                if col_name not in msg_cols2:
                    await db.execute(f"ALTER TABLE messages ADD COLUMN {col_name} {col_def}")

            await db.executescript("""
            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reporter_id INTEGER NOT NULL,
                target_id INTEGER NOT NULL,
                message_id INTEGER,
                reason TEXT,
                status TEXT NOT NULL DEFAULT 'pending',
                handled_by INTEGER,
                created_at TEXT NOT NULL,
                handled_at TEXT
            );
            CREATE TABLE IF NOT EXISTS user_blocks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                blocker_id INTEGER NOT NULL,
                blocked_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(blocker_id, blocked_id)
            );
            CREATE TABLE IF NOT EXISTS reveal_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                cost REAL NOT NULL DEFAULT 0,
                used_credit INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reply_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints(status);
            CREATE INDEX IF NOT EXISTS idx_user_blocks_pair ON user_blocks(blocker_id, blocked_id);
            CREATE INDEX IF NOT EXISTS idx_reveal_log_user ON reveal_log(user_id);
            CREATE INDEX IF NOT EXISTS idx_reply_events_user ON reply_events(user_id);
            CREATE INDEX IF NOT EXISTS idx_reply_events_created ON reply_events(created_at);
            """)

            await db.commit()

    # --- Пользователи ---

    async def unique_token(self, db, length: int = 5) -> str:
        alphabet = string.ascii_letters + string.digits
        while True:
            token = "".join(secrets.choice(alphabet) for _ in range(length))
            if not await self.one(db, "SELECT 1 FROM users WHERE link_token=?", (token,)):
                return token

    async def token_exists(self, db, token: str) -> bool:
        row = await self.one(db, "SELECT 1 FROM users WHERE link_token=?", (token,))
        return row is not None

    async def get_or_create_user(
        self,
        user_id: int,
        user_name: str,
        username: str,
        referral_token: str = None,
        free_reveal_credits: int = 0,
    ):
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
                INSERT INTO users (
                    user_id, user_name, username, registered_at, link_token,
                    referral_user_id, reveal_credits
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id, user_name, username, now_iso(), token, ref_id,
                max(0, int(free_reveal_credits)),
            ))

            if ref_id:
                await db.execute("UPDATE users SET invited_users = invited_users + 1 WHERE user_id=?", (ref_id,))

            await db.commit()
            return True, token

    async def get_user(self, uid: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM users WHERE user_id=?", (uid,))

    async def get_user_by_username(self, username: str):
        clean = username.lstrip("@").strip()
        if not clean:
            return None
        async with self.connect() as db:
            return await self.one(
                db,
                "SELECT * FROM users WHERE LOWER(username) = LOWER(?) LIMIT 1",
                (clean,),
            )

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

    async def spend_balance(self, uid: int, amount: float) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT balance FROM users WHERE user_id=?", (uid,))
            if not row or float(row["balance"]) < float(amount):
                return False
            new_bal = round(float(row["balance"]) - float(amount), 2)
            await db.execute("UPDATE users SET balance=? WHERE user_id=?", (new_bal, uid))
            await db.commit()
            return True

    async def adjust_balance(self, uid: int, mode: str, amount: float) -> tuple[float, float]:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT balance FROM users WHERE user_id=?", (uid,))
            if not row:
                raise ValueError("Пользователь не найден в базе данных.")
            old_bal = round(float(row["balance"]), 2)
            amt = float(amount)

            if mode == "add":
                if amt <= 0:
                    raise ValueError("Сумма добавления должна быть больше 0.")
                new_bal = round(old_bal + amt, 2)
            elif mode == "sub":
                if amt <= 0:
                    raise ValueError("Сумма списания должна быть больше 0.")
                new_bal = max(0.0, round(old_bal - amt, 2))
            elif mode == "set":
                if amt < 0:
                    raise ValueError("Баланс не может быть отрицательным.")
                new_bal = round(amt, 2)
            else:
                raise ValueError("Неизвестный режим изменения баланса.")

            await db.execute("UPDATE users SET balance=? WHERE user_id=?", (new_bal, uid))
            await db.commit()
            return old_bal, new_bal

    # --- Приватность рейтинга ---

    async def set_hide_from_rating(self, uid: int, hide: bool) -> bool:
        async with self.connect() as db:
            await db.execute(
                "UPDATE users SET hide_from_rating=? WHERE user_id=?",
                (1 if hide else 0, uid),
            )
            await db.commit()
            return hide

    async def set_hide_exact(self, uid: int, hide: bool) -> bool:
        async with self.connect() as db:
            await db.execute(
                "UPDATE users SET hide_exact=? WHERE user_id=?",
                (1 if hide else 0, uid),
            )
            await db.commit()
            return hide

    # --- Отложенные сообщения ---

    async def add_pending_message(
        self,
        sender_id: int,
        recipient_id: int,
        sender_message_id: int,
        content_type: str,
        text_content: str | None,
        file_id: str | None,
    ) -> int:
        async with self.connect() as db:
            cur = await db.execute("""
                INSERT INTO pending_messages (
                    sender_id, recipient_id, sender_message_id,
                    content_type, text_content, file_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (sender_id, recipient_id, sender_message_id, content_type, text_content, file_id, now_iso()))
            pid = cur.lastrowid
            await cur.close()
            await db.commit()
            return pid

    async def update_pending_sender_message_id(self, pid: int, sender_message_id: int):
        async with self.connect() as db:
            await db.execute(
                "UPDATE pending_messages SET sender_message_id=? WHERE id=?",
                (sender_message_id, pid),
            )
            await db.commit()

    async def get_pending_messages(self, recipient_id: int):
        async with self.connect() as db:
            async with db.execute(
                "SELECT * FROM pending_messages WHERE recipient_id=? ORDER BY id ASC",
                (recipient_id,),
            ) as cur:
                return await cur.fetchall()

    async def delete_pending_message(self, pid: int):
        async with self.connect() as db:
            await db.execute("DELETE FROM pending_messages WHERE id=?", (pid,))
            await db.commit()

    # --- Реферальная система ---

    async def apply_referral_rewards(
        self,
        order_id: int,
        buyer_id: int,
        price: float,
        referral_enabled: bool,
        levels_cfg: dict,
    ) -> list[dict]:
        if not referral_enabled or price <= 0:
            return []

        payouts = []
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            existing = await self.one(db, "SELECT 1 FROM referral_rewards WHERE order_id=?", (order_id,))
            if existing:
                return []

            visited = {buyer_id}
            current_uid = buyer_id

            for level in (1, 2, 3):
                row = await self.one(db, "SELECT referral_user_id FROM users WHERE user_id=?", (current_uid,))
                if not row or not row["referral_user_id"]:
                    break
                ref_id = row["referral_user_id"]
                if ref_id in visited:
                    break
                visited.add(ref_id)
                current_uid = ref_id

                lvl_info = levels_cfg.get(str(level), {})
                if not lvl_info.get("enabled", False):
                    continue
                percent = float(lvl_info.get("percent", 0))
                if percent <= 0:
                    continue

                reward = round(float(price) * percent / 100.0, 2)
                if reward <= 0:
                    continue

                await db.execute(
                    "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id=?",
                    (reward, ref_id),
                )
                await db.execute("""
                    INSERT INTO referral_rewards (order_id, buyer_id, referrer_id, level, percent, amount, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (order_id, buyer_id, ref_id, level, percent, reward, now_iso()))

                payouts.append({
                    "referrer_id": ref_id,
                    "level": level,
                    "percent": percent,
                    "amount": reward,
                })

            await db.commit()
        return payouts

    async def get_referral_stats(self, uid: int) -> dict:
        async with self.connect() as db:
            r1 = await self.one(db, "SELECT COUNT(*) AS c FROM users WHERE referral_user_id=?", (uid,))
            r2 = await self.one(db, """
                SELECT COUNT(*) AS c FROM users
                WHERE referral_user_id IN (SELECT user_id FROM users WHERE referral_user_id=?)
            """, (uid,))
            r3 = await self.one(db, """
                SELECT COUNT(*) AS c FROM users
                WHERE referral_user_id IN (
                    SELECT user_id FROM users
                    WHERE referral_user_id IN (SELECT user_id FROM users WHERE referral_user_id=?)
                )
            """, (uid,))
            earned = await self.one(db, """
                SELECT
                    COALESCE(SUM(amount), 0) AS total_earned,
                    COALESCE(SUM(CASE WHEN level=1 THEN amount ELSE 0 END), 0) AS e1,
                    COALESCE(SUM(CASE WHEN level=2 THEN amount ELSE 0 END), 0) AS e2,
                    COALESCE(SUM(CASE WHEN level=3 THEN amount ELSE 0 END), 0) AS e3
                FROM referral_rewards WHERE referrer_id=?
            """, (uid,))
            return {
                "l1_count": r1["c"] if r1 else 0,
                "l2_count": r2["c"] if r2 else 0,
                "l3_count": r3["c"] if r3 else 0,
                "total_earned": round(float(earned["total_earned"]), 2) if earned else 0.0,
                "l1_earned": round(float(earned["e1"]), 2) if earned else 0.0,
                "l2_earned": round(float(earned["e2"]), 2) if earned else 0.0,
                "l3_earned": round(float(earned["e3"]), 2) if earned else 0.0,
            }

    # --- Заказы ---

    async def create_order(
        self,
        user_id: int,
        days: int,
        price: float,
        method: str,
        status: str = "pending",
        invoice_id: int = None,
        external_id: str = None,
        pay_url: str = None,
        receipt_file_id: str = None,
        receipt_type: str = None,
        comment: str = None,
    ) -> int:
        paid_at = now_iso() if status == "paid" else None
        async with self.connect() as db:
            cur = await db.execute("""
                INSERT INTO orders (
                    user_id, days, price, method, status,
                    invoice_id, external_id, pay_url, receipt_file_id, receipt_type,
                    comment, created_at, paid_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id, days, price, method, status,
                invoice_id, external_id, pay_url, receipt_file_id, receipt_type,
                comment, now_iso(), paid_at,
            ))
            oid = cur.lastrowid
            await cur.close()
            await db.commit()
            return oid

    async def get_order(self, order_id: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM orders WHERE id=?", (order_id,))

    async def mark_order_paid(self, order_id: int, handled_by: int = None) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT status FROM orders WHERE id=?", (order_id,))
            if not row or row["status"] != "pending":
                return False
            await db.execute(
                "UPDATE orders SET status='paid', handled_by=?, paid_at=? WHERE id=?",
                (handled_by, now_iso(), order_id),
            )
            await db.commit()
            return True

    async def mark_order_status(self, order_id: int, new_status: str, handled_by: int = None) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT status FROM orders WHERE id=?", (order_id,))
            if not row or row["status"] != "pending":
                return False
            await db.execute(
                "UPDATE orders SET status=?, handled_by=? WHERE id=?",
                (new_status, handled_by, order_id),
            )
            await db.commit()
            return True

    async def payment_stats(self) -> dict:
        now = datetime.now(timezone.utc)
        t_today = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
        t_week = (now - timedelta(days=7)).isoformat(timespec="seconds")
        t_month = (now - timedelta(days=30)).isoformat(timespec="seconds")
        async with self.connect() as db:
            row = await self.one(db, """
                SELECT
                    COUNT(*) AS paid_count,
                    COALESCE(SUM(price), 0) AS paid_sum,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN 1 ELSE 0 END), 0) AS today_count,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN price ELSE 0 END), 0) AS today_sum,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN 1 ELSE 0 END), 0) AS week_count,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN price ELSE 0 END), 0) AS week_sum,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN 1 ELSE 0 END), 0) AS month_count,
                    COALESCE(SUM(CASE WHEN COALESCE(paid_at, created_at) >= ? THEN price ELSE 0 END), 0) AS month_sum,
                    COALESCE(SUM(CASE WHEN method='manual' THEN 1 ELSE 0 END), 0) AS manual_count,
                    COALESCE(SUM(CASE WHEN method='manual' THEN price ELSE 0 END), 0) AS manual_sum,
                    COALESCE(SUM(CASE WHEN method='cryptobot' THEN 1 ELSE 0 END), 0) AS crypto_count,
                    COALESCE(SUM(CASE WHEN method='cryptobot' THEN price ELSE 0 END), 0) AS crypto_sum,
                    COALESCE(SUM(CASE WHEN method='yookassa' THEN 1 ELSE 0 END), 0) AS yk_count,
                    COALESCE(SUM(CASE WHEN method='yookassa' THEN price ELSE 0 END), 0) AS yk_sum,
                    COALESCE(SUM(CASE WHEN method='balance' THEN 1 ELSE 0 END), 0) AS balance_count,
                    COALESCE(SUM(CASE WHEN method='balance' THEN price ELSE 0 END), 0) AS balance_sum,
                    COALESCE(SUM(CASE WHEN method='stars' THEN 1 ELSE 0 END), 0) AS stars_count,
                    COALESCE(SUM(CASE WHEN method='stars' THEN price ELSE 0 END), 0) AS stars_sum
                FROM orders
                WHERE status='paid'
            """, (t_today, t_today, t_week, t_week, t_month, t_month))
            pending_row = await self.one(db, """
                SELECT
                    COALESCE(SUM(CASE WHEN status='pending' AND method='manual' THEN 1 ELSE 0 END), 0) AS pending_manual,
                    COALESCE(SUM(CASE WHEN status='pending' AND method='cryptobot' THEN 1 ELSE 0 END), 0) AS pending_crypto,
                    COALESCE(SUM(CASE WHEN status='pending' AND method='yookassa' THEN 1 ELSE 0 END), 0) AS pending_yk,
                    COALESCE(SUM(CASE WHEN status='pending' AND method='stars' THEN 1 ELSE 0 END), 0) AS pending_stars,
                    COALESCE(SUM(CASE WHEN status='rejected' THEN 1 ELSE 0 END), 0) AS rejected_count
                FROM orders
            """)
            ref_row = await self.one(db, "SELECT COALESCE(SUM(amount), 0) AS ref_sum FROM referral_rewards")
            res = dict(row) if row else {}
            if pending_row:
                res.update(dict(pending_row))
            res["ref_sum"] = round(float(ref_row["ref_sum"]), 2) if ref_row else 0.0
            return res

    # --- Сообщения ---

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
            await db.execute("UPDATE messages SET is_deleted=1 WHERE id=?", (qid,))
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

    # --- Premium ---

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

    # --- Жалобы ---

    async def add_complaint(
        self, reporter_id: int, target_id: int, message_id: int | None, reason: str | None
    ) -> int:
        async with self.connect() as db:
            cur = await db.execute("""
                INSERT INTO complaints (reporter_id, target_id, message_id, reason, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
            """, (reporter_id, target_id, message_id, reason, now_iso()))
            cid = cur.lastrowid
            await cur.close()
            await db.execute(
                "UPDATE users SET complaints_count = complaints_count + 1 WHERE user_id=?",
                (target_id,),
            )
            await db.commit()
            return cid

    async def get_complaint(self, cid: int):
        async with self.connect() as db:
            return await self.one(db, "SELECT * FROM complaints WHERE id=?", (cid,))

    async def list_pending_complaints(self, limit: int = 10, offset: int = 0):
        async with self.connect() as db:
            async with db.execute(
                "SELECT * FROM complaints WHERE status='pending' ORDER BY id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ) as cur:
                return await cur.fetchall()

    async def count_pending_complaints(self) -> int:
        async with self.connect() as db:
            row = await self.one(db, "SELECT COUNT(*) AS c FROM complaints WHERE status='pending'")
            return int(row["c"]) if row else 0

    async def resolve_complaint(self, cid: int, status: str, handled_by: int | None = None) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT status FROM complaints WHERE id=?", (cid,))
            if not row or row["status"] != "pending":
                return False
            await db.execute(
                "UPDATE complaints SET status=?, handled_by=?, handled_at=? WHERE id=?",
                (status, handled_by, now_iso(), cid),
            )
            await db.commit()
            return True

    # --- Бан / блокировки ---

    async def ban_user(self, uid: int) -> bool:
        async with self.connect() as db:
            cur = await db.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (uid,))
            await db.commit()
            return cur.rowcount > 0

    async def unban_user(self, uid: int) -> bool:
        async with self.connect() as db:
            cur = await db.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (uid,))
            await db.commit()
            return cur.rowcount > 0

    async def is_banned(self, uid: int) -> bool:
        async with self.connect() as db:
            row = await self.one(db, "SELECT is_banned FROM users WHERE user_id=?", (uid,))
            return bool(row and row["is_banned"])

    async def block_user(self, blocker_id: int, blocked_id: int) -> bool:
        async with self.connect() as db:
            try:
                await db.execute(
                    "INSERT OR IGNORE INTO user_blocks (blocker_id, blocked_id, created_at) VALUES (?, ?, ?)",
                    (blocker_id, blocked_id, now_iso()),
                )
                await db.commit()
                return True
            except Exception:
                return False

    async def unblock_user(self, blocker_id: int, blocked_id: int) -> bool:
        async with self.connect() as db:
            cur = await db.execute(
                "DELETE FROM user_blocks WHERE blocker_id=? AND blocked_id=?",
                (blocker_id, blocked_id),
            )
            await db.commit()
            return cur.rowcount > 0

    async def is_blocked(self, sender_id: int, recipient_id: int) -> bool:
        async with self.connect() as db:
            row = await self.one(
                db,
                "SELECT 1 FROM user_blocks WHERE blocker_id=? AND blocked_id=?",
                (recipient_id, sender_id),
            )
            return row is not None

    # --- Кредиты открытия автора ---

    async def get_reveal_credits(self, uid: int) -> int:
        async with self.connect() as db:
            row = await self.one(db, "SELECT reveal_credits FROM users WHERE user_id=?", (uid,))
            return int(row["reveal_credits"]) if row else 0

    async def add_reveal_credits(self, uid: int, amount: int) -> int:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT reveal_credits FROM users WHERE user_id=?", (uid,))
            if not row:
                await db.rollback()
                raise ValueError("Пользователь не найден.")
            new_val = max(0, int(row["reveal_credits"]) + int(amount))
            await db.execute("UPDATE users SET reveal_credits=? WHERE user_id=?", (new_val, uid))
            await db.commit()
            return new_val

    async def set_reveal_credits(self, uid: int, amount: int) -> int:
        async with self.connect() as db:
            new_val = max(0, int(amount))
            await db.execute("UPDATE users SET reveal_credits=? WHERE user_id=?", (new_val, uid))
            await db.commit()
            return new_val

    async def consume_reveal_credit(self, uid: int) -> bool:
        async with self.connect() as db:
            await db.execute("BEGIN IMMEDIATE")
            row = await self.one(db, "SELECT reveal_credits FROM users WHERE user_id=?", (uid,))
            if not row or int(row["reveal_credits"]) <= 0:
                return False
            await db.execute(
                "UPDATE users SET reveal_credits = reveal_credits - 1 WHERE user_id=?",
                (uid,),
            )
            await db.commit()
            return True

    async def log_reveal(self, uid: int, message_id: int, cost: float, used_credit: bool) -> int:
        async with self.connect() as db:
            cur = await db.execute("""
                INSERT INTO reveal_log (user_id, message_id, cost, used_credit, created_at)
                VALUES (?, ?, ?, ?, ?)
            """, (uid, message_id, float(cost), 1 if used_credit else 0, now_iso()))
            rid = cur.lastrowid
            await cur.close()
            await db.commit()
            return rid

    async def mark_message_revealed(self, qid: int, revealed_by: int):
        async with self.connect() as db:
            await db.execute(
                "UPDATE messages SET is_revealed=1, revealed_by=? WHERE id=?",
                (revealed_by, qid),
            )
            await db.commit()

    # --- Ответы (для рейтинга по периодам) ---

    async def log_reply_event(self, uid: int):
        async with self.connect() as db:
            await db.execute(
                "INSERT INTO reply_events (user_id, created_at) VALUES (?, ?)",
                (uid, now_iso()),
            )
            await db.execute(
                "UPDATE users SET replies_sent = replies_sent + 1 WHERE user_id=?",
                (uid,),
            )
            await db.commit()

    # --- Рейтинг ---

    async def _rating_value_expr(self, kind: str, period: str) -> tuple[str, tuple]:
        """Возвращает (SQL-выражение значения, параметры) для рейтинга."""
        since = _period_since(period)

        if kind == "received":
            if since:
                return (
                    "(SELECT COUNT(*) FROM messages m WHERE m.recipient_id = u.user_id AND m.created_at >= ?)",
                    (since,),
                )
            return ("u.received_messages", ())
        if kind == "sent":
            if since:
                return (
                    "(SELECT COUNT(*) FROM messages m WHERE m.sender_id = u.user_id AND m.created_at >= ?)",
                    (since,),
                )
            return ("u.sent_messages", ())
        if kind == "replies":
            if since:
                return (
                    "(SELECT COUNT(*) FROM reply_events r WHERE r.user_id = u.user_id AND r.created_at >= ?)",
                    (since,),
                )
            return ("u.replies_sent", ())
        if kind == "invited":
            if since:
                return (
                    "(SELECT COUNT(*) FROM users x WHERE x.referral_user_id = u.user_id AND x.registered_at >= ?)",
                    (since,),
                )
            return ("u.invited_users", ())
        if kind == "balance":
            return ("u.balance", ())
        raise ValueError(f"Неизвестный тип рейтинга: {kind}")

    async def get_leaderboard(self, kind: str, period: str = "all", limit: int = 10):
        """Топ-N с учётом hide_from_rating. Скрытые не показываются, но их место считается."""
        expr, params = await self._rating_value_expr(kind, period)
        sql = f"""
            SELECT u.user_id, u.user_name, u.username, u.hide_exact,
                   {expr} AS value
            FROM users u
            WHERE u.is_banned = 0 AND u.hide_from_rating = 0 AND {expr} > 0
            ORDER BY value DESC
            LIMIT ?
        """
        # expr дублируется в SELECT и WHERE, поэтому params дважды
        args = (*params, *params, limit)
        async with self.connect() as db:
            async with db.execute(sql, args) as cur:
                return await cur.fetchall()

    async def get_user_rank(self, uid: int, kind: str, period: str = "all") -> int | None:
        """Место пользователя в рейтинге (1-based) среди всех не-забаненных, включая скрытых."""
        expr, params = await self._rating_value_expr(kind, period)
        async with self.connect() as db:
            my = await self.one(
                db, f"SELECT {expr} AS value FROM users u WHERE u.user_id=?", (*params, uid)
            )
            if not my:
                return None
            my_val = my["value"]
            if my_val is None or float(my_val) <= 0:
                return None
            row = await self.one(
                db,
                f"SELECT COUNT(*) AS c FROM users u WHERE u.is_banned=0 AND {expr} > ?",
                (*params, my_val),
            )
            return (int(row["c"]) + 1) if row else None

    async def get_top_rank_and_value(self, uid: int, kind: str, period: str = "all", top: int = 10) -> tuple[int | None, Any]:
        """Возвращает (место, значение) или (None, None), если пользователь не в топ-N."""
        rank = await self.get_user_rank(uid, kind, period)
        if rank is None or rank > top:
            return None, None
        expr, params = await self._rating_value_expr(kind, period)
        async with self.connect() as db:
            my = await self.one(
                db, f"SELECT {expr} AS value FROM users u WHERE u.user_id=?", (*params, uid)
            )
            return rank, (my["value"] if my else None)