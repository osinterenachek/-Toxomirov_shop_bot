import sqlite3
from typing import Optional

DB_PATH = "shop.db"


def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS accounts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                phone TEXT NOT NULL,
                email TEXT NOT NULL,
                price INTEGER NOT NULL,
                is_sold INTEGER NOT NULL DEFAULT 0,
                buyer_id INTEGER
            )
            """
        )
        conn.commit()


def add_account(phone: str, email: str, price: int) -> int:
    with sqlite3.connect(DB_PATH) as conn:
        cur = conn.execute(
            "INSERT INTO accounts (phone, email, price) VALUES (?, ?, ?)",
            (phone, email, price),
        )
        conn.commit()
        return cur.lastrowid


def get_available_accounts() -> list[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, phone, price FROM accounts WHERE is_sold = 0 ORDER BY id DESC"
        ).fetchall()
        return [dict(r) for r in rows]


def get_user_orders(buyer_id: int) -> list[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT id, phone, email, price FROM accounts WHERE is_sold = 1 AND buyer_id = ? ORDER BY id DESC",
            (buyer_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def get_account_by_id(account_id: int) -> Optional[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?",
            (account_id,),
        ).fetchone()
        return dict(row) if row else None


def mark_as_sold(account_id: int, buyer_id: int) -> Optional[dict]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND is_sold = 0",
            (account_id,),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE accounts SET is_sold = 1, buyer_id = ? WHERE id = ?",
            (buyer_id, account_id),
        )
        conn.commit()
        return dict(row)
