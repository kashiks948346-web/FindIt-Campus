
from pathlib import Path
from datetime import datetime
import shutil
import sqlite3
import sys

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "database" / "findit_campus.db"

# These are the exact demonstration record IDs we inspected.
REPORT_IDS = [1, 2, 3, 4]
CLAIM_IDS = [1, 2, 3]
MATCH_IDS = [1, 3]
NOTIFICATION_IDS = list(range(1, 13))

if not DB_PATH.exists():
    raise FileNotFoundError(f"Database not found: {DB_PATH}")

# Create a fresh backup before cleanup.
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
BACKUP_PATH = BASE_DIR / f"findit_campus_backup_before_cleanup_{timestamp}.db"
shutil.copy2(DB_PATH, BACKUP_PATH)

print(f"Backup created: {BACKUP_PATH}")

conn = sqlite3.connect(DB_PATH)
conn.execute("PRAGMA foreign_keys = ON")

def get_ids(query, params=()):
    return {
        row[0] for row in conn.execute(query, params).fetchall()
    }

try:
    conn.execute("BEGIN IMMEDIATE")

    # Verify all four reports are the demonstration USB reports.
    reports = conn.execute(
        """
        SELECT id, item_name, report_type
        FROM item_reports
        WHERE id IN (1, 2, 3, 4)
        ORDER BY id
        """
    ).fetchall()

    expected_reports = {
        (1, "Black USB Flash Drive", "lost"),
        (2, "USB Flash Drive", "found"),
        (3, "Black USB Flash Drive", "lost"),
        (4, "Black USB Flash Drive", "lost"),
    }

    actual_reports = {
        (row[0], row[1], row[2]) for row in reports
    }

    if actual_reports != expected_reports:
        raise RuntimeError(
            "Report verification failed. No records were deleted."
        )

    # Verify the exact claims.
    claim_ids = get_ids(
        "SELECT id FROM claims WHERE id IN (1, 2, 3)"
    )
    if claim_ids != set(CLAIM_IDS):
        raise RuntimeError("Claim verification failed.")

    # Verify the exact matches.
    matches = conn.execute(
        """
        SELECT id, lost_report_id, found_report_id
        FROM match_results
        WHERE id IN (1, 3)
        """
    ).fetchall()

    expected_matches = {
        (1, 1, 2),
        (3, 3, 2),
    }
    if {tuple(row) for row in matches} != expected_matches:
        raise RuntimeError("Match verification failed.")

    # Verify all 12 notifications are the inspected demo notifications.
    notification_ids = get_ids(
        "SELECT id FROM notifications WHERE id BETWEEN 1 AND 12"
    )
    if notification_ids != set(NOTIFICATION_IDS):
        raise RuntimeError("Notification verification failed.")

    notification_rows = conn.execute(
        """
        SELECT id, message
        FROM notifications
        WHERE id BETWEEN 1 AND 12
        """
    ).fetchall()

    if any("USB" not in row[1] for row in notification_rows):
        raise RuntimeError("Notification content verification failed.")

    print("All demonstration records verified.")
    print("Deleting demonstration data...")

    # Delete dependent records first.
    conn.execute(
        "DELETE FROM notifications WHERE id IN (1,2,3,4,5,6,7,8,9,10,11,12)"
    )
    conn.execute(
        "DELETE FROM match_results WHERE id IN (1,3)"
    )
    conn.execute(
        "DELETE FROM claims WHERE id IN (1,2,3)"
    )
    conn.execute(
        "DELETE FROM item_reports WHERE id IN (1,2,3,4)"
    )

    # Confirm no demonstration reports remain.
    remaining = conn.execute(
        "SELECT COUNT(*) FROM item_reports WHERE id IN (1,2,3,4)"
    ).fetchone()[0]

    if remaining != 0:
        raise RuntimeError("Cleanup verification failed.")

    conn.commit()

    print("\nCLEANUP SUCCESSFUL")
    print("Deleted: 4 demonstration reports")
    print("Deleted: 3 demonstration claims")
    print("Deleted: 2 demonstration matches")
    print("Deleted: 12 demonstration notifications")
    print("Preserved: All user accounts")

except Exception as error:
    conn.rollback()
    print(f"\nCLEANUP CANCELLED: {error}")
    print("Database changes were rolled back.")
    sys.exit(1)

finally:
    conn.close()
