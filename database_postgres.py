"""PostgreSQL backend for FindIt Campus.

This module preserves the public database function API used by app.py/auth.py/matching.py.
Configure DATABASE_URL in .streamlit/secrets.toml locally, or in Streamlit Cloud Secrets.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Optional

import psycopg
from psycopg.rows import tuple_row


def _database_url() -> str:
    """Read the database URI without ever embedding credentials in source code."""
    value = os.environ.get("DATABASE_URL")
    if not value:
        try:
            import streamlit as st
            value = st.secrets.get("DATABASE_URL")
        except Exception:
            value = None
    if not value:
        raise RuntimeError("DATABASE_URL is missing. Set it in .streamlit/secrets.toml or Streamlit Cloud Secrets.")
    return str(value)


class _Row(Mapping):
    """Small row adapter supporting both row['column'] and row[0]."""
    def __init__(self, names, values):
        self._names = list(names)
        self._values = tuple(values)
        self._data = dict(zip(self._names, self._values))
    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        return self._data[key]
    def __iter__(self):
        return iter(self._names)
    def __len__(self):
        return len(self._names)


class _Cursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self._lastrowid = lastrowid
    @property
    def rowcount(self):
        return self._cursor.rowcount
    @property
    def lastrowid(self):
        return self._lastrowid
    def _row(self, values):
        if values is None:
            return None
        names = [col.name for col in self._cursor.description]
        return _Row(names, values)
    def fetchone(self):
        return self._row(self._cursor.fetchone())
    def fetchall(self):
        return [self._row(row) for row in self._cursor.fetchall()]


class _Connection:
    """Compatibility wrapper for the subset of sqlite3 API used by this project."""
    def __init__(self, raw):
        self.raw = raw
    def __enter__(self):
        return self
    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.raw.commit()
            else:
                self.raw.rollback()
        finally:
            self.raw.close()
        return False
    def rollback(self):
        self.raw.rollback()
    def execute(self, sql, params=()):
        statement = sql.strip()
        # SQLite's parameter marker and case-insensitive collation.
        statement = statement.replace("?", "%s")
        statement = re.sub(r"\s+COLLATE\s+NOCASE\b", "", statement, flags=re.I)
        # SQLite LIKE is case-insensitive for ASCII by default; PostgreSQL LIKE is not.
        statement = re.sub(r"\bLIKE\b", "ILIKE", statement, flags=re.I)
        # Convert SQLite INSERT OR IGNORE to PostgreSQL conflict handling.
        if re.match(r"INSERT\s+OR\s+IGNORE\s+INTO\b", statement, flags=re.I):
            statement = re.sub(r"^INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", statement, count=1, flags=re.I)
            if not re.search(r"\bON\s+CONFLICT\b", statement, flags=re.I):
                statement = statement.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
        # Return generated primary keys to emulate sqlite3.Cursor.lastrowid.
        is_insert = bool(re.match(r"INSERT\s+INTO\b", statement, flags=re.I))
        if is_insert and not re.search(r"\bRETURNING\b", statement, flags=re.I):
            statement = statement.rstrip().rstrip(";") + " RETURNING id"
        cur = self.raw.cursor(row_factory=tuple_row)
        cur.execute(statement, params or ())
        generated_id = None
        if is_insert and cur.description:
            row = cur.fetchone()
            if row is not None:
                generated_id = row[0]
        return _Cursor(cur, generated_id)


def get_connection(db_path: Optional[Path] = None) -> _Connection:
    """Open a PostgreSQL connection. db_path is accepted for API compatibility only."""
    if db_path is not None:
        raise ValueError("PostgreSQL does not use a local db_path; omit this argument.")
    return _Connection(psycopg.connect(_database_url(), connect_timeout=15, row_factory=tuple_row))


def _ensure_column(conn: _Connection, table: str, column: str, definition: str) -> None:
    allowed_tables = {"users", "posts", "comments"}
    if table not in allowed_tables or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", column):
        raise ValueError("Unexpected schema identifier")
    found = conn.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema() AND table_name=%s AND column_name=%s",
        (table, column),
    ).fetchone()
    if not found:
        # Definitions are static constants from this module's schema migration calls.
        conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {definition}')


def initialize_database(db_path: Optional[Path] = None) -> bool:
    """Create the PostgreSQL schema and additive compatibility columns."""
    if db_path is not None:
        raise ValueError("PostgreSQL does not use a local db_path; omit this argument.")
    with get_connection() as conn:

        # 1. USERS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id BIGSERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student'
                    CHECK(role IN ('student', 'faculty', 'admin')),
                department TEXT,
                profile_image TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                account_status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(account_status IN ('pending', 'approved', 'rejected')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Migrate older users table if created before newer columns existed
        _ensure_column(conn, "users", "department", "TEXT")
        _ensure_column(conn, "users", "profile_image", "TEXT")
        _ensure_column(conn, "users", "is_active", "INTEGER NOT NULL DEFAULT 1")
        _ensure_column(
            conn,
            "users",
            "account_status",
            "TEXT NOT NULL DEFAULT 'pending' CHECK(account_status IN ('pending', 'approved', 'rejected'))",
        )
        _ensure_column(conn, "users", "created_at", "TIMESTAMP")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_lower ON users(LOWER(email))")

        # 2. COMMUNITY POSTS AND OPPORTUNITIES
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id BIGSERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                post_type TEXT NOT NULL
                    CHECK(post_type IN (
                        'community',
                        'internship',
                        'job',
                        'course',
                        'workshop',
                        'announcement'
                    )),
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT,
                image_path TEXT,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'hidden', 'deleted')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # Migration: add created_at to older posts tables
        _ensure_column(conn, "posts", "created_at", "TIMESTAMP")
        _ensure_column(conn, "posts", "image_path", "TEXT")
        # Social feed extensions: additive migrations preserve existing posts.
        _ensure_column(conn, "posts", "media_type", "TEXT NOT NULL DEFAULT 'image'")
        _ensure_column(conn, "posts", "allow_reshare", "INTEGER NOT NULL DEFAULT 1")

        conn.execute("""
            UPDATE posts
            SET created_at = CURRENT_TIMESTAMP
            WHERE created_at IS NULL
        """)

        # 3. LOST AND FOUND REPORTS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS item_reports (
                id BIGSERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                report_type TEXT NOT NULL
                    CHECK(report_type IN ('lost', 'found')),
                item_name TEXT NOT NULL,
                description TEXT NOT NULL,
                category TEXT,
                color TEXT,
                brand TEXT,
                location TEXT NOT NULL,
                report_date DATE,
                image_path TEXT,
                status TEXT NOT NULL DEFAULT 'open'
                    CHECK(status IN ('open', 'claimed', 'resolved', 'closed')),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # 4. COMMENTS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS comments (
                id BIGSERIAL PRIMARY KEY,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                comment_text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # Threaded comment support. Existing comments remain top-level.
        _ensure_column(conn, "comments", "parent_comment_id", "INTEGER")

        # Reshares are separate records; the original post remains the source of truth.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS post_reshares (
                id BIGSERIAL PRIMARY KEY,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                caption TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(post_id, user_id),
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # 5. LIKES
        conn.execute("""
            CREATE TABLE IF NOT EXISTS likes (
                id BIGSERIAL PRIMARY KEY,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(post_id, user_id),
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # 6. AI MATCH RESULTS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS match_results (
                id BIGSERIAL PRIMARY KEY,
                lost_report_id INTEGER NOT NULL,
                found_report_id INTEGER NOT NULL,
                similarity_score REAL NOT NULL,
                matching_details TEXT,
                status TEXT NOT NULL DEFAULT 'suggested'
                    CHECK(status IN (
                        'suggested', 'accepted', 'rejected'
                    )),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(lost_report_id, found_report_id),
                FOREIGN KEY(lost_report_id) REFERENCES item_reports(id),
                FOREIGN KEY(found_report_id) REFERENCES item_reports(id)
            )
        """)

        # 7. OWNERSHIP CLAIMS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS claims (
                id BIGSERIAL PRIMARY KEY,
                item_report_id INTEGER NOT NULL,
                claimant_id INTEGER NOT NULL,
                verification_details TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending'
                    CHECK(status IN (
                        'pending', 'approved', 'rejected'
                    )),
                reviewed_by INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(item_report_id) REFERENCES item_reports(id),
                FOREIGN KEY(claimant_id) REFERENCES users(id),
                FOREIGN KEY(reviewed_by) REFERENCES users(id)
            )
        """)

        # 8. NOTIFICATIONS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS notifications (
                id BIGSERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                notification_type TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # 9. ADMIN ACTIVITY LOGS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS admin_logs (
                id BIGSERIAL PRIMARY KEY,
                admin_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                details TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(admin_id) REFERENCES users(id)
            )
        """)

        # COMMUNITY SOCIAL FEATURES: profiles, follows, messaging, saved posts, blocks
        _ensure_column(conn, "users", "username", "TEXT")
        _ensure_column(conn, "users", "bio", "TEXT")
        _ensure_column(conn, "users", "profile_visibility", "TEXT NOT NULL DEFAULT 'private'")
        conn.execute("UPDATE users SET username = 'member' || id WHERE username IS NULL OR TRIM(username) = ''")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username ON users(LOWER(username))")
        conn.execute("""CREATE TABLE IF NOT EXISTS follow_requests (
            id BIGSERIAL PRIMARY KEY,
            requester_id INTEGER NOT NULL,
            target_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','cancelled')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(requester_id, target_id),
            FOREIGN KEY(requester_id) REFERENCES users(id),
            FOREIGN KEY(target_id) REFERENCES users(id),
            CHECK(requester_id != target_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS follows (
            id BIGSERIAL PRIMARY KEY,
            follower_id INTEGER NOT NULL,
            following_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(follower_id, following_id),
            FOREIGN KEY(follower_id) REFERENCES users(id),
            FOREIGN KEY(following_id) REFERENCES users(id),
            CHECK(follower_id != following_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS message_requests (
            id BIGSERIAL PRIMARY KEY,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','blocked')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(sender_id, receiver_id),
            FOREIGN KEY(sender_id) REFERENCES users(id),
            FOREIGN KEY(receiver_id) REFERENCES users(id),
            CHECK(sender_id != receiver_id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS direct_messages (
            id BIGSERIAL PRIMARY KEY,
            sender_id INTEGER NOT NULL,
            receiver_id INTEGER NOT NULL,
            message_text TEXT NOT NULL,
            is_read INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(sender_id) REFERENCES users(id),
            FOREIGN KEY(receiver_id) REFERENCES users(id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS saved_posts (
            id BIGSERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL,
            post_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user_id, post_id),
            FOREIGN KEY(user_id) REFERENCES users(id),
            FOREIGN KEY(post_id) REFERENCES posts(id))""")
        conn.execute("""CREATE TABLE IF NOT EXISTS user_blocks (
            id BIGSERIAL PRIMARY KEY,
            blocker_id INTEGER NOT NULL,
            blocked_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(blocker_id, blocked_id),
            FOREIGN KEY(blocker_id) REFERENCES users(id),
            FOREIGN KEY(blocked_id) REFERENCES users(id),
            CHECK(blocker_id != blocked_id))""")

        # 24-hour campus stories (additive; existing data is untouched).
        conn.execute("""CREATE TABLE IF NOT EXISTS stories (
            id BIGSERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL,
            media_path TEXT NOT NULL,
            media_type TEXT NOT NULL CHECK(media_type IN ('image','video')),
            caption TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_stories_expiry ON stories(expires_at)")

        # Performance indexes
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_posts_user ON posts(user_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_posts_type ON posts(post_type)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_type ON item_reports(report_type)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_category ON item_reports(category)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications(user_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id)"
        )

    return True


def _rows_to_dicts(rows: list[Any]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def _row_to_dict(row: Optional[Any]) -> Optional[dict[str, Any]]:
    return dict(row) if row is not None else None


# ----------------------------------------
# USER OPERATIONS
# ----------------------------------------

def create_user(
    name: str,
    email: str,
    password_hash: str,
    role: str = "student",
    department: Optional[str] = None,
    account_status: str = "pending",
    is_active: int = 1,
    db_path: Optional[Path] = None,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role, department, is_active, account_status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (name.strip(), email.strip().lower(), password_hash, role, department, is_active, account_status),
        )
        return int(cursor.lastrowid)


def get_user_by_email(email: str, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(email) = LOWER(?)",
            (email.strip(),),
        ).fetchone()
        return _row_to_dict(row)


def get_user_by_id(user_id: int, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _row_to_dict(row)


def list_users(
    account_status: Optional[str] = None,
    role: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT id, name, email, role, department, profile_image, is_active, account_status, created_at
        FROM users
        WHERE 1=1
    """
    params: list[Any] = []
    if account_status:
        query += " AND account_status = ?"
        params.append(account_status)
    if role:
        query += " AND role = ?"
        params.append(role)
    query += " ORDER BY created_at DESC, id DESC"

    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())


def update_user_status(
    user_id: int,
    account_status: str,
    is_active: Optional[int] = None,
    admin_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> bool:
    """
    Update a user's account status only when requested by
    an active, approved administrator.
    """

    allowed_statuses = {"pending", "approved", "rejected"}

    if account_status not in allowed_statuses:
        raise ValueError("Invalid account status.")

    if is_active not in (None, 0, 1):
        raise ValueError("is_active must be 0, 1, or None.")

    if admin_id is None:
        return False

    # Prevent an administrator from modifying their own account.
    if int(user_id) == int(admin_id):
        return False

    with get_connection(db_path) as conn:

        # Verify that the requesting user is an active,
        # approved administrator.
        admin = conn.execute(
            """
            SELECT id
            FROM users
            WHERE id = ?
              AND role = 'admin'
              AND account_status = 'approved'
              AND is_active = 1
            """,
            (admin_id,),
        ).fetchone()

        if admin is None:
            return False

        # Update the target user's account.
        if is_active is None:
            cursor = conn.execute(
                """
                UPDATE users
                SET account_status = ?
                WHERE id = ?
                """,
                (account_status, user_id),
            )
        else:
            cursor = conn.execute(
                """
                UPDATE users
                SET account_status = ?, is_active = ?
                WHERE id = ?
                """,
                (account_status, is_active, user_id),
            )

        if cursor.rowcount != 1:
            return False

        # Preserve the administrator activity log.
        conn.execute(
            """
            INSERT INTO admin_logs (admin_id, action, details)
            VALUES (?, ?, ?)
            """,
            (
                admin_id,
                f"user_{account_status}",
                f"Updated user_id={user_id} to {account_status}",
            ),
        )

        return True



def delete_user_account(user_id: int, admin_id: int, db_path: Optional[Path] = None) -> bool:
    """Permanently delete a campus account and its user-owned data. Admin-only."""
    user_id, admin_id = int(user_id), int(admin_id)
    if user_id == admin_id:
        return False

    with get_connection(db_path) as conn:
        admin = conn.execute(
            "SELECT id FROM users WHERE id = ? AND role = 'admin' AND is_active = 1 AND account_status = 'approved'",
            (admin_id,),
        ).fetchone()
        target = conn.execute("SELECT id, role, name, email FROM users WHERE id = ?", (user_id,)).fetchone()
        if not admin or not target:
            return False
        if target['role'] == 'admin':
            active_admins = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1 AND account_status = 'approved'"
            ).fetchone()[0]
            if active_admins <= 1:
                return False

        # Gather owned records before removing dependent records.
        post_ids = [r[0] for r in conn.execute("SELECT id FROM posts WHERE user_id = ?", (user_id,)).fetchall()]
        report_ids = [r[0] for r in conn.execute("SELECT id FROM item_reports WHERE user_id = ?", (user_id,)).fetchall()]

        # Remove social interactions authored by/targeting this account.
        for table, col in [("follow_requests", "requester_id"), ("follow_requests", "target_id"),
                           ("follows", "follower_id"), ("follows", "following_id"),
                           ("message_requests", "sender_id"), ("message_requests", "receiver_id"),
                           ("direct_messages", "sender_id"), ("direct_messages", "receiver_id"),
                           ("user_blocks", "blocker_id"), ("user_blocks", "blocked_id")]:
            conn.execute(f"DELETE FROM {table} WHERE {col} = ?", (user_id,))
        conn.execute("DELETE FROM notifications WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM saved_posts WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM stories WHERE user_id = ?", (user_id,))

        if post_ids:
            marks = ",".join("?" for _ in post_ids)
            conn.execute(f"DELETE FROM comments WHERE post_id IN ({marks})", post_ids)
            conn.execute(f"DELETE FROM post_reshares WHERE post_id IN ({marks})", post_ids)
            conn.execute(f"DELETE FROM likes WHERE post_id IN ({marks})", post_ids)
            conn.execute(f"DELETE FROM saved_posts WHERE post_id IN ({marks})", post_ids)
            conn.execute(f"DELETE FROM posts WHERE id IN ({marks})", post_ids)
        # Remove this user's comments, likes and reshares on other members' posts.
        conn.execute("DELETE FROM comments WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM post_reshares WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM likes WHERE user_id = ?", (user_id,))

        if report_ids:
            marks = ",".join("?" for _ in report_ids)
            conn.execute(f"DELETE FROM match_results WHERE lost_report_id IN ({marks}) OR found_report_id IN ({marks})", report_ids + report_ids)
            conn.execute(f"DELETE FROM claims WHERE item_report_id IN ({marks})", report_ids)
            conn.execute(f"DELETE FROM item_reports WHERE id IN ({marks})", report_ids)
        conn.execute("DELETE FROM claims WHERE claimant_id = ?", (user_id,))
        conn.execute("UPDATE claims SET reviewed_by = NULL WHERE reviewed_by = ?", (user_id,))
        # Remove historical admin logs authored by the account being removed.
        conn.execute("DELETE FROM admin_logs WHERE admin_id = ?", (user_id,))

        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        conn.execute(
            "INSERT INTO admin_logs (admin_id, action, details) VALUES (?, ?, ?)",
            (admin_id, "user_permanently_deleted", f"Deleted user_id={user_id}, name={target['name']}, email={target['email']}"),
        )
        return True


# ----------------------------------------
# LOST & FOUND ITEM REPORT OPERATIONS
# ----------------------------------------

def create_item_report(
    user_id: int,
    report_type: str,
    item_name: str,
    description: str,
    location: str,
    category: Optional[str] = None,
    color: Optional[str] = None,
    brand: Optional[str] = None,
    report_date: Optional[str] = None,
    image_path: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO item_reports
                (user_id, report_type, item_name, description, category, color, brand, location, report_date, image_path)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                report_type,
                item_name.strip(),
                description.strip(),
                category,
                color,
                brand,
                location.strip(),
                report_date,
                image_path,
            ),
        )
        return int(cursor.lastrowid)


def get_item_report(report_id: int, db_path: Optional[Path] = None) -> Optional[dict[str, Any]]:
    with get_connection(db_path) as conn:
        row = conn.execute(
            """
            SELECT r.*, u.name AS reporter_name, u.email AS reporter_email, u.department AS reporter_department
            FROM item_reports r
            JOIN users u ON r.user_id = u.id
            WHERE r.id = ?
            """,
            (report_id,),
        ).fetchone()
        return _row_to_dict(row)


def list_item_reports(
    report_type: Optional[str] = None,
    status: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    user_id: Optional[int] = None,
    limit: int = 100,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT r.*, u.name AS reporter_name, u.department AS reporter_department
        FROM item_reports r
        JOIN users u ON r.user_id = u.id
        WHERE 1=1
    """
    params: list[Any] = []
    if report_type:
        query += " AND r.report_type = ?"
        params.append(report_type)
    if status:
        query += " AND r.status = ?"
        params.append(status)
    if category and category != "All":
        query += " AND r.category = ?"
        params.append(category)
    if user_id is not None:
        query += " AND r.user_id = ?"
        params.append(user_id)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query += " AND (r.item_name LIKE ? OR r.description LIKE ? OR r.location LIKE ? OR r.brand LIKE ? OR r.color LIKE ?)"
        params.extend([term, term, term, term, term])

    query += " ORDER BY r.created_at DESC, r.id DESC LIMIT ?"
    params.append(limit)

    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())



def update_item_report_status(
    report_id: int,
    status: str,
    actor_id: int,
    db_path: Optional[Path] = None,
) -> bool:
    allowed_statuses = {"open", "claimed", "resolved", "closed"}

    if status not in allowed_statuses:
        raise ValueError("Invalid item report status.")

    with get_connection(db_path) as conn:

        # Verify that the requesting account is active and approved.
        actor = conn.execute(
            """
            SELECT id, role
            FROM users
            WHERE id = ?
              AND account_status = 'approved'
              AND is_active = 1
            """,
            (actor_id,),
        ).fetchone()

        if actor is None:
            return False

        # Find the report and verify ownership or admin permission.
        report = conn.execute(
            """
            SELECT user_id, status
            FROM item_reports
            WHERE id = ?
            """,
            (report_id,),
        ).fetchone()

        if report is None:
            return False

        is_admin = actor["role"] == "admin"
        is_owner = report["user_id"] == actor_id

        if not (is_admin or is_owner):
            return False

        cursor = conn.execute(
            """
            UPDATE item_reports
            SET status = ?
            WHERE id = ?
            """,
            (status, report_id),
        )

        return cursor.rowcount == 1



# ----------------------------------------
# AI MATCH RESULTS OPERATIONS
# ----------------------------------------

def upsert_match_result(
    lost_report_id: int,
    found_report_id: int,
    similarity_score: float,
    matching_details: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> int:
    """
    Insert or refresh a match without resetting a user's decision.

    On conflict, only the score and explanatory details are refreshed.
    The existing status (suggested/accepted/rejected) is deliberately kept.
    """
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO match_results (
                lost_report_id, found_report_id, similarity_score, matching_details
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(lost_report_id, found_report_id) DO UPDATE SET
                similarity_score = excluded.similarity_score,
                matching_details = excluded.matching_details
            """,
            (lost_report_id, found_report_id, similarity_score, matching_details),
        )
        row = conn.execute(
            """
            SELECT id FROM match_results
            WHERE lost_report_id = ? AND found_report_id = ?
            """,
            (lost_report_id, found_report_id),
        ).fetchone()
        return int(row["id"])


def list_match_results(
    user_id: Optional[int] = None,
    status: Optional[str] = None,
    min_score: float = 0.0,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """
    Return only currently actionable matches.

    Historical rows remain in match_results, but a match is not shown as a
    suggestion once either linked report is claimed, resolved, or closed.
    """
    query = """
        SELECT
            m.*,
            l.item_name AS lost_item_name,
            l.description AS lost_description,
            l.location AS lost_location,
            l.user_id AS lost_user_id,
            lu.name AS lost_user_name,
            f.item_name AS found_item_name,
            f.description AS found_description,
            f.location AS found_location,
            f.user_id AS found_user_id,
            fu.name AS found_user_name
        FROM match_results m
        JOIN item_reports l ON m.lost_report_id = l.id
        JOIN users lu ON l.user_id = lu.id
        JOIN item_reports f ON m.found_report_id = f.id
        JOIN users fu ON f.user_id = fu.id
        WHERE m.similarity_score >= ?
          AND l.status = 'open'
          AND f.status = 'open'
    """
    params: list[Any] = [min_score]

    if user_id is not None:
        query += " AND (l.user_id = ? OR f.user_id = ?)"
        params.extend([user_id, user_id])

    if status:
        query += " AND m.status = ?"
        params.append(status)

    query += " ORDER BY m.similarity_score DESC, m.created_at DESC"

    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())


def update_match_status(
    match_id: int,
    status: str,
    user_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> bool:
    """
    Allow only a report participant or an administrator to decide a match.

    A normal user must own either the lost report or the found report.
    Administrators may manage any match. Both reports must still be open,
    and only a currently suggested match can be decided.
    """
    if status not in ("accepted", "rejected"):
        raise ValueError("Match status must be 'accepted' or 'rejected'.")

    if user_id is None:
        return False

    with get_connection(db_path) as conn:
        user = conn.execute(
            "SELECT role FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()

        if user is None:
            return False

        is_admin = user["role"] == "admin"

        query = """
            UPDATE match_results
            SET status = ?
            WHERE id = ?
              AND status = 'suggested'
              AND EXISTS (
                  SELECT 1
                  FROM item_reports l
                  JOIN item_reports f ON f.id = match_results.found_report_id
                  WHERE l.id = match_results.lost_report_id
                    AND l.status = 'open'
                    AND f.status = 'open'
        """
        params: list[Any] = [status, match_id]

        if not is_admin:
            query += " AND (l.user_id = ? OR f.user_id = ?)"
            params.extend([user_id, user_id])

        query += ")"

        cursor = conn.execute(query, params)
        return cursor.rowcount == 1


# ----------------------------------------
# OWNERSHIP CLAIMS OPERATIONS
# ----------------------------------------


def create_claim(
    item_report_id: int,
    claimant_id: int,
    verification_details: str,
    db_path: Optional[Path] = None,
) -> int:
    """Create a pending claim and notify the report owner and administrators."""
    details = (verification_details or "").strip()
    if not details:
        raise ValueError("Verification details are required.")

    with get_connection(db_path) as conn:
        report = conn.execute(
            """
            SELECT id, user_id, item_name, status
            FROM item_reports
            WHERE id = ?
            """,
            (item_report_id,),
        ).fetchone()

        if report is None:
            raise ValueError("The selected item report does not exist.")
        if report["status"] != "open":
            raise ValueError("Claims can only be submitted for open reports.")
        if int(report["user_id"]) == int(claimant_id):
            raise ValueError("You cannot submit a claim on your own report.")

        existing = conn.execute(
            """
            SELECT id FROM claims
            WHERE item_report_id = ?
              AND claimant_id = ?
              AND status = 'pending'
            """,
            (item_report_id, claimant_id),
        ).fetchone()
        if existing:
            raise ValueError("You already have a pending claim for this report.")

        cursor = conn.execute(
            """
            INSERT INTO claims (item_report_id, claimant_id, verification_details)
            VALUES (?, ?, ?)
            """,
            (item_report_id, claimant_id, details),
        )
        claim_id = int(cursor.lastrowid)

        title = "New Ownership Claim"
        message = (
            f"A new ownership claim was submitted for {report['item_name']} "
            f"(Report #{item_report_id})."
        )

        # Notify the report owner.
        conn.execute(
            """
            INSERT INTO notifications (user_id, title, message, notification_type)
            VALUES (?, ?, ?, 'claim')
            """,
            (report["user_id"], title, message),
        )

        # Notify approved, active administrators, without duplicating the owner.
        admins = conn.execute(
            """
            SELECT id FROM users
            WHERE role = 'admin'
              AND account_status = 'approved'
              AND is_active = 1
              AND id != ?
            """,
            (report["user_id"],),
        ).fetchall()

        for admin in admins:
            conn.execute(
                """
                INSERT INTO notifications (user_id, title, message, notification_type)
                VALUES (?, ?, ?, 'claim')
                """,
                (admin["id"], title, message),
            )

        return claim_id




def review_claim(claim_id, status, reviewer_id, db_path=None):
    if status not in ("approved", "rejected"):
        raise ValueError("Invalid claim review status.")

    if reviewer_id is None:
        return False

    with get_connection(db_path) as conn:
        # Lock the claim and its report so two admins cannot approve conflicting
        # claims at the same time. PostgreSQL starts the transaction on first query.

        # Verify that the reviewer is an active, approved administrator.
        reviewer = conn.execute(
            """
            SELECT id
            FROM users
            WHERE id = ?
              AND role = 'admin'
              AND account_status = 'approved'
              AND is_active = 1
            """,
            (reviewer_id,)
        ).fetchone()

        if reviewer is None:
            return False

        claim = conn.execute(
            """
            SELECT
                c.claimant_id,
                c.item_report_id,
                c.status,
                r.item_name,
                r.status AS report_status
            FROM claims c
            JOIN item_reports r
                ON c.item_report_id = r.id
            WHERE c.id = ?
            FOR UPDATE OF c, r
            """,
            (claim_id,)
        ).fetchone()

        if not claim or claim["status"] != "pending":
            return False

        if status == "approved":
            if claim["report_status"] != "open":
                return False

            # Claim the report only if it is still open.
            report_cursor = conn.execute(
                """
                UPDATE item_reports
                SET status = 'claimed'
                WHERE id = ? AND status = 'open'
                """,
                (claim["item_report_id"],)
            )

            if report_cursor.rowcount != 1:
                return False

        # Update only a claim that is still pending.
        cursor = conn.execute(
            """
            UPDATE claims
            SET status = ?, reviewed_by = ?
            WHERE id = ? AND status = 'pending'
            """,
            (status, reviewer_id, claim_id)
        )

        if cursor.rowcount != 1:
            conn.rollback()
            return False

        title = "Claim Approved" if status == "approved" else "Claim Rejected"

        message = (
            f"Your ownership claim for {claim['item_name']} was {status}."
        )

        conn.execute(
            """
            INSERT INTO notifications (
                user_id, title, message, notification_type
            )
            VALUES (?, ?, ?, ?)
            """,
            (claim["claimant_id"], title, message, "claim")
        )

        return True



def list_claims(
    status: Optional[str] = None,
    claimant_id: Optional[int] = None,
    owner_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:

    query = """
        SELECT
            c.*,
            r.item_name,
            r.report_type,
            r.location,
            r.user_id AS report_owner_id,
            cu.name AS claimant_name,
            cu.email AS claimant_email
        FROM claims c
        JOIN item_reports r ON c.item_report_id = r.id
        JOIN users cu ON c.claimant_id = cu.id
        WHERE 1=1
    """

    params: list[Any] = []

    if status:
        query += " AND c.status = ?"
        params.append(status)

    if claimant_id is not None:
        query += " AND c.claimant_id = ?"
        params.append(claimant_id)

    if owner_id is not None:
        query += " AND r.user_id = ?"
        params.append(owner_id)

    query += " ORDER BY c.created_at DESC, c.id DESC"

    with get_connection(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return _rows_to_dicts(rows)


def _active_actor(conn, actor_id: int):
    return conn.execute("SELECT id, role FROM users WHERE id=? AND account_status='approved' AND is_active=1", (actor_id,)).fetchone()

def delete_post(post_id: int, actor_id: int, db_path: Optional[Path] = None) -> bool:
    with get_connection(db_path) as conn:
        actor = _active_actor(conn, actor_id)
        post = conn.execute("SELECT id,user_id,image_path FROM posts WHERE id=?", (post_id,)).fetchone()
        if actor is None or post is None or (int(post['user_id']) != int(actor_id) and actor['role'] != 'admin'):
            return False
        conn.execute("DELETE FROM comments WHERE post_id=?", (post_id,))
        conn.execute("DELETE FROM likes WHERE post_id=?", (post_id,))
        conn.execute("DELETE FROM post_reshares WHERE post_id=?", (post_id,))
        conn.execute("DELETE FROM saved_posts WHERE post_id=?", (post_id,))
        conn.execute("DELETE FROM posts WHERE id=?", (post_id,))
    return True

def delete_comment(comment_id: int, actor_id: int, db_path: Optional[Path] = None) -> bool:
    with get_connection(db_path) as conn:
        actor = _active_actor(conn, actor_id)
        comment = conn.execute(
            """SELECT c.id, c.user_id, p.user_id AS post_owner_id
               FROM comments c
               JOIN posts p ON p.id = c.post_id
               WHERE c.id = ?""",
            (comment_id,),
        ).fetchone()
        if actor is None or comment is None:
            return False

        # A comment author may delete their own comment; the post owner may
        # moderate comments on their post; an approved admin may moderate any.
        allowed = (
            int(comment["user_id"]) == int(actor_id)
            or int(comment["post_owner_id"]) == int(actor_id)
            or actor["role"] == "admin"
        )
        if not allowed:
            return False
        ids, frontier = [int(comment_id)], [int(comment_id)]
        while frontier:
            marks = ','.join('?' for _ in frontier)
            frontier = [int(r['id']) for r in conn.execute(f"SELECT id FROM comments WHERE parent_comment_id IN ({marks})", frontier).fetchall()]
            ids.extend(frontier)
        marks = ','.join('?' for _ in ids)
        conn.execute(f"DELETE FROM comments WHERE id IN ({marks})", ids)
    return True

def delete_item_report(report_id: int, actor_id: int, db_path: Optional[Path] = None) -> bool:
    with get_connection(db_path) as conn:
        actor = _active_actor(conn, actor_id)
        report = conn.execute("SELECT id,user_id,image_path FROM item_reports WHERE id=?", (report_id,)).fetchone()
        if actor is None or report is None or (int(report['user_id']) != int(actor_id) and actor['role'] != 'admin'):
            return False
        conn.execute("DELETE FROM claims WHERE item_report_id=?", (report_id,))
        conn.execute("DELETE FROM match_results WHERE lost_report_id=? OR found_report_id=?", (report_id, report_id))
        conn.execute("DELETE FROM item_reports WHERE id=?", (report_id,))
    return True

# ----------------------------------------
# COMMUNITY POSTS, COMMENTS & LIKES
# ----------------------------------------

def create_post(
    user_id: int,
    post_type: str,
    title: str,
    description: str,
    category: Optional[str] = None,
    image_path: Optional[str] = None,
    db_path: Optional[Path] = None,
    media_type: str = "image",
    allow_reshare: bool = True,
) -> int:
    if media_type not in ("image", "video", "none"):
        raise ValueError("Unsupported post media type.")
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO posts
                (user_id, post_type, title, description, category, image_path, media_type, allow_reshare)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, post_type, title.strip(), description.strip(), category, image_path,
             media_type, 1 if allow_reshare else 0),
        )
        return int(cursor.lastrowid)


def list_posts(
    post_type: Optional[str] = None,
    status: str = "active",
    search: Optional[str] = None,
    limit: int = 50,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    query = """
        SELECT
            p.*,
            u.name AS author_name,
            u.role AS author_role,
            u.department AS author_department,
            (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
            (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
            (SELECT COUNT(*) FROM post_reshares rs WHERE rs.post_id = p.id) AS reshare_count
        FROM posts p
        JOIN users u ON p.user_id = u.id
        WHERE p.status = ?
    """
    params: list[Any] = [status]
    if post_type and post_type != "all":
        query += " AND p.post_type = ?"
        params.append(post_type)
    if search and search.strip():
        term = f"%{search.strip()}%"
        query += " AND (p.title LIKE ? OR p.description LIKE ? OR p.category LIKE ?)"
        params.extend([term, term, term])
    query += " ORDER BY p.created_at DESC, p.id DESC LIMIT ?"
    params.append(limit)

    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())



def update_post_status(
    post_id: int,
    status: str,
    admin_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> bool:
    if status not in ("active", "hidden", "deleted"):
        raise ValueError("Invalid post status.")

    if admin_id is None:
        return False

    with get_connection(db_path) as conn:
        # Verify active and approved administrator.
        admin = conn.execute(
            """
            SELECT id
            FROM users
            WHERE id = ?
              AND role = 'admin'
              AND account_status = 'approved'
              AND is_active = 1
            """,
            (admin_id,)
        ).fetchone()

        if admin is None:
            return False

        cursor = conn.execute(
            """
            UPDATE posts
            SET status = ?
            WHERE id = ?
            """,
            (status, post_id)
        )

        if cursor.rowcount != 1:
            return False

        conn.execute(
            """
            INSERT INTO admin_logs (admin_id, action, details)
            VALUES (?, ?, ?)
            """,
            (
                admin_id,
                f"post_{status}",
                f"Updated post_id={post_id} to {status}",
            )
        )

        return True


def add_comment(
    post_id: int,
    user_id: int,
    comment_text: str,
    db_path: Optional[Path] = None,
    parent_comment_id: Optional[int] = None,
) -> int:
    text = (comment_text or "").strip()
    if not text:
        raise ValueError("Comment cannot be empty.")
    with get_connection(db_path) as conn:
        post = conn.execute(
            "SELECT id FROM posts WHERE id=? AND status='active'", (post_id,)
        ).fetchone()
        if post is None:
            raise ValueError("This post is unavailable.")
        if parent_comment_id is not None:
            parent = conn.execute(
                "SELECT id FROM comments WHERE id=? AND post_id=?",
                (parent_comment_id, post_id)
            ).fetchone()
            if parent is None:
                raise ValueError("The comment you're replying to no longer exists.")
        cursor = conn.execute(
            """INSERT INTO comments (post_id,user_id,comment_text,parent_comment_id)
               VALUES (?,?,?,?)""",
            (post_id, user_id, text, parent_comment_id),
        )
        owner = conn.execute("SELECT user_id,title FROM posts WHERE id=?", (post_id,)).fetchone()
        if owner and int(owner["user_id"]) != int(user_id):
            conn.execute(
                "INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'comment')",
                (owner["user_id"], "New comment", f"A campus member commented on your post: {owner['title']}"),
            )
        return int(cursor.lastrowid)


def list_comments(post_id: int, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """SELECT c.*,u.name AS author_name,u.role AS author_role
               FROM comments c JOIN users u ON c.user_id=u.id
               WHERE c.post_id=? ORDER BY c.created_at ASC,c.id ASC""",
            (post_id,),
        ).fetchall()
        return _rows_to_dicts(rows)


def toggle_like(post_id: int, user_id: int, db_path: Optional[Path] = None) -> bool:
    """Toggle like on a post. Returns True if liked, False if unliked."""
    with get_connection(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM likes WHERE post_id = ? AND user_id = ?",
            (post_id, user_id),
        ).fetchone()
        if existing:
            conn.execute("DELETE FROM likes WHERE id = ?", (existing["id"],))
            return False
        conn.execute(
            "INSERT INTO likes (post_id, user_id) VALUES (?, ?)",
            (post_id, user_id),
        )
        owner = conn.execute("SELECT user_id,title FROM posts WHERE id=?", (post_id,)).fetchone()
        if owner and int(owner["user_id"]) != int(user_id):
            conn.execute(
                "INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'like')",
                (owner["user_id"], "New like", f"Someone liked your post: {owner['title']}"),
            )
        return True


def is_post_liked(post_id: int, user_id: int, db_path=None) -> bool:
    with get_connection(db_path) as conn:
        return conn.execute(
            "SELECT 1 FROM likes WHERE post_id=? AND user_id=?", (post_id, user_id)
        ).fetchone() is not None



def list_post_likes(post_id: int, viewer_id: Optional[int] = None, db_path=None) -> list[dict[str, Any]]:
    """List approved, active members who liked a post; omit accounts blocked by either side."""
    query = """
        SELECT u.id, u.name, u.username, u.profile_image, u.department, l.created_at
        FROM likes l
        JOIN users u ON u.id = l.user_id
        WHERE l.post_id = ?
          AND u.account_status = 'approved'
          AND u.is_active = 1
    """
    params: list[Any] = [post_id]
    if viewer_id is not None:
        query += """
          AND NOT EXISTS (
              SELECT 1 FROM user_blocks b
              WHERE (b.blocker_id = ? AND b.blocked_id = u.id)
                 OR (b.blocker_id = u.id AND b.blocked_id = ?)
          )
        """
        params.extend([viewer_id, viewer_id])
    query += " ORDER BY l.created_at DESC, l.id DESC"
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())


def reshare_post(post_id: int, user_id: int, caption: str = "", db_path=None) -> bool:
    with get_connection(db_path) as conn:
        post = conn.execute(
            "SELECT user_id,allow_reshare,status FROM posts WHERE id=?", (post_id,)
        ).fetchone()
        if post is None or post["status"] != "active" or not post["allow_reshare"]:
            return False
        if int(post["user_id"]) == int(user_id):
            return False
        blocked = conn.execute(
            """SELECT 1 FROM user_blocks
               WHERE (blocker_id=? AND blocked_id=?) OR (blocker_id=? AND blocked_id=?)""",
            (user_id, post["user_id"], post["user_id"], user_id)
        ).fetchone()
        if blocked:
            return False
        conn.execute(
            "INSERT OR IGNORE INTO post_reshares(post_id,user_id,caption) VALUES(?,?,?)",
            (post_id, user_id, (caption or "").strip()[:500])
        )
        return True


def list_post_reshares(post_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(
            """SELECT rs.*,u.name AS author_name,u.username
               FROM post_reshares rs JOIN users u ON u.id=rs.user_id
               WHERE rs.post_id=? ORDER BY rs.created_at DESC""",
            (post_id,)
        ).fetchall())


# ----------------------------------------
# NOTIFICATIONS & ADMIN LOGS
# ----------------------------------------

def create_notification(
    user_id: int,
    title: str,
    message: str,
    notification_type: str = "system",
    db_path: Optional[Path] = None,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO notifications (user_id, title, message, notification_type)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, title, message, notification_type),
        )
        return int(cursor.lastrowid)


def list_notifications(
    user_id: int,
    unread_only: bool = False,
    limit: int = 50,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM notifications WHERE user_id = ?"
    params: list[Any] = [user_id]
    if unread_only:
        query += " AND is_read = 0"
    query += " ORDER BY created_at DESC, id DESC LIMIT ?"
    params.append(limit)
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(query, params).fetchall())


def mark_notifications_read(user_id: int, notification_id: Optional[int] = None, db_path: Optional[Path] = None) -> None:
    with get_connection(db_path) as conn:
        if notification_id is not None:
            conn.execute(
                "UPDATE notifications SET is_read = 1 WHERE id = ? AND user_id = ?",
                (notification_id, user_id),
            )
        else:
            conn.execute(
                "UPDATE notifications SET is_read = 1 WHERE user_id = ?",
                (user_id,),
            )


def log_admin_action(
    admin_id: int,
    action: str,
    details: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> int:
    with get_connection(db_path) as conn:
        cursor = conn.execute(
            "INSERT INTO admin_logs (admin_id, action, details) VALUES (?, ?, ?)",
            (admin_id, action, details),
        )
        return int(cursor.lastrowid)


def list_admin_logs(limit: int = 50, db_path: Optional[Path] = None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT l.*, u.name AS admin_name, u.email AS admin_email
            FROM admin_logs l
            JOIN users u ON l.admin_id = u.id
            ORDER BY l.created_at DESC, l.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return _rows_to_dicts(rows)


def get_database_stats(db_path: Optional[Path] = None) -> dict[str, int]:
    """Return basic project database statistics."""

    tables = [
        "users",
        "posts",
        "item_reports",
        "comments",
        "likes",
        "match_results",
        "claims",
        "notifications",
        "admin_logs",
    ]

    stats: dict[str, int] = {}

    with get_connection(db_path) as conn:
        for table in tables:
            result = conn.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()
            stats[table] = result["total"]

    return stats


if __name__ == "__main__":
    initialize_database()
    print("FindIt Campus database initialized successfully.")

    for table, count in get_database_stats().items():
        print(f"{table}: {count} records")


# ----------------------------------------
# COMMUNITY PROFILES, FOLLOW REQUESTS & DIRECT MESSAGES
# ----------------------------------------

def get_community_profile(user_id: int, viewer_id: Optional[int] = None, db_path=None):
    with get_connection(db_path) as conn:
        row = conn.execute("""SELECT u.id,u.name,u.username,u.bio,u.profile_image,u.profile_visibility,u.role,u.department,
            (SELECT COUNT(*) FROM follows WHERE following_id=u.id) AS follower_count,
            (SELECT COUNT(*) FROM follows WHERE follower_id=u.id) AS following_count,
            (SELECT COUNT(*) FROM posts WHERE user_id=u.id AND status='active') AS post_count,
            EXISTS(SELECT 1 FROM follows WHERE follower_id=? AND following_id=u.id) AS viewer_follows,
            EXISTS(SELECT 1 FROM user_blocks WHERE (blocker_id=? AND blocked_id=u.id) OR (blocker_id=u.id AND blocked_id=?)) AS blocked
            FROM users u WHERE u.id=? AND u.is_active=1 AND u.account_status='approved'""",
            (viewer_id or -1, viewer_id or -1, viewer_id or -1, user_id)).fetchone()
        return _row_to_dict(row)


def update_community_profile(user_id: int, username: str, bio: str, profile_visibility: str, profile_image: Optional[str] = None, db_path=None):
    username=(username or '').strip().lstrip('@').lower()
    if not re.fullmatch(r'[a-z0-9_.]{3,24}', username):
        raise ValueError('Username must be 3â€“24 characters using letters, numbers, dots or underscores.')
    if profile_visibility not in ('private','public'):
        raise ValueError('Invalid profile visibility.')
    with get_connection(db_path) as conn:
        duplicate=conn.execute('SELECT id FROM users WHERE LOWER(username)=LOWER(?) AND id<>?',(username,user_id)).fetchone()
        if duplicate: raise ValueError('That username is already taken.')
        if profile_image is None:
            conn.execute('UPDATE users SET username=?,bio=?,profile_visibility=? WHERE id=?',(username,(bio or '').strip()[:300],profile_visibility,user_id))
        else:
            conn.execute('UPDATE users SET username=?,bio=?,profile_visibility=?,profile_image=? WHERE id=?',(username,(bio or '').strip()[:300],profile_visibility,profile_image,user_id))
        return True


def list_community_members(viewer_id: int, search: str = '', limit: int = 50, db_path=None):
    with get_connection(db_path) as conn:
        term=f'%{search.strip()}%'
        rows=conn.execute("""SELECT u.id,u.name,u.username,u.bio,u.profile_image,u.profile_visibility,u.department,
            EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=? AND f.following_id=u.id) AS is_following,
            (SELECT status FROM follow_requests fr WHERE fr.requester_id=? AND fr.target_id=u.id ORDER BY id DESC LIMIT 1) AS request_status,
            EXISTS(SELECT 1 FROM user_blocks b WHERE (b.blocker_id=? AND b.blocked_id=u.id) OR (b.blocker_id=u.id AND b.blocked_id=?)) AS blocked
            FROM users u WHERE u.id<>? AND u.is_active=1 AND u.account_status='approved'
            AND (u.name LIKE ? OR u.username LIKE ? OR u.department LIKE ?) ORDER BY u.name LIMIT ?""",
            (viewer_id,viewer_id,viewer_id,viewer_id,viewer_id,term,term,term,limit)).fetchall()
        return _rows_to_dicts(rows)


def request_follow(requester_id: int, target_id: int, db_path=None):
    if requester_id == target_id: raise ValueError('You cannot follow yourself.')
    with get_connection(db_path) as conn:
        target=conn.execute("SELECT profile_visibility FROM users WHERE id=? AND is_active=1 AND account_status='approved'",(target_id,)).fetchone()
        if not target: return False
        blocked=conn.execute('SELECT 1 FROM user_blocks WHERE (blocker_id=? AND blocked_id=?) OR (blocker_id=? AND blocked_id=?)',(requester_id,target_id,target_id,requester_id)).fetchone()
        if blocked: return False
        if target['profile_visibility']=='public':
            conn.execute('INSERT OR IGNORE INTO follows(follower_id,following_id) VALUES(?,?)',(requester_id,target_id))
            return 'following'
        conn.execute("INSERT INTO follow_requests(requester_id,target_id,status) VALUES(?,?,'pending') ON CONFLICT(requester_id,target_id) DO UPDATE SET status='pending',created_at=CURRENT_TIMESTAMP",(requester_id,target_id))
        conn.execute("INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'follow')",(target_id,'New follow request','Someone requested to follow your private profile.'))
        return 'requested'


def respond_follow_request(request_id: int, owner_id: int, accept: bool, db_path=None):
    with get_connection(db_path) as conn:
        req=conn.execute("SELECT * FROM follow_requests WHERE id=? AND target_id=? AND status='pending'",(request_id,owner_id)).fetchone()
        if not req: return False
        status='accepted' if accept else 'rejected'
        conn.execute('UPDATE follow_requests SET status=? WHERE id=?',(status,request_id))
        if accept:
            conn.execute('INSERT OR IGNORE INTO follows(follower_id,following_id) VALUES(?,?)',(req['requester_id'],owner_id))
            conn.execute("INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'follow')",(req['requester_id'],'Follow request accepted','Your follow request was accepted.'))
        return True


def list_follow_requests(owner_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute("SELECT fr.*,u.name,u.username,u.profile_image FROM follow_requests fr JOIN users u ON u.id=fr.requester_id WHERE fr.target_id=? AND fr.status='pending' ORDER BY fr.created_at DESC",(owner_id,)).fetchall())


def list_sent_follow_requests(requester_id: int, db_path=None):
    """Return pending follow requests created by the current member."""
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(
            """SELECT fr.*,u.name,u.username,u.profile_image,u.profile_visibility
               FROM follow_requests fr
               JOIN users u ON u.id=fr.target_id
               WHERE fr.requester_id=? AND fr.status='pending'
               ORDER BY fr.created_at DESC""",
            (requester_id,)
        ).fetchall())


def cancel_follow_request(requester_id: int, request_id: int, db_path=None):
    """A requester may cancel only their own pending request."""
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM follow_requests WHERE id=? AND requester_id=? AND status='pending'",
            (request_id, requester_id)
        )
        return cur.rowcount > 0


def list_followers(user_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute("SELECT u.id,u.name,u.username,u.profile_image FROM follows f JOIN users u ON u.id=f.follower_id WHERE f.following_id=? ORDER BY u.name",(user_id,)).fetchall())


def list_following(user_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute("SELECT u.id,u.name,u.username,u.profile_image FROM follows f JOIN users u ON u.id=f.following_id WHERE f.follower_id=? ORDER BY u.name",(user_id,)).fetchall())


def unfollow_user(follower_id: int, following_id: int, db_path=None):
    with get_connection(db_path) as conn:
        cur=conn.execute('DELETE FROM follows WHERE follower_id=? AND following_id=?',(follower_id,following_id))
        return cur.rowcount>0


def send_message_request(sender_id: int, receiver_id: int, db_path=None):
    if sender_id==receiver_id: return False
    with get_connection(db_path) as conn:
        blocked=conn.execute('SELECT 1 FROM user_blocks WHERE (blocker_id=? AND blocked_id=?) OR (blocker_id=? AND blocked_id=?)',(sender_id,receiver_id,receiver_id,sender_id)).fetchone()
        if blocked: return False
        already_follows=conn.execute('SELECT 1 FROM follows WHERE follower_id=? AND following_id=?',(sender_id,receiver_id)).fetchone()
        reverse_follows=conn.execute('SELECT 1 FROM follows WHERE follower_id=? AND following_id=?',(receiver_id,sender_id)).fetchone()
        if already_follows or reverse_follows:
            conn.execute("INSERT INTO message_requests(sender_id,receiver_id,status) VALUES(?,?,'accepted') ON CONFLICT(sender_id,receiver_id) DO UPDATE SET status='accepted'",(sender_id,receiver_id))
            return 'accepted'
        conn.execute("INSERT INTO message_requests(sender_id,receiver_id,status) VALUES(?,?,'pending') ON CONFLICT(sender_id,receiver_id) DO UPDATE SET status='pending',created_at=CURRENT_TIMESTAMP",(sender_id,receiver_id))
        conn.execute("INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'message')",(receiver_id,'New message request','A campus member wants to start a conversation.'))
        return 'requested'


def list_message_requests(user_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute("SELECT mr.*,u.name,u.username,u.profile_image FROM message_requests mr JOIN users u ON u.id=mr.sender_id WHERE mr.receiver_id=? AND mr.status='pending' ORDER BY mr.created_at DESC",(user_id,)).fetchall())


def respond_message_request(request_id: int, receiver_id: int, accept: bool, db_path=None):
    with get_connection(db_path) as conn:
        req=conn.execute("SELECT sender_id FROM message_requests WHERE id=? AND receiver_id=? AND status='pending'",(request_id,receiver_id)).fetchone()
        cur=conn.execute("UPDATE message_requests SET status=? WHERE id=? AND receiver_id=? AND status='pending'",('accepted' if accept else 'rejected',request_id,receiver_id))
        if cur.rowcount==1 and accept and req:
            conn.execute("INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'message')",(req['sender_id'],'Message request accepted','You can now exchange direct messages.'))
        return cur.rowcount==1


def can_message(user_a: int, user_b: int, db_path=None):
    with get_connection(db_path) as conn:
        blocked=conn.execute('SELECT 1 FROM user_blocks WHERE (blocker_id=? AND blocked_id=?) OR (blocker_id=? AND blocked_id=?)',(user_a,user_b,user_b,user_a)).fetchone()
        allowed=conn.execute("SELECT 1 FROM message_requests WHERE ((sender_id=? AND receiver_id=?) OR (sender_id=? AND receiver_id=?)) AND status='accepted'",(user_a,user_b,user_b,user_a)).fetchone()
        return not blocked and bool(allowed)


def send_direct_message(sender_id: int, receiver_id: int, message_text: str, db_path=None):
    message=(message_text or '').strip()
    if not message or len(message)>4000: raise ValueError('Message must contain 1â€“4000 characters.')
    if not can_message(sender_id,receiver_id,db_path): return False
    with get_connection(db_path) as conn:
        cur=conn.execute('INSERT INTO direct_messages(sender_id,receiver_id,message_text) VALUES(?,?,?)',(sender_id,receiver_id,message))
        conn.execute("INSERT INTO notifications(user_id,title,message,notification_type) VALUES(?,?,?,'message')",(receiver_id,'New direct message','You received a new campus message.'))
        return int(cur.lastrowid)


def list_conversations(user_id: int, db_path=None):
    with get_connection(db_path) as conn:
        rows=conn.execute("""SELECT u.id AS other_id,u.name,u.username,u.profile_image,
            (SELECT message_text FROM direct_messages m WHERE (m.sender_id=? AND m.receiver_id=u.id) OR (m.sender_id=u.id AND m.receiver_id=?) ORDER BY m.id DESC LIMIT 1) AS last_message,
            (SELECT created_at FROM direct_messages m WHERE (m.sender_id=? AND m.receiver_id=u.id) OR (m.sender_id=u.id AND m.receiver_id=?) ORDER BY m.id DESC LIMIT 1) AS last_at
            FROM users u WHERE u.id<>? AND EXISTS(SELECT 1 FROM message_requests mr WHERE ((mr.sender_id=? AND mr.receiver_id=u.id) OR (mr.sender_id=u.id AND mr.receiver_id=?)) AND mr.status='accepted')
            ORDER BY last_at DESC""",(user_id,user_id,user_id,user_id,user_id,user_id,user_id)).fetchall()
        return _rows_to_dicts(rows)


def list_direct_messages(user_id: int, other_id: int, db_path=None):
    if not can_message(user_id,other_id,db_path): return []
    with get_connection(db_path) as conn:
        conn.execute('UPDATE direct_messages SET is_read=1 WHERE sender_id=? AND receiver_id=?',(other_id,user_id))
        return _rows_to_dicts(conn.execute("SELECT m.*,u.name AS sender_name FROM direct_messages m JOIN users u ON u.id=m.sender_id WHERE (m.sender_id=? AND m.receiver_id=?) OR (m.sender_id=? AND m.receiver_id=?) ORDER BY m.id",(user_id,other_id,other_id,user_id)).fetchall())




def list_sent_message_requests(user_id: int, db_path=None):
    """List pending message requests sent by this member."""
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(
            """SELECT mr.*, u.name, u.username, u.profile_image
               FROM message_requests mr
               JOIN users u ON u.id=mr.receiver_id
               WHERE mr.sender_id=? AND mr.status='pending'
               ORDER BY mr.created_at DESC""",
            (user_id,)
        ).fetchall())


def get_unread_message_count(user_id: int, other_id: int = None, db_path=None):
    """Count unread incoming messages, optionally from one conversation partner."""
    with get_connection(db_path) as conn:
        if other_id is None:
            row = conn.execute(
                "SELECT COUNT(*) AS total FROM direct_messages WHERE receiver_id=? AND is_read=0",
                (user_id,)
            ).fetchone()
        else:
            row = conn.execute(
                """SELECT COUNT(*) AS total FROM direct_messages
                   WHERE receiver_id=? AND sender_id=? AND is_read=0""",
                (user_id, other_id)
            ).fetchone()
        return int(row["total"] if row else 0)


def cancel_message_request(sender_id: int, request_id: int, db_path=None):
    """A sender may cancel only their own pending message request."""
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "DELETE FROM message_requests WHERE id=? AND sender_id=? AND status='pending'",
            (request_id, sender_id)
        )
        return cur.rowcount == 1


def block_user(blocker_id: int, blocked_id: int, db_path=None):
    if blocker_id==blocked_id: return False
    with get_connection(db_path) as conn:
        conn.execute('INSERT OR IGNORE INTO user_blocks(blocker_id,blocked_id) VALUES(?,?)',(blocker_id,blocked_id))
        conn.execute('DELETE FROM follows WHERE (follower_id=? AND following_id=?) OR (follower_id=? AND following_id=?)',(blocker_id,blocked_id,blocked_id,blocker_id))
        return True


def toggle_saved_post(user_id: int, post_id: int, db_path=None):
    with get_connection(db_path) as conn:
        existing=conn.execute('SELECT id FROM saved_posts WHERE user_id=? AND post_id=?',(user_id,post_id)).fetchone()
        if existing:
            conn.execute('DELETE FROM saved_posts WHERE id=?',(existing['id'],)); return False
        conn.execute('INSERT OR IGNORE INTO saved_posts(user_id,post_id) VALUES(?,?)',(user_id,post_id)); return True


def list_saved_posts(user_id: int, db_path=None):
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute("SELECT p.*,u.name AS author_name,u.role AS author_role,u.department AS author_department,(SELECT COUNT(*) FROM likes l WHERE l.post_id=p.id) AS like_count,(SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comment_count FROM saved_posts s JOIN posts p ON p.id=s.post_id JOIN users u ON u.id=p.user_id WHERE s.user_id=? AND p.status='active' ORDER BY s.created_at DESC",(user_id,)).fetchall())


# ----------------------------------------
# 24-HOUR STORIES
# ----------------------------------------
def create_story(user_id: int, media_path: str, media_type: str, caption: str = "", db_path=None) -> int:
    if media_type not in ("image", "video"):
        raise ValueError("Story media must be an image or video.")
    if not media_path:
        raise ValueError("Choose a story file.")
    with get_connection(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO stories(user_id,media_path,media_type,caption,expires_at) VALUES(?,?,?,?,(CURRENT_TIMESTAMP + INTERVAL '24 hours'))",
            (user_id, media_path, media_type, (caption or "").strip()[:180]),
        )
        return int(cur.lastrowid)


def list_active_stories(viewer_id: int, db_path=None) -> list[dict[str, Any]]:
    with get_connection(db_path) as conn:
        return _rows_to_dicts(conn.execute(
            """SELECT s.*,u.name AS author_name,u.username,u.profile_image,u.profile_visibility,
               EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=? AND f.following_id=s.user_id) AS viewer_follows
               FROM stories s JOIN users u ON u.id=s.user_id
               WHERE s.expires_at > CURRENT_TIMESTAMP AND u.is_active=1 AND u.account_status='approved'
               AND NOT EXISTS(SELECT 1 FROM user_blocks b WHERE (b.blocker_id=? AND b.blocked_id=s.user_id) OR (b.blocker_id=s.user_id AND b.blocked_id=?))
               AND (s.user_id=? OR u.profile_visibility='public' OR EXISTS(SELECT 1 FROM follows f WHERE f.follower_id=? AND f.following_id=s.user_id))
               ORDER BY s.created_at DESC""",
            (viewer_id, viewer_id, viewer_id, viewer_id, viewer_id)
        ).fetchall())

