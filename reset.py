"""Promote the newly registered FindIt Campus account to the first admin."""
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent
DB = ROOT / "database" / "findit_campus.db"
if not DB.is_file():
    print("ERROR: Database not found:", DB)
    sys.exit(1)

email = input("Enter the email used to register the new admin account: ").strip().lower()
if not email or "@" not in email:
    print("Enter a valid email. No changes made.")
    sys.exit(1)

conn = sqlite3.connect(str(DB), timeout=30)
try:
    conn.execute("PRAGMA foreign_keys = ON")
    user = conn.execute(
        "SELECT id, name, email, role FROM users WHERE email = ? COLLATE NOCASE", (email,)
    ).fetchone()
    if user is None:
        print("No account found for that email. Register through the app first.")
        sys.exit(1)
    print(f"Account found: {user[1]} ({user[2]})")
    confirm = input("Type MAKE ADMIN to grant this account administrator access: ").strip()
    if confirm != "MAKE ADMIN":
        print("Cancelled. No changes made.")
        sys.exit(0)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "UPDATE users SET role='admin', account_status='approved', is_active=1 WHERE id=?",
        (user[0],),
    )
    conn.commit()
    print("SUCCESS: Account is now the active, approved administrator.")
    print("Sign out and sign in again so the app refreshes your role.")
finally:
    conn.close()
