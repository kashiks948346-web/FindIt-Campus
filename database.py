
import sqlite3
from pathlib import Path

# ----------------------------------------
# FINDIT CAMPUS DATABASE CONFIGURATION
# ----------------------------------------

BASE_DIR = Path(__file__).resolve().parent
DATABASE_DIR = BASE_DIR / "database"
DATABASE_DIR.mkdir(exist_ok=True)

DB_PATH = DATABASE_DIR / "findit_campus.db"


def get_connection():
    """Create a database connection."""
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database():
    """Create all required project database tables."""

    with get_connection() as conn:

        # 1. USERS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student'
                    CHECK(role IN ('student', 'faculty', 'admin')),
                department TEXT,
                profile_image TEXT,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 2. COMMUNITY POSTS AND OPPORTUNITIES
        conn.execute("""
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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

        # 3. LOST AND FOUND REPORTS
        conn.execute("""
            CREATE TABLE IF NOT EXISTS item_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                comment_text TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            )
        """)

        # 5. LIKES
        conn.execute("""
            CREATE TABLE IF NOT EXISTS likes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                admin_id INTEGER NOT NULL,
                action TEXT NOT NULL,
                details TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(admin_id) REFERENCES users(id)
            )
        """)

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


def get_database_stats():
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
        "admin_logs"
    ]

    stats = {}

    with get_connection() as conn:
        for table in tables:
            result = conn.execute(
                f"SELECT COUNT(*) AS total FROM {table}"
            ).fetchone()

            stats[table] = result["total"]

    return stats


if __name__ == "__main__":
    initialize_database()
    print("FindIt Campus database initialized successfully.")

    for table, count in get_database_stats().items():
        print(f"{table}: {count} records")
