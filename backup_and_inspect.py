
from pathlib import Path
from datetime import datetime
import shutil
import sqlite3

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "database" / "findit_campus.db"

if not DB_PATH.exists():
    raise FileNotFoundError(f"Database not found: {DB_PATH}")

# Create a backup before inspecting anything.
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
BACKUP_PATH = BASE_DIR / f"findit_campus_backup_{timestamp}.db"
shutil.copy2(DB_PATH, BACKUP_PATH)

print(f"\nBACKUP CREATED: {BACKUP_PATH}\n")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row

def show_table(title, query):
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)

    rows = conn.execute(query).fetchall()

    if not rows:
        print("No records found.")
        return

    for row in rows:
        print(dict(row))
        print("-" * 80)

try:
    show_table(
        "USERS",
        """
        SELECT id, name, email, role, account_status
        FROM users
        ORDER BY id
        """
    )

    show_table(
        "ITEM REPORTS",
        """
        SELECT
            r.id, r.user_id, u.name AS reporter_name,
            r.report_type, r.item_name, r.status,
            r.category, r.color, r.brand, r.location, r.created_at
        FROM item_reports r
        LEFT JOIN users u ON u.id = r.user_id
        ORDER BY r.id
        """
    )

    show_table(
        "CLAIMS",
        """
        SELECT
            c.id, c.item_report_id, r.item_name,
            c.claimant_id, u.name AS claimant_name,
            c.verification_details, c.status,
            c.reviewed_by, c.created_at
        FROM claims c
        LEFT JOIN item_reports r ON r.id = c.item_report_id
        LEFT JOIN users u ON u.id = c.claimant_id
        ORDER BY c.id
        """
    )

    show_table(
        "MATCH RESULTS",
        """
        SELECT
            m.id, m.lost_report_id, l.item_name AS lost_item,
            m.found_report_id, f.item_name AS found_item,
            m.similarity_score, m.status, m.created_at
        FROM match_results m
        LEFT JOIN item_reports l ON l.id = m.lost_report_id
        LEFT JOIN item_reports f ON f.id = m.found_report_id
        ORDER BY m.id
        """
    )

    show_table(
        "NOTIFICATIONS",
        """
        SELECT
            n.id, n.user_id, u.name AS user_name,
            n.title, n.message, n.notification_type, n.created_at
        FROM notifications n
        LEFT JOIN users u ON u.id = n.user_id
        ORDER BY n.id
        """
    )

finally:
    conn.close()

print("\nINSPECTION COMPLETE. NO DATABASE RECORDS WERE CHANGED.")
